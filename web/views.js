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

const span = (start, end) => end === null ? `[${start}, …)` : `[${start}, ${end})`;

export function renderMerge(report) {
  byId('merge-summary').textContent = `${report.sources.length} 份来源 · ${report.devices.length} 台设备 · ${report.horizon} 刻度`;
  table(byId('merge-sources'), ['来源编号', '身份来源', '来源窗口', '事件', '决策', '重放编号'], report.sources.map(row => [
    row.id, row.source, span(row.window[0], row.window[1]), row.event_count,
    row.decision_count, `${row.replay_id.slice(0, 12)}…`,
  ]));

  const deviceRows = [];
  for (const device of report.devices) {
    const leaseRows = device.leases.map(lease => [
      `${device.name}（${device.id}）`, lease.lease, lease.label, `${lease.scope} · ${lease.ip}`,
      span(lease.start, lease.end),
      lease.attested_from === null ? word('no_credentials')
        : `${span(lease.attested_from, lease.attested_to)}${lease.conflict ? ` · ${word('disputed')}` : ''}`,
      lease.end === null ? word('active')
        : `${lease.end} · ${word(lease.release_reason)}${lease.scheduled_until !== null && lease.scheduled_until !== lease.end ? `（原定 ${lease.scheduled_until}）` : ''}`,
    ]);
    deviceRows.push(...leaseRows);
  }
  table(byId('merge-devices'), ['设备', '租约', '标签', '作用域 · 地址', '有效期', '可确认身份', '实际释放'], deviceRows,
    '没有可归属的租约。');

  const changeRows = [];
  for (const device of report.devices) {
    for (const row of device.network_changes) {
      changeRows.push(['换网', `${device.name}（${device.id}）`, row.at,
        `${row.from_scope} · ${row.from_ip} → ${row.to_scope} · ${row.to_ip}`,
        `${row.from_label} → ${row.to_label}`,
        row.old_still_bound_at_start ? `旧地址仍绑定至 ${row.overlap_until}` : `旧地址已于 ${row.old_released_at} 释放`,
        row.old_release_reason === null ? '—' : word(row.old_release_reason)]);
    }
    for (const row of device.identifier_changes) {
      changeRows.push(['换标识', `${device.name}（${device.id}）`, row.at,
        `${row.from_scope} · ${row.to_scope}`, `${row.from_label} → ${row.to_label}`,
        `${row.from_lease} → ${row.to_lease}`, '—']);
    }
  }
  table(byId('merge-changes'), ['变化', '设备', '刻度', '作用域 · 地址', '标签', '旧地址', '释放原因'], changeRows,
    '没有换网或换标识记录。');

  byId('merge-conflicts-summary').textContent = report.conflicts.length
    ? `${report.conflicts.length} 段互斥工单，两侧履历均已保留` : '没有互斥工单。';
  table(byId('merge-conflicts'), ['冲突', '来源', '标签', '区间', '互斥设备', '相关租约'], report.conflicts.map(row => [
    row.id, row.source, row.label, span(row.start, row.end),
    row.devices.join(' · '), row.lease_ids.join(' · '),
  ]), '同一来源的同一标签在每个刻度都只对应一台设备。');

  table(byId('merge-uncredentialed'), ['租约', '来源', '作用域 · 地址', '标签', '无凭证区间'], report.uncredentialed.map(row => [
    row.lease, row.source_id, `${row.scope} · ${row.ip}`, row.label, span(row.start, row.end),
  ]), '每段租约都有工单覆盖。');

  table(byId('merge-coverage'), ['来源', '标签', '来源窗口', '覆盖', '空白时段'], report.coverage.map(row => [
    row.source, row.label, span(row.window[0], row.window[1]),
    row.coverage.map(([start, end]) => span(start, end)).join(' · ') || '—',
    row.gaps.map(([start, end]) => span(start, end)).join(' · ') || '—',
  ]), '没有需要覆盖的标签。');

  const addressRows = [];
  for (const address of report.addresses) {
    for (const epoch of address.epochs) {
      addressRows.push([`${address.source_id} · ${address.scope} · ${address.ip}`, epoch.label,
        span(epoch.start, epoch.end), epoch.devices.join(' · ') || word('no_credentials'),
        epoch.owner_change ? `${word('reuse')}（原 ${epoch.previous_label}）` : '—',
        epoch.released_at === null ? word('active')
          : `${epoch.released_at} · ${epoch.release_reason === null ? '—' : word(epoch.release_reason)}`]);
    }
  }
  table(byId('merge-addresses'), ['来源 · 作用域 · 地址', '标签', '租期', '设备', '换主', '实际释放'], addressRows,
    '没有绑定租约。');
}

export function renderMergeProof(proof) {
  byId('merge-proof').textContent = `复核通过 · 来源 ${proof.source_ids.join(' · ')} · 重放 ${proof.replay_ids.map(id => id.slice(0, 12) + '…').join(' · ')}`;
}
