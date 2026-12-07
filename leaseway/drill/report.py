"""把演练序列渲染成可归档的 Markdown 交接报告。

报告中的刻度与地址都带统一锚点记号，例如
``[loom @tick 17 · w01]`` 与 ``[loom 192.0.2.20]``；
浏览器工作台把同样的锚点渲染为可点击跳转的芯片。
"""

from leaseway.drill.runner import CAUSE_LABELS

TIER_TEXT = {
    'confirmed': '已证实绑定（可安全续租）',
    'uncertain': '存疑占用（禁止给其他终端）',
    'conflicted': '证据冲突（冻结待仲裁）',
    'free': '空闲',
    'quarantined': '隔离中',
}

REPLY_TEXT = {'offer': 'OFFER', 'ack': 'ACK', 'nak': 'NAK', None: '—'}


def _anchor_text(anchor):
    parts = []
    if anchor.get('scope'):
        parts.append(anchor['scope'])
    if anchor.get('tick') is not None:
        parts.append(f"tick {anchor['tick']}")
    if anchor.get('ip'):
        parts.append(anchor['ip'])
    if anchor.get('event'):
        parts.append(anchor['event'])
    return '[' + ' · '.join(parts) + ']'


def _disposition_lines(report):
    lines = []
    for scope_report in report['scope_reports']:
        lines.append(f"### 作用域 `{scope_report['scope']}` "
                     f"（{scope_report['cidr']}，完整水位 tick {scope_report['watermark']}）")
        if scope_report['exclusive_ranges']:
            for item in scope_report['exclusive_ranges']:
                lines.append(
                    f"- 独占段 `{item['start']}–{item['end']}`：自 tick {item['exclusive_from']} "
                    f"起由备节点独占；主节点已于 tick {item['primary_withdraw_tick']} 通告退池"
                    f"（{item['notice']}）。")
        lines.append('')
        lines.append('| 地址 | 处置 | 终端 | 已知租期至 | 主张租期 | 依据与冲突 | 锚点 |')
        lines.append('| --- | --- | --- | --- | --- | --- | --- |')
        for disp in scope_report['dispositions']:
            basis = '；'.join(
                (f"快照@{b['tick']}" if b.get('origin') == 'snapshot' else
                 f"完整事件@{b['tick']}({b.get('ref')})" if b.get('origin') == 'complete_event' else
                 f"证据 {b.get('ref')}@{b['tick']}" if b.get('origin') == 'evidence' else
                 f"独占声明@{b.get('tick')}")
                for b in disp['basis'])
            if disp['conflicts']:
                conflict_text = ' ⚠ 冲突：' + ' / '.join(
                    f"{pair['a'].get('ref') or pair['a'].get('source')}@{pair['a']['tick']}"
                    f"({pair['a']['state']}"
                    f"{('→' + str(pair['a'].get('client'))) if pair['a'].get('client') else ''})"
                    f" vs {pair['b'].get('ref') or pair['b'].get('source')}@{pair['b']['tick']}"
                    f"({pair['b']['state']}"
                    f"{('→' + str(pair['b'].get('client'))) if pair['b'].get('client') else ''})"
                    for pair in disp['conflicts'])
                basis += conflict_text
            anchor = _anchor_text({'scope': disp['scope'], 'ip': disp['ip']})
            lines.append('| `{ip}` | {tier} | {client} | {until} | {claimed} | {basis} | {anchor} |'.format(
                ip=disp['ip'], tier=TIER_TEXT.get(disp['tier'], disp['tier']),
                client=disp.get('client') or '—', until=disp.get('until') or '—',
                claimed=disp.get('claimed_until') or '—',
                basis=basis.replace('|', '/'), anchor=anchor))
        lines.append('')
    return lines


