#!/usr/bin/env python3
"""DHCPv6 前缀委派入口的 bounded 验收脚本（纯标准库 + 项目代码）。

覆盖：
1. 两个内置示例的加载、回放弧线与供给分类；
2. 录制校验的关键拒绝路径；
3. 真实 HTTP 入口（/api/pd/...、/pd/ 静态工作面）与 DHCPv4 入口回归。

运行：python3 scripts/verify_pd.py
"""
import json
import sys
import tempfile
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from leaseway.errors import Invalid  # noqa: E402
from leaseway.pd.document import load_pd_recording  # noqa: E402
from leaseway.pd.engine import replay_pd  # noqa: E402
from leaseway.pd.read import identity_history, pd_frame  # noqa: E402
from leaseway.web.server import make_server  # noqa: E402

EXAMPLES = ROOT / 'examples'
FRAGMENT = json.loads((EXAMPLES / 'pd-fragment.json').read_text(encoding='utf-8'))
SPARSE = json.loads((EXAMPLES / 'pd-sparse32.json').read_text(encoding='utf-8'))
CHECKS = 0


def check(condition, label):
    global CHECKS
    assert condition, f'验收失败：{label}'
    CHECKS += 1
    print(f'  ✓ {label}')


def supply(doc, tick, length, pool='agg'):
    frame = pd_frame(load_pd_recording(doc), tick, pool)
    return frame, next(row for row in frame['supply'] if row['length'] == length)


def verify_scenario_logic():
    print('[1] 碎片演练语义弧线')
    recording = load_pd_recording(FRAGMENT)
    run = replay_pd(recording)
    by_id = {d.event.key: d for d in run.decisions}

    _, row8 = supply(FRAGMENT, 8, 58)
    check(row8['available_blocks'] == 0 and row8['state'] == 'fragmented',
          't8：/58 零可分配且归类为碎片（空位聚不成大块）')
    _, row60 = supply(FRAGMENT, 8, 60)
    check(row60['available_blocks'] == 12 and row60['state'] == 'allocatable',
          't8：/60 仍有 12 块可委派（有空位）')
    check(by_id['drill-fail-1'].reply == 'nak' and by_id['drill-fail-1'].reason == 'fragmented',
          't8 大网甲 /58 申请被拒，原因 fragmented')

    _, row12 = supply(FRAGMENT, 12, 58)
    check(row12['state'] == 'fragmented', 't12：续租 A0 后 /58 仍被碎片占住')

    check(by_id['drill-release-a2'].reason == 'released', 't13 释放 A2 成功')
    check(by_id['drill-win-b'].prefix == '2001:db8:b000:80::/58',
          't14 释放改变结果：大网乙取得 Q2 /58')

    check(by_id['drill-win-c'].prefix == '2001:db8:b000:40::/58',
          't15 到期优先：A1 同刻度失效后大网丙复用 Q1')
    check(by_id['drill-win-d'].prefix == '2001:db8:b000:c0::/58',
          't16 大网丁取得 Q3')
    check(by_id['drill-win-e'].prefix == '2001:db8:b000::/58',
          't25 A0 有效到期后大网戊同刻度复用 Q0')

    a0 = identity_history(recording, '00:01:00:01:0d:00:b0:00', 1100, 'agg')
    causes = [(row['tick'], row['cause']) for row in a0['transitions']]
    check((5, 'preferred_expiry') in causes, 'A0：t5 从首选转为弃用')
    check((10, 'renew') in causes, 'A0：t10 续租（弃用回到首选并延界）')
    check((15, 'preferred_expiry') in causes, 'A0：t15 续租窗口再次转弃用')
    check((25, 'valid_expiry') in causes, 'A0：t25 真正失效、块可复用')
    a0_current = [row for row in a0['current']]
    check(not a0_current, 'A0 在录制终点已不在持有表中')

    c = identity_history(recording, '00:01:00:01:0d:00:90:03', 2003, 'agg')
    c_causes = [(row['tick'], row['cause']) for row in c['transitions']]
    check((20, 'preferred_expiry') in c_causes and (20, 'renew') in c_causes,
          '大网丙 t20 同刻度首选转弃用后立即续租恢复')

    _, row27 = supply(FRAGMENT, 27, 58)
    check(row27['available_blocks'] == 0 and row27['state'] == 'exhausted'
          and row27['total_blocks'] == 4, 't27：四个 /58 占满，零余量归类空间用完')

    print('[2] /32 稀疏样本与超大网格供给')
    rs = load_pd_recording(SPARSE)
    run_s = replay_pd(rs)
    bid = {d.event.key: d for d in run_s.decisions}
    check(bid['s32-r0'].prefix == '2001:db8::/48' and bid['s32-r1'].prefix == '2001:db8:1::/48',
          '稀疏 /48 按最低位确定性委派')
    _, s48_0 = supply(SPARSE, 0, 48)
    check(s48_0['total_blocks'] == 65536 and s48_0['available_blocks'] == 65531,
          '/32 内 /48 网格 65536 块，5 个稀疏委派后余 65531')
    _, s64_44 = supply(SPARSE, 44, 64)
    check(s64_44['total_blocks'] == 1 << 32 and 0 < s64_44['available_blocks'] < (1 << 32),
          '/64 网格 2^32 块按区间核算，不枚举')
    _, s48_20 = supply(SPARSE, 20, 48)
    check(s48_20['available_blocks'] == 65532, 't20 释放 2001:db8:3::/48 后 /48 余量回升')
    check(bid['s32-request-56'].prefix == '2001:db8:3::/56',
          't30 /56 落入刚释放的 /48 首块')
    frame44 = pd_frame(rs, 44, 'agg')
    check(len(frame44['supply']) == 5 and len(frame44['active']) >= 5,
          't44 帧同时给出五档长度供给与持有表')


