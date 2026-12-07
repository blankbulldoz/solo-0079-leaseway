import {byId, renderComparison, renderEvidence, renderFrame, renderHistory, renderRelays, renderRetirement, renderTimeline} from './views.js';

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
const ipToInt = ip => ip.split('.').reduce((value, part) => value * 256 + Number(part), 0);
const intToIp = value => [24, 16, 8, 0].map(shift => (value >>> shift) & 255).join('.');
function dynamicAddresses(scope, limit) {
  const reserved = new Set(scope.reserved.map(row => row.ip));
  const result = [];
  for (const [start, end] of scope.ranges) {
    for (let value = ipToInt(start); value <= ipToInt(end) && result.length < limit; value++) {
      const ip = intToIp(value);
      if (!reserved.has(ip)) result.push(ip);
    }
  }
  return result;
}
function retireTemplate() {
  const scope = currentScope();
  const last = state.board.horizon - 1;
  const batches = dynamicAddresses(scope, 2).map((ip, index) => ({
    id: `b${index + 1}`, addresses: [ip], window: [0, last], deadline: last,
    depends_on: index ? ['b1'] : [],
  }));
  return JSON.stringify({scope: scope.id, per_tick_cap: 1, protected: [], batches}, null, 2);
}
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
  for (const key of ['history', 'relays', 'moves', 'expected', 'evidence-summary', 'differences', 'comparison-summary',
                     'retire-schedule', 'retire-blockers', 'retire-stuck', 'retire-isolation', 'retire-protected', 'retire-changed']) {
    byId(key).replaceChildren();
  }
  for (const key of ['retire-blockers-card', 'retire-isolation-card', 'retire-changed-card']) byId(key).hidden = true;
  byId('retire-summary').textContent = '';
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
      byId('retire-plan').value = retireTemplate();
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
  byId('retire-plan').value = retireTemplate();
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
byId('retire-form').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const id = state.recording;
    const text = byId('retire-plan').value;
    const report = await api(`/api/recordings/${id}/retirement`, jsonOptions(JSON.parse(text)));
    if (state.recording !== id || byId('retire-plan').value !== text) return;
    renderRetirement(report);
    if (report.status === 'scheduled') message(`已排出最早完成刻度 ${report.completion}`);
    else message('没有合规排期，已列出受阻批次、地址与交换', true);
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
new ResizeObserver(() => {
  if (state.board && !byId('replay').hidden) draw();
}).observe(byId('timeline'));
(async () => {
  try {
    await refreshRecordings();
    if (byId('recording').value) await loadBoard(byId('recording').value);
  } catch (error) { fail(error); }
})();
