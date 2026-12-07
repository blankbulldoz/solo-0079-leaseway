"""终端身份归一化与「UID/硬件地址 → 录制终端号」映射。

租约文件里的身份有两种载体：

* ``hardware ethernet aa:bb:cc:dd:ee:ff``（MAC，允许 ``-`` / Cisco 点分形式）；
* ``uid``（ISC 常写成带八进制转义的字节串，也可能是 ``0x..`` 或十六进制）。

映射文件支持两种 JSON 形态：

1. 显式终端清单（推荐，可同时绑定 MAC 与 UID）::

    {"version": 1, "terminals": [
      {"client": "屏-41", "mac": "00:1a:2b:3c:4d:01", "uid": "01001a2b3c4d01"}
    ]}

2. 扁平键值表，键可以是任意 MAC/UID 写法::

    {"00:1a:2b:3c:4d:01": "屏-41", "01001a2b3c4d01": "屏-41"}

同一个身份键映射到两个终端属于映射输入冲突，加载即拒绝。
"""

import re
from dataclasses import dataclass, field

from leaseway.errors import Invalid

_MAC_PAIR = re.compile(r'^[0-9a-f]{2}([:-][0-9a-f]{2}){5}$')
_MAC_CISCO = re.compile(r'^[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}$')
_HEX = re.compile(r'^[0-9a-f]+$')
_OCTAL_ESCAPE = re.compile(r'\\[0-7]{3}')


def normalize_mac(raw):
    if raw is None:
        return None
    value = str(raw).strip().lower()
    if _MAC_PAIR.match(value):
        return value.replace('-', ':')
    if _MAC_CISCO.match(value):
        digits = value.replace('.', '')
        return ':'.join(digits[i:i + 2] for i in range(0, 12, 2))
    digits = re.sub(r'[^0-9a-f]', '', value)
    if len(digits) == 12 and _HEX.match(digits):
        return ':'.join(digits[i:i + 2] for i in range(0, 12, 2))
    raise Invalid(f'无法识别的硬件地址：{raw!r}')


def _decode_isc_escapes(value):
    out = bytearray()
    i = 0
    while i < len(value):
        char = value[i]
        if char == '\\' and i + 3 < len(value) and re.fullmatch(r'[0-7]{3}', value[i + 1:i + 4]):
            out.append(int(value[i + 1:i + 4], 8) & 0xFF)
            i += 4
        elif char == '\\' and i + 1 < len(value):
            escaped = {'n': 10, 't': 9, 'r': 13, '"': 34, '\\': 92, "'": 39, '0': 0}
            out.append(escaped.get(value[i + 1], ord(value[i + 1]) & 0xFF))
            i += 2
        else:
            out.extend(char.encode('latin-1', errors='replace'))
            i += 1
    return out.hex()


def normalize_uid(raw):
    """把各种 UID 写法归一为小写十六进制字节串。"""
    if raw is None:
        return None
    value = str(raw).strip()
    if not value:
        return None
    if _OCTAL_ESCAPE.search(value):
        return _decode_isc_escapes(value)
    if value.lower().startswith('0x'):
        value = value[2:]
    compact = re.sub(r'[:\-\s]', '', value)
    compact = compact.replace('.', '')
    if _HEX.match(compact) and len(compact) % 2 == 0:
        return compact.lower()
    # 解析器已把 ISC 转义还原成 latin-1 字符时会走到这里。
    return value.encode('latin-1', errors='replace').hex()


@dataclass
class MappingTable:
    by_mac: dict = field(default_factory=dict)
    by_uid: dict = field(default_factory=dict)
    terminals: list = field(default_factory=list)

    def resolve(self, mac=None, uid_hex=None):
        """返回 (client 或 None, 冲突说明列表)。

        MAC 与 UID 分别命中且指向不同终端时，返回 None 和冲突描述；
        只命中其一时返回该终端；都未命中返回 (None, [])。
        """
        hits = []
        if mac and mac in self.by_mac:
            hits.append(('mac', mac, self.by_mac[mac]))
        if uid_hex and uid_hex in self.by_uid:
            hits.append(('uid', uid_hex, self.by_uid[uid_hex]))
        clients = {hit[2] for hit in hits}
        if len(clients) > 1:
            detail = '；'.join(f'{kind} {key} → {client}' for kind, key, client in hits)
            return None, [f'同一租约身份映射到不同录制终端：{detail}']
        if clients:
            return next(iter(clients)), []
        return None, []

    def stats(self):
        return {'terminals': len(self.terminals), 'mac_keys': len(self.by_mac),
                'uid_keys': len(self.by_uid)}


def _bind(table, bucket, key, client, label, seen):
    if not key:
        return
    if key in seen and seen[key] != client:
        raise Invalid(f'映射冲突：{label} {key} 同时映射到 {seen[key]} 和 {client}')
    seen[key] = client
    getattr(table, bucket)[key] = client


def load_mapping(raw):
    if not isinstance(raw, dict):
        raise Invalid('终端映射必须是 JSON 对象')
    table = MappingTable()
    mac_seen, uid_seen = {}, {}
    if 'terminals' in raw:
        entries = raw['terminals']
        if not isinstance(entries, list) or not entries:
            raise Invalid('映射的 terminals 必须是非空数组')
        for position, item in enumerate(entries, 1):
            if not isinstance(item, dict):
                raise Invalid(f'映射第 {position} 项必须是对象')
            client = item.get('client', item.get('terminal'))
            if not isinstance(client, str) or not client.strip() or len(client) > 96 \
                    or not client.isprintable():
                raise Invalid(f'映射第 {position} 项缺少有效的录制终端号 client')
            client = client.strip()
            mac_raw = item.get('mac') or item.get('hardware') or item.get('hardware_ethernet')
            uid_raw = item.get('uid') or item.get('client_identifier')
            mac = normalize_mac(mac_raw) if mac_raw else None
            uid = normalize_uid(uid_raw) if uid_raw else None
            if mac is None and uid is None:
                raise Invalid(f'映射项 {client} 必须至少提供 mac 或 uid')
            record = {'client': client, 'mac': mac, 'uid_hex': uid}
            table.terminals.append(record)
            _bind(table, 'by_mac', mac, client, 'MAC', mac_seen)
            _bind(table, 'by_uid', uid, client, 'UID', uid_seen)
        return table
    # 扁平形态：键是身份，值是终端号。
    for key, client in raw.items():
        if key in ('version', 'format'):
            continue
        if not isinstance(client, str) or not client.strip():
            raise Invalid(f'映射键 {key} 的终端号无效')
        client = client.strip()
        try:
            mac = normalize_mac(key)
        except Invalid:
            mac = None
        uid = None if mac else normalize_uid(key)
        if mac:
            _bind(table, 'by_mac', mac, client, 'MAC', mac_seen)
        else:
            _bind(table, 'by_uid', uid, client, 'UID', uid_seen)
            table.terminals.append({'client': client, 'mac': None, 'uid_hex': uid})
    if not table.by_mac and not table.by_uid:
        raise Invalid('映射中没有可用的 MAC 或 UID 键')
    return table
