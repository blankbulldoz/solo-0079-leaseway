"""ISC dhcpd.leases 解析。

只覆盖迁移需要的租约声明，但词法和块结构按真实 ISC 租约文件处理：

* ``#`` 注释、空白（含 CRLF/TAB）；
* 双引号字符串与 ISC 的八进制转义（``\\001`` 这类 uid 字节）；
* ``lease <ip> { ... }`` 完整声明按文件顺序编号；
* 同一 IP 的多条声明由调用方取最后一条完整声明；
* 文件尾未闭合的 lease 块（或只有 ``lease <ip>`` 表头）记为截断声明，
  迁移确认必须拒绝；
* 括号不配对、字符串未闭合等词法错误同样作为拒绝依据。

解析器不做任何网络语义判断，只产出带行号和原文片段的声明记录。
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from ipaddress import IPv4Address

from leaseway.errors import Invalid

LEASE_FORMAT = 'isc-dhcpd-leases-v1'


@dataclass(frozen=True)
class Token:
    kind: str          # 'word' | 'string' | 'punct'
    value: str
    line: int
    offset: int
    end: int


@dataclass(frozen=True)
class LeaseDeclaration:
    index: int                 # 完整 lease 声明的 1 基序号（按文件顺序）
    ip: str
    header_line: int
    start_line: int
    end_line: int
    start_offset: int
    end_offset: int
    excerpt: str
    starts_utc: datetime | None
    ends_never: bool
    ends_utc: datetime | None
    binding_state: str | None
    next_binding_state: str | None
    hardware: str | None       # 规范化 MAC（aa:bb:.. 小写）
    hardware_raw: str | None
    uid_hex: str | None
    uid_raw: str | None
    hostname: str | None
    fields: dict = field(default_factory=dict)  # 其余原始语句（小写关键字 -> 原始 token 串）
    warnings: list = field(default_factory=list)

    def source_locator(self, file_name: str, sha256: str) -> dict:
        return {
            'kind': LEASE_FORMAT,
            'file': file_name,
            'sha256': sha256,
            'declaration': self.index,
            'ip': self.ip,
            'line': self.header_line,
            'end_line': self.end_line,
            'binding_state': self.binding_state,
            'starts_utc': _iso(self.starts_utc),
            'ends_utc': None if self.ends_never else _iso(self.ends_utc),
            'ends_never': self.ends_never,
            'hardware': self.hardware,
            'uid_hex': self.uid_hex,
            'hostname': self.hostname,
        }


@dataclass(frozen=True)
class TruncatedDeclaration:
    ip: str | None
    line: int
    reason: str
    detail: str

    def as_dict(self):
        return {'ip': self.ip, 'line': self.line, 'reason': self.reason, 'detail': self.detail}


@dataclass
class LeaseFile:
    text: str
    declarations: list
    truncated: list
    parse_errors: list
    skipped_blocks: int

    @property
    def complete(self):
        return not self.truncated and not self.parse_errors

    def declarations_for(self, ip):
        return [item for item in self.declarations if item.ip == ip]

    def authoritative(self):
        """每个 IP 取最后一条完整声明，按 IP 排序返回。"""
        last = {}
        for declaration in self.declarations:
            last[declaration.ip] = declaration
        return [last[ip] for ip in sorted(last, key=lambda value: int(IPv4Address(value)))]


def _iso(value):
    return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if value else None


def tokenize(text):
    tokens = []
    length = len(text)
    i = 0
    line = 1
    while i < length:
        char = text[i]
        if char == '\n':
            line += 1
            i += 1
            continue
        if char in ' \t\r':
            i += 1
            continue
        if char == '#':
            while i < length and text[i] != '\n':
                i += 1
            continue
        start = i
        start_line = line
        if char in '{};':
            tokens.append(Token('punct', char, start_line, start, i + 1))
            i += 1
            continue
        if char == '"':
            i += 1
            decoded = []
            closed = False
            while i < length:
                current = text[i]
                if current == '"':
                    i += 1
                    closed = True
                    break
                if current == '\n':
                    line += 1
                if current == '\\' and i + 1 < length:
                    nxt = text[i + 1]
                    if nxt in '01234567':
                        octal = text[i + 1:i + 4]
                        if len(octal) == 3 and all(ch in '01234567' for ch in octal):
                            decoded.append(chr(int(octal, 8) & 0xFF))
                            i += 4
                            continue
                    escapes = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\', "'": "'"}
                    decoded.append(escapes.get(nxt, nxt))
                    i += 2
                    continue
                decoded.append(current)
                i += 1
            if not closed:
                raise Invalid(f'第 {start_line} 行：字符串未闭合，租约文件可能被截断')
            tokens.append(Token('string', ''.join(decoded), start_line, start, i))
            continue
        while i < length and text[i] not in ' \t\r\n{};"#':
            if text[i] == '\\':  # 裸词中的转义（少见），保留后续字符
                i += 1
                if i < length:
                    i += 1
                continue
            i += 1
        tokens.append(Token('word', text[start:i], start_line, start, i))
    return tokens


def _parse_clock(tokens):
    """解析 starts/ends 后的时间 token 序列，返回 (never, datetime|None)。"""
    values = [token.value for token in tokens]
    if values and values[0].lower() == 'never':
        return True, None
    if len(values) >= 3:
        date_text, time_text = values[1], values[2]
        try:
            moment = datetime.strptime(f'{date_text} {time_text}', '%Y/%m/%d %H:%M:%S')
        except ValueError as exc:
            raise Invalid(f'租约时间无法解析：{" ".join(values)}') from exc
        return False, moment.replace(tzinfo=timezone.utc)
    if len(values) == 2:
        try:
            moment = datetime.strptime(f'{values[0]} {values[1]}', '%Y/%m/%d %H:%M:%S')
        except ValueError as exc:
            raise Invalid(f'租约时间无法解析：{" ".join(values)}') from exc
        return False, moment.replace(tzinfo=timezone.utc)
    return False, None


def _split_statements(body):
    """把块内 token 按顶层分号切成语句；嵌套花括号整体跳过深度计数。"""
    statements = []
    current = []
    depth = 0
    for token in body:
        if token.kind == 'punct' and token.value == '{':
            depth += 1
            current.append(token)
        elif token.kind == 'punct' and token.value == '}':
            depth = max(0, depth - 1)
            current.append(token)
        elif token.kind == 'punct' and token.value == ';' and depth == 0:
            if current:
                statements.append(current)
            current = []
        else:
            current.append(token)
    if current:
        statements.append(current)
    return statements


def _normalize_mac(raw):
    from leaseway.migration.identities import normalize_mac
    return normalize_mac(raw)


def _build_declaration(index, header_token, ip_token, brace_token, body, text):
    header_line = ip_token.line
    end_line = body[-1].line if body else brace_token.line
    start_offset = header_token.offset
    end_offset = (body[-1].end if body else brace_token.end)
    excerpt = text[start_offset:end_offset].strip()
    starts_utc = ends_utc = None
    ends_never = False
    binding_state = next_state = hardware_raw = uid_raw = hostname = None
    hardware = uid_hex = None
    fields = {}
    warnings = []
    for statement in _split_statements(body):
        words = [token.value for token in statement if token.kind in ('word', 'string')]
        if not words:
            continue
        keyword = words[0].lower()
        fields[keyword] = ' '.join(words[1:])
        try:
            if keyword in ('starts', 'ends', 'tstp', 'tsfp', 'atsfp', 'cltt'):
                never, moment = _parse_clock(statement[1:])
                if keyword == 'starts':
                    starts_utc = moment
                elif keyword == 'ends':
                    ends_never, ends_utc = never, moment
            elif keyword == 'binding' and len(words) >= 3 and words[1].lower() == 'state':
                binding_state = words[2].lower()
            elif keyword == 'next' and len(words) >= 4 and words[1].lower() == 'binding' \
                    and words[2].lower() == 'state':
                next_state = words[3].lower()
            elif keyword == 'hardware' and len(words) >= 2:
                if words[1].lower() == 'ethernet' and len(words) >= 3:
                    hardware_raw = words[2]
                else:
                    hardware_raw = words[1]
                try:
                    hardware = _normalize_mac(hardware_raw)
                except Invalid as exc:
                    warnings.append(str(exc))
            elif keyword == 'uid' and len(words) >= 2:
                uid_token = next((token for token in statement[1:]
                                  if token.kind in ('word', 'string')), None)
                uid_raw = uid_token.value if uid_token else words[1]
                from leaseway.migration.identities import normalize_uid
                try:
                    uid_hex = normalize_uid(uid_raw)
                except Invalid as exc:
                    warnings.append(str(exc))
            elif keyword in ('client-hostname', 'hostname') and len(words) >= 2:
                hostname = words[1]
        except Invalid as exc:
            # 时间等关键语句无法解析属于结构问题，向上收集为 parse error。
            raise Invalid(f'第 {header_line} 行 lease {ip_token.value}：{exc}') from exc
    try:
        IPv4Address(ip_token.value)
    except ValueError as exc:
        raise Invalid(f'第 {header_line} 行：lease 头不是有效 IPv4 地址 {ip_token.value}') from exc
    return LeaseDeclaration(
        index=index, ip=ip_token.value, header_line=header_line,
        start_line=header_line, end_line=end_line,
        start_offset=start_offset, end_offset=end_offset, excerpt=excerpt,
        starts_utc=starts_utc, ends_never=ends_never, ends_utc=ends_utc,
        binding_state=binding_state, next_binding_state=next_state,
        hardware=hardware, hardware_raw=hardware_raw,
        uid_hex=uid_hex, uid_raw=uid_raw, hostname=hostname, fields=fields,
        warnings=warnings,
    )


def parse_lease_file(text):
    """解析租约文件文本，返回 :class:`LeaseFile`。

    词法错误（如未闭合字符串）直接抛 :class:`Invalid`；结构上的半条声明
    收集在 ``LeaseFile.truncated`` 中，由迁移构建层拒绝确认。
    """
    tokens = tokenize(text)
    declarations = []
    truncated = []
    parse_errors = []
    skipped_blocks = 0
    i = 0
    lease_index = 0
    while i < len(tokens):
        token = tokens[i]
        if token.kind == 'punct' and token.value == ';':
            i += 1
            continue
        if token.kind == 'punct' and token.value == '}':
            parse_errors.append(f'第 {token.line} 行：出现多余的 }}')
            i += 1
            continue
        if token.kind == 'punct' and token.value == '{':
            parse_errors.append(f'第 {token.line} 行：意外的 {{')
            i += 1
            continue
        if token.kind != 'word':
            parse_errors.append(f'第 {token.line} 行：无法识别的记号 {token.value!r}')
            i += 1
            continue
        head = token.value.lower()
        if head == 'lease':
            ip_token = tokens[i + 1] if i + 1 < len(tokens) else None
            brace_index = None
            j = i + 2
            if ip_token is None or ip_token.kind != 'word':
                truncated.append(TruncatedDeclaration(
                    ip=None, line=token.line, reason='lease_header_incomplete',
                    detail='文件尾的 lease 声明缺少 IP 地址'))
                break
            # 允许 IP 与 { 之间只有空白（token 流已去空白）。
            if j < len(tokens) and tokens[j].kind == 'punct' and tokens[j].value == '{':
                brace_index = j
            else:
                truncated.append(TruncatedDeclaration(
                    ip=ip_token.value, line=token.line, reason='lease_block_unopened',
                    detail=f'第 {token.line} 行的 lease {ip_token.value} 后缺少 {{，文件在此结束'))
                break
            depth = 1
            k = brace_index + 1
            while k < len(tokens) and depth > 0:
                if tokens[k].kind == 'punct' and tokens[k].value == '{':
                    depth += 1
                elif tokens[k].kind == 'punct' and tokens[k].value == '}':
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            if depth > 0:
                partial_body = tokens[brace_index + 1:k]
                partial_ip = ip_token.value
                state = None
                for statement in _split_statements(partial_body):
                    words = [t.value for t in statement if t.kind in ('word', 'string')]
                    if len(words) >= 3 and words[0].lower() == 'binding' and words[1].lower() == 'state':
                        state = words[2]
                truncated.append(TruncatedDeclaration(
                    ip=partial_ip, line=token.line, reason='lease_block_unterminated',
                    detail=(f'lease {partial_ip} 从第 {token.line} 行开始，到文件尾仍缺少闭合 }}'
                            + (f'，已见 binding state {state}' if state else ''))))
                break
            body = tokens[brace_index + 1:k]
            lease_index += 1
            try:
                declaration = _build_declaration(lease_index, token, ip_token,
                                                 tokens[brace_index], body, text)
            except Invalid as exc:
                parse_errors.append(str(exc))
                i = k + 1
                continue
            declarations.append(declaration)
            i = k + 1
            continue
        # 其他顶层构造（failover peer、server-duid、group 等）：跳过整个块或语句。
        brace_at = next((idx for idx in range(i + 1, len(tokens))
                         if tokens[idx].kind == 'punct' and tokens[idx].value in ('{', ';')), None)
        if brace_at is not None and tokens[brace_at].value == '{':
            depth = 1
            k = brace_at + 1
            while k < len(tokens) and depth > 0:
                if tokens[k].kind == 'punct' and tokens[k].value == '{':
                    depth += 1
                elif tokens[k].kind == 'punct' and tokens[k].value == '}':
                    depth -= 1
                k += 1
            if depth == 0:
                skipped_blocks += 1
                i = k
            else:
                parse_errors.append(f'第 {token.line} 行：顶层块 {token.value} 未闭合')
                break
        else:
            end = brace_at if brace_at is not None else len(tokens)
            i = end + 1 if brace_at is not None else len(tokens)
    return LeaseFile(text=text, declarations=declarations, truncated=truncated,
                     parse_errors=parse_errors, skipped_blocks=skipped_blocks)
