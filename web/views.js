import {colors, describeReply, word} from './words.js';
import {drawCapacity} from './timeline.js';

export const byId = name => document.getElementById(name);

export function table(target, titles, rows, empty = '没有记录。') {
  if (!rows.length) {
    const message = document.createElement('p');
    message.className = 'empty-row';
    message.textContent = empty;
    target.replaceChildren(message);
    return;
  }
  const grid = document.createElement('table');
  const head = grid.createTHead().insertRow();
  for (const title of titles) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = title;
    head.append(cell);
  }
  const body = grid.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const value of row) line.insertCell().textContent = value ?? '—';
  }
  target.replaceChildren(grid);
}

export function renderTimeline(board, scope, tick) {
  drawCapacity(byId('timeline'), byId('legend'), board.timeline[scope], board.horizon, tick);
}

export function renderFrame(frame) {
  byId('metrics').replaceChildren(...Object.entries(colors).map(([key, color]) => {
    const element = document.createElement('div');
    element.className = 'metric';
    element.style.setProperty('--metric-color', color);
    const label = document.createElement('span');
    const number = document.createElement('strong');
    label.textContent = word(key);
    number.textContent = frame.capacity[key];
    element.append(label, number);
    return element;
  }));
  table(byId('active'), ['地址', '终端', '状态', '到期刻度'], frame.active.map(row => [
    row.ip, row.client, word(row.state), row.until,
  ]), '此帧没有活动地址。');
  table(byId('exchanges'), ['事件', '操作', '答复', '原因'], frame.exchanges.map(row => [
    row.event.id, word(row.event.kind), describeReply(row.reply, row.ip), word(row.reason),
  ]), '此刻度没有该作用域的交换。');
}

export function renderHistory(report) {
  table(byId('history'), ['刻度', '事件', '变化', '状态', '终端', '到期'], report.transitions.map(row => [
    row.tick, row.event, word(row.cause), word(row.after?.state), row.after?.client ?? row.before?.client,
    row.after?.until,
  ]), report.eligible ? '录制中没有该地址的状态变化。' : '该地址不属于池范围。');
}

export function renderRelays(relays, moves) {
  table(byId('relays'), ['中继', '线路', '作用域', '附着判断', '事件归因'], relays.map(row => [
    row.relay, row.circuit, row.declared_scope, word(row.problem ?? '已启用'),
    Object.entries(row.reasons).map(([key, count]) => `${word(key)} ${count}`).join(' · '),
  ]));
  table(byId('moves'), ['刻度', '终端', '原作用域', '新作用域', '原地址', '新地址', '重叠截止'], moves.map(row => [
    row.tick, row.client, row.from, row.to, row.old_ip, row.new_ip, row.overlap_until,
  ]));
}

export function renderEvidence(report) {
  byId('evidence-summary').textContent = Object.entries(report.summary)
    .map(([key, value]) => `${word(key)} ${value}`).join(' · ');
  table(byId('expected'), ['事件', '刻度', '线路', '监听覆盖', '预期', '实见', '判断'], report.rows.map(row => [
    row.event, row.tick, row.circuit, row.covered ? '已覆盖' : '无覆盖', describeReply(row.expected, row.ip),
    describeReply(row.observed?.reply, row.observed?.ip), word(row.status),
  ]));
}

export function renderComparison(report) {
  const name = report.patch.scope;
  const old = report.baseline[name];
  const next = report.candidate[name];
  const counts = Object.entries(report.count).map(([key, count]) => `${word(key)} ${count}`);
  byId('comparison-summary').textContent = [
    `最低动态可用 ${old.min_free} → ${next.min_free}`,
    `绑定峰值 ${old.peak_bound} → ${next.peak_bound}`, ...counts,
  ].join(' · ');
  table(byId('differences'), ['事件', '刻度', '变化', '原方案', '原截止', '候选', '候选截止'], report.differences.map(row => [
    row.event, row.tick, word(row.kind), `${describeReply(row.before.reply, row.before.ip)} · ${word(row.before.reason)}`,
    row.before.until, `${describeReply(row.after.reply, row.after.ip)} · ${word(row.after.reason)}`, row.after.until,
  ]), '候选没有改变交换结果。');
}

export function renderRetirement(report) {
  const scheduled = report.status === 'scheduled';
  byId('retire-blockers-card').hidden = scheduled;
  byId('retire-isolation-card').hidden = scheduled;
  byId('retire-changed-card').hidden = !scheduled;
  if (scheduled) {
    byId('retire-summary').textContent = `可排期 · 全部退完于刻度 ${report.completion}`;
    table(byId('retire-schedule'),
      ['批次', '地址数', '切换停发刻度', '允许窗口', '最后占用退出', '退池截止', '依赖'],
      report.schedule.map(row => [
        row.batch, row.size, row.switch, `[${row.window[0]}, ${row.window[1]}]`, row.drained,
        row.deadline, row.depends_on.join('、') || '—',
      ]));
    table(byId('retire-protected'), ['事件', '刻度', '终端', '操作', '答复'],
      report.protected.map(row => [row.event, row.tick, row.client, word(row.kind), describeReply(row.reply, row.ip)]),
      '窗口内没有受保护终端的成功绑定或续租。');
    table(byId('retire-changed'), ['事件', '刻度', '终端', '操作', '原答复', '现答复', '现原因'],
      report.changed.exchanges.map(row => [
        row.event, row.tick, row.client, word(row.op), describeReply(row.before.reply, row.before.ip),
        describeReply(row.after.reply, row.after.ip), word(row.after.reason),
      ]), '没有交换因退池改变。');
    return;
  }
  byId('retire-summary').textContent = `无合规排期 · ${report.blockers.length} 条受阻明细`;
  const attempt = report.attempt;
  table(byId('retire-schedule'), ['批次', '切换停发刻度', '最后占用退出', '退池截止', '结论'],
    (attempt?.schedule ?? []).map(row => [
      row.batch, row.switch, row.drained ?? '窗口内未退完', row.deadline, word(row.ok ? 'on_time' : 'overdue'),
    ]), attempt ? '没有记录。' : '切换窗口、批间依赖与每刻度上限互斥，给不出参考排期。');
  table(byId('retire-blockers'), ['类型', '批次', '说明'], report.blockers.map(row => [
    word(row.kind), row.batch ?? '—', row.detail,
  ]));
  table(byId('retire-stuck'), ['批次', '地址', '终端', '状态', '占用截止', '来源事件'],
    report.blockers.flatMap(row => (row.addresses ?? [])
      .filter(item => typeof item === 'object')
      .map(item => [row.batch ?? '—', item.ip, item.client, word(item.state), item.until, item.event])),
    '没有卡在池内的地址。');
  table(byId('retire-isolation'),
    ['批次', '允许窗口', '退池截止', '单独可行', '核对切换刻度', '最后占用退出'],
    report.isolation.map(row => [
      row.batch, `[${row.window[0]}, ${row.window[1]}]`, row.deadline,
      word(row.feasible === null ? 'unchecked' : row.feasible ? 'yes' : 'no'),
      row.switch ?? '—', row.drained ?? '窗口内未退完',
    ]));
  const missed = new Map();
  for (const row of report.blockers.flatMap(item => item.events ?? [])) missed.set(row.event, row);
  for (const row of attempt?.protected_missed ?? []) missed.set(row.event, row);
  table(byId('retire-protected'), ['事件', '刻度', '终端', '操作', '应有答复'],
    [...missed.values()].map(row => [row.event, row.tick, row.client, word(row.kind), 'ACK']),
    '没有受保护请求被破坏。');
}