def verify_validation():
    print('[3] 录制校验拒绝路径')
    good = json.loads(json.dumps(FRAGMENT))

    def expect_invalid(mutate, label):
        raw = json.loads(json.dumps(good))
        mutate(raw)
        try:
            load_pd_recording(raw)
        except Invalid:
            check(True, label)
        else:
            raise AssertionError(f'应拒绝：{label}')

    expect_invalid(lambda raw: raw.update(family='dhcpv4'), '错误 family 被拒')
    expect_invalid(lambda raw: raw['prefixes'][0].update(valid_ticks=1),
                   '有效期限短于首选期限被拒')
    expect_invalid(lambda raw: raw['prefixes'].append(dict(raw['prefixes'][0], id='p2',
                   cidr='2001:db8:b000::/56')), '重叠聚合前缀被拒')
    expect_invalid(lambda raw: raw['events'][0].update(iaid=2 ** 32), 'IAID 越界被拒')
    expect_invalid(lambda raw: raw['events'][0].update(length=32),
                   '请求长度短于聚合前缀被拒')
    dup_pos = json.loads(json.dumps(good))
    dup_pos['events'][1]['tick'] = dup_pos['events'][0]['tick']
    dup_pos['events'][1]['seq'] = dup_pos['events'][0]['seq']
    try:
        load_pd_recording(dup_pos)
    except Invalid:
        check(True, '同刻度重复 (tick,seq) 位置被拒')
    else:
        raise AssertionError('重复事件位置应被拒')


def verify_http():
    print('[4] 真实 HTTP 入口与 DHCPv4 回归')
    with tempfile.TemporaryDirectory() as directory, make_server('127.0.0.1', 0, directory) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'

        def request(path, body=None, status=200, raw=False):
            data = json.dumps(body).encode() if body is not None else None
            headers = {'Content-Type': 'application/json'} if data is not None else {}
            req = Request(base + path, data, headers)
            try:
                response = urlopen(req, timeout=5)
            except HTTPError as error:
                response = error
            payload = response.read()
            assert response.code == status, (path, response.code, payload[:200])
            return payload if raw else json.loads(payload)

        html = request('/pd/', raw=True).decode('utf-8')
        check('id="demo-fragment"' in html and '/pd.js' in html and 'DUID + IAID' in html,
              '/pd/ 独立工作面入口存在')
        check(b'renderPdFrame' in request('/pd.js', raw=True), '/pd.js 可加载')
        check(b'renderSupply' in request('/pd-views.js', raw=True), '/pd-views.js 可加载')
        check(b'pdLabels' in request('/pd-words.js', raw=True), '/pd-words.js 可加载')
        check(b'drawPdTimeline' in request('/pd-timeline.js', raw=True), '/pd-timeline.js 可加载')
        check(request('/examples/pd-fragment.json')['family'] == 'dhcpv6-pd',
              '碎片示例静态可达')
        check(request('/examples/pd-sparse32.json')['family'] == 'dhcpv6-pd',
              '/32 示例静态可达')
        check('href="/pd/"' in request('/', raw=True).decode('utf-8'),
              'DHCPv4 首页提供 PD 入口链接')

        key_f = request('/api/pd/recordings', FRAGMENT, 201)['id']
        key_s = request('/api/pd/recordings', SPARSE, 201)['id']
        check(key_f != key_s, '两个示例得到不同内容编号')
        check(len(request('/api/pd/recordings')) == 2, 'PD 目录列出两份录制')
        check(request('/api/pd/recordings', FRAGMENT, 201)['id'] == key_f,
              '重复导入幂等（内容寻址）')

        board = request(f'/api/pd/recordings/{key_f}/board')
        check(board['event_count'] == 36 and board['extrema']['agg']['peak_deprecated'] >= 1,
              'board 返回事件数与弃用峰值')
        frame = request(f'/api/pd/recordings/{key_f}/frame?pool=agg&tick=8')
        row = next(r for r in frame['supply'] if r['length'] == 58)
        check(row['state'] == 'fragmented', 'HTTP frame t8 供给分类正确')
        detail = request(f'/api/pd/recordings/{key_f}/delegation'
                         '?duid=00:01:00:01:0d:00:b0:00&iaid=1100&pool=agg')
        check(any(t['cause'] == 'valid_expiry' and t['tick'] == 25
                  for t in detail['transitions']), 'HTTP DUID+IAID 明细含可复用边界')
        try:
            request(f'/api/pd/recordings/{key_f}/frame?pool=agg&tick=999', status=400)
            check(True, '越界 tick 返回 400')
        except AssertionError:
            raise

        yard = json.loads((EXAMPLES / 'yard.json').read_text(encoding='utf-8'))
        key_v4 = request('/api/recordings', yard, 201)['id']
        v4_frame = request(f'/api/recordings/{key_v4}/frame?scope=loom&tick=8')
        check([(i['event']['id'], i['reply']) for i in v4_frame['exchanges']]
              == [('e16', 'nak'), ('e17', 'offer'), ('e18', 'ack')],
              'DHCPv4 原有帧行为保持不变')
        check(len(request('/api/recordings')) == 1 and len(request('/api/pd/recordings')) == 2,
              '两套录制目录互不干扰')

        server.shutdown()
        thread.join(timeout=2)


def main():
    verify_scenario_logic()
    verify_validation()
    verify_http()
    print(f'\nPD 验收全部通过（{CHECKS} 项断言）。')


if __name__ == '__main__':
    main()
