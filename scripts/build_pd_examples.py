#!/usr/bin/env python3
"""生成租径 DHCPv6 PD 两个示例录制并校验演练弧线。

- examples/pd-fragment.json：小聚合 /56 内 4 个 /58 大格各被一个稀疏 /60
  锚点占住，制造“有空位却凑不出大块”，续租/释放/到期依次改变 /58 结果。
- examples/pd-sparse32.json：2001:db8::/32 大聚合中只有稀疏 /48 委派，
  验证超大网格的剩余供给核算与帧查询。

生成后会用正式的加载器与回放器断言关键刻度，避免示例与引擎语义漂移。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from leaseway.pd.document import load_pd_recording  # noqa: E402
from leaseway.pd.engine import replay_pd  # noqa: E402
from leaseway.pd.read import pd_frame  # noqa: E402

EXAMPLES = ROOT / 'examples'


def req(eid, tick, seq, duid, iaid, length, pool='agg'):
    return {'id': eid, 'tick': tick, 'seq': seq, 'kind': 'request',
            'duid': duid, 'iaid': iaid, 'pool': pool, 'length': length}


def renew(eid, tick, seq, duid, iaid, prefix, pool='agg'):
    return {'id': eid, 'tick': tick, 'seq': seq, 'kind': 'renew',
            'duid': duid, 'iaid': iaid, 'pool': pool, 'prefix': prefix}


def release(eid, tick, seq, duid, iaid, prefix, pool='agg'):
    return {'id': eid, 'tick': tick, 'seq': seq, 'kind': 'release',
            'duid': duid, 'iaid': iaid, 'pool': pool, 'prefix': prefix}


def base_doc(caption, horizon, cidr, preferred, valid, lengths):
    return {'format': 1, 'family': 'dhcpv6-pd', 'caption': caption,
            'horizon': horizon,
            'prefixes': [{'id': 'agg', 'cidr': cidr,
                          'preferred_ticks': preferred, 'valid_ticks': valid,
                          'lengths': lengths}],
            'events': []}


def decisions_by_id(raw):
    recording = load_pd_recording(raw)
    run = replay_pd(recording)
    return {d.event.key: d for d in run.decisions}, run, recording


def build_fragment():
    # 聚合 /56：4 个 /58 大格（Q0..Q3），每个 /58 含 4 个 /60 小格。
    doc = base_doc('北郊汇聚 · 大块碎片演练', 28, '2001:db8:b000::/56', 5, 15, [58, 60])
    events = []
    anchor_ids, anchor_duids, anchor_iaids = [], [], []
    # 同一刻度按 seq 低位分配：每 4 个 /60 槽位为一组，组首是持久锚点 A_q，
    # 其余 3 个是临时填充块，稍后释放，只留每大格一个稀疏锚点。
    seq = 0
    for q in range(4):
        aid = f'setup-a{q}'
        duid = f'00:01:00:01:0d:00:b0:0{q}'
        iaid = 1100 + q
        anchor_ids.append(aid)
        anchor_duids.append(duid)
        anchor_iaids.append(iaid)
        events.append(req(aid, 0, seq, duid, iaid, 60))
        seq += 1
        for k in range(3):
            fid = f'setup-f{q}-{k}'
            events.append(req(fid, 0, seq,
                              f'00:01:00:01:0d:00:f{q:x}:{k+1:02x}',
                              1200 + q * 10 + k, 60))
            seq += 1
    setup = {**doc, 'events': events}
    setup_decisions, _, _ = decisions_by_id(setup)
    anchor_prefixes = [setup_decisions[aid].prefix for aid in anchor_ids]
    assert anchor_prefixes == [
        '2001:db8:b000::/60', '2001:db8:b000:40::/60',
        '2001:db8:b000:80::/60', '2001:db8:b000:c0::/60'], anchor_prefixes
    # 四个 /58 大格的首块与各锚点同位。
    quarter_prefixes = [p.replace('/60', '/58') for p in anchor_prefixes]
    # tick 1 释放全部 12 个临时填充块。
    rel_seq = 0
    for q in range(4):
        for k in range(3):
            fid = f'setup-f{q}-{k}'
            prefix = setup_decisions[fid].prefix
            duid = f'00:01:00:01:0d:00:f{q:x}:{k+1:02x}'
            iaid = 1200 + q * 10 + k
            events.append(release(f'rel-f{q}-{k}', 1, rel_seq, duid, iaid, prefix))
            rel_seq += 1
    # 演练主线：
    # t8  大网甲申请 /58：四格都有已弃用但仍有效的锚点 -> 碎片拒绝。
    events.append(req('drill-fail-1', 8, 0, '00:01:00:01:0d:00:90:01', 2001, 58))
    # t10 续租 A0：弃用块回到首选并延长有效边界到 t25。
    events.append(renew('drill-renew-a0', 10, 0, anchor_duids[0], anchor_iaids[0],
                        anchor_prefixes[0]))
    # t13 显式释放 A2（Q2 锚点），Q2 立即腾出。
    events.append(release('drill-release-a2', 13, 0, anchor_duids[2], anchor_iaids[2],
                          anchor_prefixes[2]))
    # t14 大网乙申请 /58：Q0 被续租锚点占、Q1 被 A1 占、Q2 已释放 -> 拿到 Q2。
    events.append(req('drill-win-b', 14, 0, '00:01:00:01:0d:00:90:02', 2002, 58))
    # t15 时钟先让 A1、A3 真正到期（同刻度到期优先），A0 续租窗口首选截止转弃用；
    #     大网丙同刻度申请 -> 复用刚失效的 Q1。
    events.append(req('drill-win-c', 15, 0, '00:01:00:01:0d:00:90:03', 2003, 58))
    # t16 大网丁申请 /58 -> Q3（A3 已于 t15 到期）。
    events.append(req('drill-win-d', 16, 0, '00:01:00:01:0d:00:90:04', 2004, 58))
    # t20 大网丙在自己首选截止的同刻度续租：先转弃用，续租后恢复首选并延长。
    events.append(renew('drill-renew-c', 20, 0, '00:01:00:01:0d:00:90:03', 2003,
                        quarter_prefixes[1]))
    # t25 A0 有效到期（续租后的 valid_until），同刻度大网戊申请 -> 复用 Q0。
    events.append(req('drill-win-e', 25, 0, '00:01:00:01:0d:00:90:05', 2005, 58))
    doc['events'] = events
    return doc


def build_sparse32():
    # 2001:db8::/32 上游聚合；只有 5 个稀疏 /48 委派（最低位连续，相对 /32 仍稀疏）。
    doc = base_doc('边网骨干 · /32 稀疏委派供给', 45, '2001:db8::/32', 20, 60,
                   [48, 52, 56, 60, 64])
    events = []
    duids = [f'00:01:00:01:0d:32:00:0{i}' for i in range(5)]
    for i in range(5):
        events.append(req(f's32-r{i}', 0, i, duids[i], 3100 + i, 48))
    # t10 续租第 2 个 /48（2001:db8:1::/48）。
    events.append(renew('s32-renew-r1', 10, 0, duids[1], 3101, '2001:db8:1::/48'))
    # t20 释放第 4 个 /48（2001:db8:3::/48）。
    events.append(release('s32-release-r3', 20, 0, duids[3], 3103,
                          '2001:db8:3::/48'))
    # t30 申请 /56：最低位可落块应落在刚释放的 2001:db8:3::/48 内首块。
    events.append(req('s32-request-56', 30, 0, '00:01:00:01:0d:32:90:01', 3201, 56))
    # t35 申请 /64：在剩余稀疏空间中取得最低 /64。
    events.append(req('s32-request-64', 35, 0, '00:01:00:01:0d:32:90:02', 3202, 64))
    doc['events'] = events
    return doc


def supply_at(doc, tick, length):
    recording = load_pd_recording(doc)
    frame = pd_frame(recording, tick, 'agg')
    row = next(row for row in frame['supply'] if row['length'] == length)
    return frame, row


def verify_fragment(doc):
    recording = load_pd_recording(doc)
    run = replay_pd(recording)
    by_id = {d.event.key: d for d in run.decisions}

    f8, s58_8 = supply_at(doc, 8, 58)
    assert s58_8['available_blocks'] == 0 and s58_8['state'] == 'fragmented', s58_8
    s60_8 = next(r for r in f8['supply'] if r['length'] == 60)
    assert s60_8['available_blocks'] == 12 and s60_8['state'] == 'allocatable', s60_8
    assert by_id['drill-fail-1'].reply == 'nak'
    assert by_id['drill-fail-1'].reason == 'fragmented'

    f12, s58_12 = supply_at(doc, 12, 58)
    assert s58_12['state'] == 'fragmented' and s58_12['available_blocks'] == 0

    # t13 释放 A2 后，t14 大网乙拿到 Q2。
    assert by_id['drill-release-a2'].reason == 'released'
    win_b = by_id['drill-win-b']
    assert win_b.reply == 'delegate' and win_b.prefix == '2001:db8:b000:80::/58', win_b
    # t15 同刻度 A1/A3 到期优先；大网丙复用 Q1。
    win_c = by_id['drill-win-c']
    assert win_c.prefix == '2001:db8:b000:40::/58', win_c
    # t16 大网丁拿到 Q3。
    win_d = by_id['drill-win-d']
    assert win_d.prefix == '2001:db8:b000:c0::/58', win_d
    # t25 A0 到期后大网戊复用 Q0。
    win_e = by_id['drill-win-e']
    assert win_e.prefix == '2001:db8:b000::/58', win_e

    # 关键边界刻度：A0 在 t5 首选转弃用，t10 续租恢复首选，t15 再次转弃用，t25 真正失效。
    causes = [(row.tick, row.cause) for row in run.registry.journal
              if row.duid == '00:01:00:01:0d:00:b0:00' and row.iaid == 1100]
    assert (5, 'preferred_expiry') in causes, causes
    assert (10, 'renew') in causes, causes
    assert (15, 'preferred_expiry') in causes, causes
    assert (25, 'valid_expiry') in causes, causes

    # t27 四个 /58 大格全部被大块占满 -> 零可分配且归类为空间用完（而非碎片）。
    f27, s58_27 = supply_at(doc, 27, 58)
    assert s58_27['available_blocks'] == 0 and s58_27['state'] == 'exhausted', s58_27
    assert s58_27['total_blocks'] == 4

    print('[fragment] 弧线校验通过：')
    for tick, label in [(0, '导入'), (8, '碎片拒绝'), (14, '释放后获 Q2'),
                        (15, '到期同刻复用 Q1'), (16, '取得 Q3'),
                        (25, '续租块到期后复用 Q0'), (27, '四大格占满=空间用完')]:
        _, row58 = supply_at(doc, tick, 58)
        print(f'  t={tick:>2} {label:<18} /58 可委派 {row58["available_blocks"]}/{row58["total_blocks"]} '
              f'状态={row58["state"]}')


def verify_sparse32(doc):
    recording = load_pd_recording(doc)
    run = replay_pd(recording)
    by_id = {d.event.key: d for d in run.decisions}
    assert by_id['s32-r0'].prefix == '2001:db8::/48'
    assert by_id['s32-r1'].prefix == '2001:db8:1::/48'
    assert by_id['s32-r3'].prefix == '2001:db8:3::/48'

    f0, s48_0 = supply_at(doc, 0, 48)
    assert s48_0['total_blocks'] == 65536 and s48_0['available_blocks'] == 65531, s48_0
    s64_0 = next(r for r in f0['supply'] if r['length'] == 64)
    assert s64_0['total_blocks'] == 1 << 32
    assert s64_0['available_blocks'] == (1 << 32) - 5 * (1 << 16)

    # t20 释放 r3 后 /48 余量回升。
    _, s48_20 = supply_at(doc, 20, 48)
    assert s48_20['available_blocks'] == 65532, s48_20
    assert by_id['s32-release-r3'].reason == 'released'

    # t30 /56 落在刚释放的 /48 首块。
    w56 = by_id['s32-request-56']
    assert w56.reply == 'delegate' and w56.prefix == '2001:db8:3::/56', w56
    w64 = by_id['s32-request-64']
    assert w64.reply == 'delegate' and w64.prefix is not None
    # 帧查询与供给表在终点刻度可用。
    f44 = pd_frame(recording, 44, 'agg')
    assert len(f44['supply']) == 5 and f44['active']
    print('[sparse32] /32 稀疏样本校验通过：')
    for length in (48, 52, 56, 60, 64):
        _, row = supply_at(doc, 44, length)
        print(f'  /{length:<3} 可委派 {row["available_blocks"]:>12} / {row["total_blocks"]:<12} '
              f'{row["state"]}')


def main():
    fragment = build_fragment()
    sparse32 = build_sparse32()
    verify_fragment(fragment)
    verify_sparse32(sparse32)
    for name, doc in [('pd-fragment.json', fragment), ('pd-sparse32.json', sparse32)]:
        path = EXAMPLES / name
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'wrote {path} ({len(doc["events"])} events)')


if __name__ == '__main__':
    main()