def _exchange_lines(report):
    lines = ['### 交割后备节点实际处理的交换', '',
             '| tick/seq | 工况事件 | 作用域 | 操作 | 终端 | 请求/结果地址 | 答复 | 原因 | 租期至 | 交割知识层 | 锚点 |',
             '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for row in report['exchanges']:
        event = row['event']
        anchor = ' '.join(_anchor_text(a) for a in row.get('anchors', ()))
        knowledge_tier = row.get('knowledge_tier') or row.get('tier') or '—'
        lines.append('| {tick}/{seq} | `{eid}` | {scope} | {kind} | {client} | {ip} | {reply} | {reason} | {until} | {tier} | {anchor} |'.format(
            tick=event['tick'], seq=event['seq'], eid=event['id'],
            scope=row.get('scope') or '—', kind=event['kind'], client=event['client'],
            ip=row.get('ip') or event.get('ip') or '—',
            reply=REPLY_TEXT.get(row.get('reply'), row.get('reply') or '无答复'),
            reason=row['reason'], until=row.get('until') or '—',
            tier=TIER_TEXT.get(knowledge_tier, knowledge_tier), anchor=anchor))
    lines.append('')
    return lines


def _gap_lines(report):
    lines = ['### 快照后至交割前主节点侧记录（备节点完整接收标记）', '',
             '| tick | 事件 | 作用域 | 操作 | 地址 | 主节点答复/原因 | 备节点完整收到 | 关联片段 |',
             '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for row in report['primary_gap']:
        lines.append('| {tick} | `{event}` | {scope} | {kind} | {ip} | {reply}/{reason} | {recv} | {linked} |'.format(
            tick=row['tick'], event=row['event'], scope=row.get('scope') or '—',
            kind=row['kind'], ip=row.get('ip') or '—',
            reply=REPLY_TEXT.get(row.get('reply'), row.get('reply') or '无答复'),
            reason=row['reason'], recv='是' if row['complete_received'] else '否（缺口）',
            linked=', '.join(row['linked_evidence']) or '—'))
    lines.append('')
    return lines


def render_markdown(sequence, stage_id=None):
    drill = sequence['drill']
    stages = sequence['stages']
    stage = next((item for item in stages if item['id'] == stage_id), stages[-1])
    report = stage['report']
    lines = [
        f"# 主备切换离线交接演练报告 · {drill['caption']}",
        '',
        f"- 工况编号：`{drill['id']}`",
        f"- 主节点快照刻度：**tick {drill['snapshot_tick']}**",
        f"- 交割刻度：**tick {drill['cutover_tick']}**",
        f"- 当前视图：**{stage['title']}**（已补入批次：{', '.join(stage['applied_batches']) or '无'}）",
        f"- 各作用域有效完整水位：{', '.join(f'{k}=tick {v}' for k, v in report['effective_watermarks'].items())}",
        '',
        '## 交接策略口径',
    ]
    lines.extend(f'{index}. {rule}' for index, rule in enumerate(sequence['policy'], 1))
    lines += ['', '## 三类关键结论（初始视图同时可见）', '']
    highlights = report['highlights'] if stage['id'] == 'initial' else stages[0]['report']['highlights']
    lines.append(f"- ✅ **安全续租 {len(highlights['safe_renewals'])} 条**："
                 + '；'.join(f"{item['scope']} `{item['ip']}` ← {item['client']}（{item['event']} @tick {item['tick']}）"
                            for item in highlights['safe_renewals']))
    lines.append(f"- ⚠️ **暂不能确认的占用 {len(highlights['uncertain'])} 个地址**："
                 + '；'.join(f"{item['scope']} `{item['ip']}`（线索终端 {item['client'] or '未知'}）"
                            for item in highlights['uncertain']))
    lines.append(f"- ⛔ **证据冲突冻结 {len(highlights['conflicts'])} 个地址**："
                 + '；'.join(f"{item['scope']} `{item['ip']}`" for item in highlights['conflicts']))
    lines.append(f"- 🟢 **独占段新分配 {len(highlights['exclusive_allocations'])} 条**："
                 + '；'.join(f"{item['scope']} `{item['ip']}` → {item['client']}（{item['event']} @tick {item['tick']}）"
                            for item in highlights['exclusive_allocations']))
    lines.append('')
    lines += _disposition_lines(report)
    lines += _exchange_lines(report)
    lines += _gap_lines(report)

    lines += ['## 迟到记录补入与结果变化归因', '']
    if not sequence['evolution']:
        lines.append('（工况未配置迟到批次。）')
    for step in sequence['evolution']:
        lines.append(f"### 补入 {step['batch_id']} · {step['title']}")
        if step['note']:
            lines.append(f"> {step['note']}")
        if not step['changes']:
            lines.append('本次补入没有改变任何处置或交换结果。')
        for change in step['changes']:
            before = change['before']
            after = change['after']
            lines.append(
                f"- **[{CAUSE_LABELS[change['cause']]}]** "
                f"{change['subject']} `{change['scope']}` `{change['ip'] or ''}`"
                f"（{change['ref'] or ''}）：{change['detail']}")
            lines.append(f"  - 锚点：{' '.join(_anchor_text(a) for a in change['anchors'])}")
            lines.append(f"  - 变化前：`{before}`")
            lines.append(f"  - 变化后：`{after}`")
        lines.append('')
    lines += [
        '## 回查指引',
        '',
        '浏览器工作台「主备交接」页中，本报告的每个刻度与地址芯片可直接跳转到',
        '「地址池」帧刻度与地址履历；命令行可使用上述锚点记号 '
        '`[scope · tick N · event]` 与 `[scope · ip]` 定位。',
        '',
    ]
    return '\n'.join(lines)
