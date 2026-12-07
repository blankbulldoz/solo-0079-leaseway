import {byId, renderComparison, renderEvidence, renderFrame, renderHistory, renderRelays, renderTimeline, table} from './views.js';
import {word} from './words.js';

const state = {recording: null, board: null, scope: null, tick: 0};
const api = async (url, options = {}) => {
  const response = await fetch(url, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || '请求未完成');
  return value;
};
const jsonOptions = value => ({method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)});
let statusTimer;
let boardRequest = 0;
let frameRequest = 0;
function message(text, error = false) {
  clearTimeout(statusTimer);
  const element = byId('status');
  element.textContent = text;
  element.dataset.error = error;
  element.hidden = false;
  if (!error) statusTimer = window.setTimeout(() => { element.hidden = true; }, 4500);
}
function fail(error) { message(error.message, true); }
function currentScope() { return state.board.scopes.find(scope => scope.id === state.scope); }
function draw() {
  const scope = currentScope();
  if (!scope) return;
  byId('tick').value = state.tick;
  byId('tick-label').value = state.tick;
  renderTimeline(state.board, scope.id, state.tick);
}
async function loadBoard(id) {
  const request = ++boardRequest;
  const board = await api(`/api/recordings/${id}/board`);
  if (request !== boardRequest) return;
  state.recording = id;
  state.board = board;
  state.tick = 0;
  byId('seal').disabled = true;
  for (const key of ['history', 'relays', 'moves', 'expected', 'evidence-summary', 'differences', 'comparison-summary']) {
    byId(key).replaceChildren();
  }
  state.scope = state.board.scopes[0].id;
  byId('caption').textContent = state.board.caption;
  byId('horizon').textContent = `[0, ${state.board.horizon}) · ${state.board.event_count} 个事件`;
  byId('tick').max = state.board.horizon - 1;
  byId('tick').value = 0;
  byId('fingerprint').textContent = `录制摘要\n${id}`;
  byId('scopes').replaceChildren(...state.board.scopes.map(scope => {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.scope = scope.id;
    button.setAttribute('aria-current', scope.id === state.scope);
    const name = document.createElement('strong');
    const prefix = document.createElement('small');
    name.textContent = scope.id;
    prefix.textContent = scope.cidr;
    button.append(name, prefix);
    button.addEventListener('click', () => {
      state.scope = scope.id;
      document.querySelectorAll('#scopes button').forEach(item => item.setAttribute('aria-current', item.dataset.scope === state.scope));
      byId('history').replaceChildren();
      byId('patch').value = JSON.stringify({scope: state.scope, ranges: scope.ranges}, null, 2);
      byId('seal').disabled = true;
      refreshFrame();
    });
    return button;
  }));
  byId('recording').value = id;
  byId('recording').disabled = false;
  byId('empty').hidden = true;
  byId('work').hidden = false;
  byId('patch').value = JSON.stringify({scope: state.scope, ranges: state.board.scopes[0].ranges}, null, 2);
  await refreshFrame();
  try {
    const [relays, evidence] = await Promise.all(['relays', 'evidence'].map(action => api(`/api/recordings/${id}/${action}`)));
    if (request !== boardRequest) return;
    renderRelays(relays, board.moves);
    renderEvidence(evidence);
  } catch (error) { if (request === boardRequest) fail(error); }
}
async function refreshFrame() {
  const request = ++frameRequest;
  try {
    const frame = await api(`/api/recordings/${state.recording}/frame?scope=${encodeURIComponent(state.scope)}&tick=${state.tick}`);
    if (request !== frameRequest) return;
    renderFrame(frame);
    draw();
  } catch (error) { if (request === frameRequest) fail(error); }
}
async function importRecording(data) {
  const result = await api('/api/recordings', jsonOptions(data));
  await refreshRecordings();
  await loadBoard(result.id);
  message(`已导入 ${result.caption}`);
}
async function refreshRecordings() {
  const records = await api('/api/recordings');
  byId('recording').replaceChildren(...records.map(record => {
    const option = document.createElement('option');
    option.value = record.id;
    option.textContent = `${record.caption} · ${record.event_count} 事件`;
    return option;
  }));
  byId('recording').disabled = records.length === 0;
}
function download(name, data) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'}));
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}
byId('demo').addEventListener('click', async () => {
  try { await importRecording(await (await fetch('/examples/yard.json')).json()); } catch (error) { fail(error); }
});
byId('import').addEventListener('change', async event => {
  const [file] = event.target.files;
  if (!file) return;
  try { await importRecording(JSON.parse(await file.text())); } catch (error) { fail(error); }
  event.target.value = '';
});
byId('recording').addEventListener('change', event => loadBoard(event.target.value).catch(fail));
byId('tick').addEventListener('input', async event => {
  state.tick = Number(event.target.value);
  await refreshFrame();
});
byId('lookup').addEventListener('submit', async event => {
  event.preventDefault();
  try { renderHistory(await api(`/api/recordings/${state.recording}/address?scope=${encodeURIComponent(state.scope)}&ip=${encodeURIComponent(byId('ip').value)}`)); }
  catch (error) { fail(error); }
});
byId('patch').addEventListener('input', () => { byId('seal').disabled = true; });
byId('proposal').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const id = state.recording;
    const text = byId('patch').value;
    const comparison = await api(`/api/recordings/${id}/compare`, jsonOptions(JSON.parse(text)));
    if (state.recording !== id || byId('patch').value !== text) return;
    renderComparison(comparison);
    byId('seal').disabled = false;
    message('候选改动已完成双侧重放');
  } catch (error) { fail(error); }
});
byId('seal').addEventListener('click', async () => {
  try {
    const result = await api(`/api/recordings/${state.recording}/handoffs`, jsonOptions(JSON.parse(byId('patch').value)));
    const packet = await api(`/api/handoffs/${result.id}`);
    download(`leaseway-${result.id}.json`, packet);
    message('已下载可独立复核的交接凭据');
  } catch (error) { fail(error); }
});
byId('verify').addEventListener('change', async event => {
  const [file] = event.target.files;
  if (!file) return;
  try {
    const result = await api('/api/handoffs/verify', jsonOptions(JSON.parse(await file.text())));
    byId('verified').textContent = `复核通过 · 录制 ${result.recording_id.slice(0, 12)}… · 结果 ${result.result_id.slice(0, 12)}…`;
    message('交接凭据复核通过');
  } catch (error) { fail(error); }
  event.target.value = '';
});
document.querySelectorAll('#tabs button').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('#tabs button').forEach(item => item.removeAttribute('aria-current'));
  button.setAttribute('aria-current', 'page');
  document.querySelectorAll('.panel').forEach(panel => { panel.hidden = panel.id !== button.dataset.panel; });
  if (button.dataset.panel === 'replay') draw();
}));

