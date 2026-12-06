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
  table(byId('expected'), ['事件', '刻度', '线路', '监听覆盖', '预期', '实见', '兼容批次', '判断'], report.rows.map(row => [
    row.event, row.tick, row.circuit, row.covered ? '已覆盖' : '无覆盖', describeReply(row.expected, row.ip),
    row.observed ? describeReply(row.observed.reply, row.observed.ip) : (row.via === 'batch' ? '批次' : '—'),
    row.candidates.join(' ') || '—', word(row.status),
  ]));
  const captures = report.captures ?? [];
  table(byId('captures'), ['批次', '线路', '区间', '答复', '终端', '兼容交换', '判断'], captures.map(row => [
    row.batch, row.circuit, `[${row.start}, ${row.end}]`, describeReply(row.reply, row.ip),
    row.client ?? '—', row.compatible.join(' ') || '—', word(row.status),
  ]), '没有批次答复。');
  table(byId('lines'), ['线路', '批次', '预期交换', '确认', '可能', '无法配对', '证据缺口'], (report.lines ?? []).map(row => [
    row.circuit, row.captures, row.exchanges, row.confirmed, row.possible,
    row.unpaired_replies, row.shortfall,
  ]), '没有批次监听线路。');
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
