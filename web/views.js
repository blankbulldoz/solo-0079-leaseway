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

function causeText(cause) {
  if (cause.kind === 'attachment') {
    if (cause.effect === 'scope') {
      return `${cause.relay} / ${cause.circuit} 归属 ${cause.from_scope} → ${cause.to_scope}`;
    }
    return `${cause.relay} / ${cause.circuit} ${word(cause.effect)}`;
  }
  if (cause.kind === 'pool') {
    return `${cause.scope} · ${(cause.fields ?? []).map(word).join('、')}`;
  }
  return `${cause.scope} ${cause.ip} · ${cause.baseline.client ?? '空闲'} → ${cause.candidate.client ?? '空闲'}`;
}

function originText(origin) {
  const support = word(origin.attestation);
  const path = origin.paths
    .map(chain => chain.slice(0, -1).join(' ← ') || '本条')
    .join(' / ');
  const root = origin.direct ? causeText(origin.config[0]) : origin.attribution ? word(origin.attribution) : '';
  const claim = origin.support.observation
    ? `实见 ${describeReply(origin.support.observation.reply, origin.support.observation.ip)}`
    : origin.support.coverage === 'outside' ? '监听覆盖外' : '覆盖内无答复观察';
  const baseline = origin.baseline_reply
    ? `重放 ${describeReply(origin.baseline_reply.reply, origin.baseline_reply.ip)}`
    : '重放无答复';
  return `${origin.event} 「${origin.client}」 ${origin.kind} · ${baseline} · ${claim} · ${support}${root ? ` · ${root}` : ''}（经 ${path}）`;
}

export function renderComparison(report) {
  const name = report.patch.scope;
  const old = name ? report.baseline[name] : null;
  const next = name ? report.candidate[name] : null;
  const counts = Object.entries(report.count).map(([key, count]) => `${word(key)} ${count}`);
  const roots = report.roots.map(cause => `改动 ${causeText(cause)}：${cause.affected.length} 个差异`);
  const support = Object.entries(report.support)
    .filter(([key]) => key !== 'origins')
    .map(([key, value]) => `${word(key)} ${value}`);
  byId('comparison-summary').textContent = [
    old && next ? `最低动态可用 ${old.min_free} → ${next.min_free}` : null,
    old && next ? `绑定峰值 ${old.peak_bound} → ${next.peak_bound}` : null,
    ...counts, ...roots,
    ...(support.length ? [`来源 ${support.join(' · ')}`] : []),
  ].filter(Boolean).join(' · ');
  table(byId('differences'), ['事件', '刻度', '变化', '原方案', '原截止', '候选', '候选截止', '原因'], report.differences.map(row => [
    row.event, row.tick, word(row.kind), `${describeReply(row.before.reply, row.before.ip)} · ${word(row.before.reason)}`,
    row.before.until, `${describeReply(row.after.reply, row.after.ip)} · ${word(row.after.reason)}`, row.after.until,
    row.causes.map(causeText).join('; ') || word('scope_changed'),
  ]), '候选没有改变交换结果。');
  table(byId('origins'), ['差异事件', '来源与凭据'], report.differences.flatMap(row =>
    row.origins.map(origin => [row.event, originText(origin)])),
  '没有需要追溯的来源事件。');
}
