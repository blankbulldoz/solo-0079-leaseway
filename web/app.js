import {byId, renderComparison, renderEvidence, renderFrame, renderHistory, renderLaunch, renderRelays, renderTimeline} from './views.js';

const state = {recording: null, board: null, scope: null, tick: 0, launch: null, launchDigest: null};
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
  byId('tick-input').max = state.board.horizon - 1;
  byId('launch-result').replaceChildren();
  byId('launch-summary').textContent = '';
  byId('launch-digest').textContent = '';
  state.launch = null;
  state.launchDigest = null;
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
function launchPayload() {
  return {tick: Number(byId('tick-input').value), groups: JSON.parse(byId('groups-input').value)};
}
async function submitLaunch() {
  if (!state.recording) return;
  const payload = launchPayload();
  const report = await api(`/api/recordings/${state.recording}/launch-plan`, jsonOptions(payload));
  state.launch = report.normalized_plan;
  state.launchDigest = report.plan_digest;
  renderLaunch(report);
  message(report.feasible ? '联合容量核验通过：所有申请可同时满足' : '联合容量不足：已给出最小不足集合与缺口');
}
byId('launch-form').addEventListener('submit', async event => {
  event.preventDefault();
  try { await submitLaunch(); } catch (error) { fail(error); }
});
byId('launch-rerun').addEventListener('click', async () => {
  try {
    if (!state.launch) { message('请先核验一次规划'); return; }
    const report = await api(`/api/recordings/${state.recording}/launch-plan`, jsonOptions(state.launch));
    renderLaunch(report);
    message(report.plan_digest === state.launchDigest
      ? '同一输入重跑完成：结论、分配与摘要一致'
      : '重跑结果与上次摘要不一致');
  } catch (error) { fail(error); }
});
byId('launch-example').addEventListener('click', async () => {
  try {
    const plan = await (await fetch('/examples/launch-plan.json')).json();
    byId('tick-input').value = plan.tick;
    byId('groups-input').value = JSON.stringify(plan.groups, null, 2);
    message('已填入三组同时上线核验示例，可改刻度后重跑对比');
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
