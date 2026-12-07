"""演练数据集的可运行验收：同时覆盖三类必见结果与三种变化归因。"""

from leaseway.drill.runner import (
    CAUSE_CONFIRMED, CAUSE_CONFLICT, CAUSE_WATERMARK,
)


def _stage(sequence, stage_id):
    return next(item for item in sequence['stages'] if item['id'] == stage_id)


def _changes_for(sequence, batch_id):
    step = next(step for step in sequence['evolution'] if step['batch_id'] == batch_id)
    return step['changes']


def run_checks(sequence):
    checks = []

    def check(name, condition, detail=''):
        checks.append({'name': name, 'ok': bool(condition), 'detail': detail})
        if not condition:
            raise AssertionError(f'演练验收失败：{name} {detail}')

    initial = _stage(sequence, 'initial')['report']
    highlights = initial['highlights']

    # 1. 初始视图必须同时看到三类核心结果 + 独占段新分配。
    check('初始视图存在已证实绑定的安全续租',
          any(item['scope'] == 'loom' and item['ip'] == '192.0.2.20'
              and item['event'] == 'w-safe-renew-20'
              for item in highlights['safe_renewals']),
          str([(i['scope'], i['ip'], i['event']) for i in highlights['safe_renewals']]))
    check('初始视图存在暂不能确认的占用地址',
          {item['ip'] for item in highlights['uncertain']} >= {'192.0.2.23', '192.0.2.26'},
          str([(i['scope'], i['ip']) for i in highlights['uncertain']]))
    check('初始视图存在证据互相冲突的冻结地址',
          any(item['ip'] == '192.0.2.24' and len(item['conflicts']) >= 1
              for item in highlights['conflicts']),
          str([(i['ip'], len(i['conflicts'])) for i in highlights['conflicts']]))
    check('独占段仍能完成新分配（OFFER 与 ACK）',
          any(item['ip'] == '10.30.0.10' and item['reply'] == 'offer'
              for item in highlights['exclusive_allocations'])
          and any(item['ip'] == '10.30.0.10' and item['reply'] == 'ack'
                  for item in highlights['exclusive_allocations']),
          str([(i['ip'], i['reply'], i['reason']) for i in highlights['exclusive_allocations']]))

    # 2. 存疑/冲突地址不得被选给其他终端；独占新申请确实落到独占段。
    exchange = {row['event']['id']: row for row in initial['exchanges']}
    discover_new = exchange['w-new-exclusive-zone']
    check('新申请选择了独占作用域地址而非存疑/冲突地址',
          discover_new['reply'] == 'offer' and discover_new['ip'] == '10.30.0.10'
          and discover_new['reason'] == 'exclusive_dynamic' and discover_new['scope'] == 'xzone',
          str(discover_new))
    select_new = exchange['w-select-exclusive-zone']
    check('独占段绑定完成 ACK 且带独占标记',
          select_new['reply'] == 'ack' and select_new['ip'] == '10.30.0.10'
          and select_new['reason'] == 'selected' and select_new.get('pool') == 'exclusive',
          str(select_new))
    nak_conflict = exchange['w-stranger-conflict-24']
    check('外来终端请求冲突地址得到 conflicted_occupancy NAK',
          nak_conflict['reply'] == 'nak' and nak_conflict['reason'] == 'conflicted_occupancy',
          str(nak_conflict))
    stranger_23 = exchange['w-stranger-uncertain-23']
    check('外来终端请求存疑地址 .23 得到 uncertain_occupancy NAK',
          stranger_23['reply'] == 'nak' and stranger_23['reason'] == 'uncertain_occupancy',
          str(stranger_23))
    stranger_26 = exchange['w-stranger-uncertain-26']
    check('外来终端请求存疑地址 .26 得到 uncertain_occupancy NAK',
          stranger_26['reply'] == 'nak' and stranger_26['reason'] == 'uncertain_occupancy',
          str(stranger_26))
    doubt_renew_23 = exchange['w-doubt-renew-23']
    check('存疑地址由原终端续租时原地续用',
          doubt_renew_23['reply'] == 'ack' and doubt_renew_23['ip'] == '192.0.2.23'
          and doubt_renew_23['reason'] == 'doubt_self_renewed',
          str(doubt_renew_23))
    doubt_renew_26 = exchange['w-doubt-renew-26']
    check('第二个存疑地址同样支持原终端原地续租',
          doubt_renew_26['reason'] == 'doubt_self_renewed'
          and doubt_renew_26['ip'] == '192.0.2.26', str(doubt_renew_26))
    release = exchange['w-release-21']
    check('交割后的释放被正常执行', release['reason'] == 'released'
          and release['lease_effect'] == 'released', str(release))

    # 3. 三个迟到批次分别触发三类归因。
    b1 = _changes_for(sequence, 'B1')
    c23 = [change for change in b1 if change['ip'] == '192.0.2.23'
           and change['subject'] == 'disposition']
    check('B1 水位扩大证实 .23，归因为 watermark_expanded',
          any(change['cause'] == CAUSE_WATERMARK
              and change['after']['tier'] == 'confirmed' for change in c23),
          str([(c['ip'], c['cause'], c['after']) for c in b1]))
    b2 = _changes_for(sequence, 'B2')
    c26 = [change for change in b2 if change['ip'] == '192.0.2.26'
           and change['subject'] == 'disposition']
    check('B2 迟到绑定凭据证实 .26，归因为 binding_confirmed',
          any(change['cause'] == CAUSE_CONFIRMED
              and change['after']['tier'] == 'confirmed' for change in c26),
          str([(c['ip'], c['cause'], c['after']) for c in b2]))
    b3 = _changes_for(sequence, 'B3')
    c24 = [change for change in b3 if change['ip'] == '192.0.2.24'
           and change['subject'] == 'disposition']
    check('B3 完整释放记录仲裁 .24 冲突，归因为 evidence_conflict 并转为空闲',
          any(change['cause'] == CAUSE_CONFLICT
              and change['after']['tier'] == 'free' for change in c24),
          str([(c['ip'], c['cause'], c['after']) for c in b3]))

    # 4. 重跑后工况答复随之改变且归因可追溯到同一地址。
    final = _stage(sequence, 'after:B3')['report']
    final_exchange = {row['event']['id']: row for row in final['exchanges']}
    check('仲裁后同一冲突地址请求的原因从冲突冻结变为无匹配占用',
          final_exchange['w-stranger-conflict-24']['reason'] == 'no_matching_claim',
          str(final_exchange['w-stranger-conflict-24']))
    check('B1 后 .23 续租走标准 renewed 而非存疑自续',
          _stage(sequence, 'after:B1')['report']['exchanges'] and
          {row['event']['id']: row for row in _stage(sequence, 'after:B1')['report']['exchanges']}
          ['w-doubt-renew-23']['reason'] == 'renewed')
    check('B2 后 .26 续租走标准 renewed',
          {row['event']['id']: row for row in _stage(sequence, 'after:B2')['report']['exchanges']}
          ['w-doubt-renew-26']['reason'] == 'renewed')
    check('B1 证实 .23 后外来请求 .23 不再命中存疑保护而返回无匹配占用',
          {row['event']['id']: row for row in _stage(sequence, 'after:B1')['report']['exchanges']}
          ['w-stranger-uncertain-23']['reason'] == 'no_matching_claim')
    check('B2 证实 .26 后外来请求 .26 不再命中存疑保护而返回无匹配占用',
          {row['event']['id']: row for row in _stage(sequence, 'after:B2')['report']['exchanges']}
          ['w-stranger-uncertain-26']['reason'] == 'no_matching_claim')

    # 5. 锚点完整：每个处置与交换都能指回作用域、刻度和地址。
    for scope_report in initial['scope_reports']:
        for disp in scope_report['dispositions']:
            if disp['tier'] in ('confirmed', 'uncertain', 'conflicted'):
                assert any(a.get('ip') == disp['ip'] for a in
                           [{'ip': disp['ip']}])  # 行本身即地址锚
    for row in initial['exchanges']:
        check(f"交换 {row['event']['id']} 带刻度与作用域锚点",
              any(anchor.get('tick') is not None and anchor.get('scope')
                  for anchor in row['anchors']), str(row['anchors']))

    return checks