// ---- 旧 dhcpd.leases 迁移入口 ----
const migrationState = {after: null, scopes: null};
const readTextFile = async input => {
  const [file] = input.files;
  if (!file) return null;
  return await file.text();
};
function renderMigrationReport(report) {
  byId('m-status').textContent = report.status === 'rejected' ? '已拒绝确认' : report.status;
  const counts = Object.entries(report.counts || {})
    .map(([key, value]) => `${word(key) === key ? key : word(key)} ${value}`).join(' · ');
  byId('m-summary').textContent =
    `交班点 ${report.handover_utc} · 每刻度 ${report.tick_seconds} 秒 · 完整声明 ${report.leases?.complete_declarations ?? 0} 条 / 权威 IP ${report.leases?.authoritative_ips ?? 0} 个`
    + (counts ? ` · 分类 ${counts}` : '') + (report.seed_count != null ? ` · 起始状态 ${report.seed_count} 条` : '');
  table(byId('m-findings'), ['级别', '代码', '地址', '说明'],
    (report.findings || []).map(item => [item.severity, item.code, item.ip ?? '—', item.detail || item.message]));
  if (report.entries?.length) {
    table(byId('m-entries'), ['IP', '作用域', '分类', '起始状态', '终端', '到期刻度', '来源声明'],
      report.entries.map(row => [row.ip, row.scope, word(row.classification), word(row.seed_state ?? '—'),
        row.client ?? '—', row.until_tick ?? '不到期', row.ref]));
  }
}
byId('m-leases-file').addEventListener('change', async event => {
  const text = await readTextFile(event.target);
  if (text != null) byId('m-leases').value = text;
  event.target.value = '';
});
byId('m-mapping-file').addEventListener('change', async event => {
  const text = await readTextFile(event.target);
  if (text != null) byId('m-mapping').value = text;
  event.target.value = '';
});
byId('m-after-file').addEventListener('change', async event => {
  const text = await readTextFile(event.target);
  if (text == null) return;
  try {
    migrationState.after = JSON.parse(text);
    byId('m-after-name').textContent = event.target.files[0].name;
  } catch (error) { fail(new Error(`交班后录制不是有效 JSON：${error.message}`)); }
  event.target.value = '';
});
byId('m-scopes-file').addEventListener('change', async event => {
  const text = await readTextFile(event.target);
  if (text == null) return;
  try {
    migrationState.scopes = JSON.parse(text);
    byId('m-scopes-name').textContent = event.target.files[0].name;
  } catch (error) { fail(new Error(`作用域文件不是有效 JSON：${error.message}`)); }
  event.target.value = '';
});
byId('m-sample').addEventListener('click', async () => {
  try {
    const [leases, mapping, after, scopes] = await Promise.all([
      fetch('/examples/migration/campus-active.leases').then(r => { if (!r.ok) throw new Error('样例租约缺失'); return r.text(); }),
      fetch('/examples/migration/mapping.json').then(r => r.json()),
      fetch('/examples/migration/after-shift.json').then(r => r.json()),
      fetch('/examples/migration/scopes.json').then(r => r.json()),
    ]);
    byId('m-leases').value = leases;
    byId('m-mapping').value = JSON.stringify(mapping, null, 2);
    migrationState.after = after;
    migrationState.scopes = scopes;
    byId('m-after-name').textContent = 'after-shift.json（A 样例内置）';
    byId('m-scopes-name').textContent = 'scopes.json（A 样例内置）';
    message('已载入 A 样例；可直接执行迁移，或改粘贴 B 样例租约对照');
  } catch (error) { fail(error); }
});
byId('m-form').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    if (!migrationState.after) throw new Error('请先选择交班后录制 JSON');
    let mapping;
    try { mapping = JSON.parse(byId('m-mapping').value); }
    catch (error) { throw new Error(`映射 JSON 无效：${error.message}`); }
    const payload = {
      leases_text: byId('m-leases').value,
      handover: byId('m-handover').value.trim(),
      tick_seconds: Number(byId('m-tick-seconds').value),
      mapping, after: migrationState.after,
      strict_mapping: byId('m-strict').checked,
    };
    if (migrationState.scopes) payload.scopes = migrationState.scopes;
    const response = await fetch('/api/migrations', jsonOptions(payload));
    const value = await response.json();
    if (!response.ok) {
      if (value.report) renderMigrationReport(value.report);
      throw new Error(value.error || '迁移失败');
    }
    renderMigrationReport(value.report);
    message(`迁移完成：${value.report.status}，正在导入工作台`);
    await importRecording(value.recording);
    document.querySelector('#tabs button[data-panel="replay"]').click();
  } catch (error) { fail(error); }
});
new ResizeObserver(() => {
  if (state.board && !byId('replay').hidden) draw();
}).observe(byId('timeline'));
(async () => {
  try {
    await refreshRecordings();
    if (byId('recording').value) await loadBoard(byId('recording').value);
  } catch (error) { fail(error); }
})();
