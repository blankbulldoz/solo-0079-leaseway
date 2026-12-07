import {byId, renderComparison, renderEvidence, renderFrame, renderHistory, renderRelays, renderTimeline} from './views.js';
import {renderDrill} from './drill.js';

const state = {recording: null, board: null, scope: null, tick: 0};
const drillState = {sequence: null, stageIndex: 0, opening: false};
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
async function selectScope(id) {
  state.scope = id;
  document.querySelectorAll('#scopes button').forEach(item => item.setAttribute('aria-current', item.dataset.scope === state.scope));
  byId('history').replaceChildren();
  const scope = state.board?.scopes.find(item => item.id === id);
  if (scope) byId('patch').value = JSON.stringify({scope: id, ranges: scope.ranges}, null, 2);
  byId('seal').disabled = true;
  await refreshFrame();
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
    button.addEventListener('click', () => { selectScope(scope.id).catch(fail); });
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
async function openYardDemo() {
  try { await importRecording(await (await fetch('/examples/yard.json')).json()); }
  catch (error) { fail(error); }
}
byId('demo').addEventListener('click', openYardDemo);
byId('empty-yard').addEventListener('click', openYardDemo);
byId('empty-drill').addEventListener('click', () => { openBuiltinDrill(); });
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
function renderDrillView() {
  if (!drillState.sequence) return;
  renderDrill(drillState.sequence, {
    stageIndex: drillState.stageIndex,
    onStage: index => { drillState.stageIndex = index; renderDrillView(); },
    onAnchor: goDrillAnchor,
  });
}
async function openDrillScenario(scenario) {
  if (drillState.opening) return;
  drillState.opening = true;
  try {
    const sequence = await api('/api/drills/run', jsonOptions({scenario}));
    drillState.sequence = sequence;
    drillState.stageIndex = 0;
    renderDrillView();
    message(`已运行交接演练：${sequence.drill.caption}`);
    // 把工况内嵌底账导入工作台，报告锚点可跳回同一录制的帧刻度与地址履历。
    try {
      const recording = await api('/api/recordings', jsonOptions(scenario.base));
      await loadBoard(recording.id);
    } catch (error) { fail(error); }
    const visiblePanel = document.querySelector('.panel:not([hidden])');
    if (visiblePanel?.id !== 'drill') {
      document.querySelector('#tabs button[data-panel="drill"]').click();
    }
  } catch (error) {
    fail(error);
  } finally {
    drillState.opening = false;
  }
}
async function openBuiltinDrill() {
  try {
    const scenario = await (await fetch('/examples/handoff-drill.json')).json();
    await openDrillScenario(scenario);
  } catch (error) { fail(error); }
}
async function goDrillAnchor(anchor) {
  document.querySelector('#tabs button[data-panel="replay"]').click();
  if (!state.board) { message('底账尚未载入，无法回查帧与地址', true); return; }
  if (anchor.scope && state.board.scopes.some(scope => scope.id === anchor.scope)
      && state.scope !== anchor.scope) {
    await selectScope(anchor.scope);
  }
  if (anchor.tick != null) {
    state.tick = Math.max(0, Math.min(Number(byId('tick').max) || 0, Number(anchor.tick)));
    byId('tick').value = state.tick;
    await refreshFrame();
  }
  if (anchor.ip) {
    byId('ip').value = anchor.ip;
    try {
      const report = await api(`/api/recordings/${state.recording}/address?scope=${encodeURIComponent(anchor.scope || state.scope)}&ip=${encodeURIComponent(anchor.ip)}`);
      renderHistory(report);
      byId('history').scrollIntoView({behavior: 'smooth', block: 'nearest'});
    } catch (error) { fail(error); }
  }
}
byId('drill-open').addEventListener('click', () => openBuiltinDrill());
byId('drill-import').addEventListener('change', async event => {
  const [file] = event.target.files;
  if (!file) return;
  try { await openDrillScenario(JSON.parse(await file.text())); }
  catch (error) { fail(error); }
  event.target.value = '';
});
byId('drill-reset').addEventListener('click', () => {
  drillState.stageIndex = 0;
  renderDrillView();
});
document.querySelectorAll('#tabs button').forEach(button => button.addEventListener('click', () => {
  document.querySelectorAll('#tabs button').forEach(item => item.removeAttribute('aria-current'));
  button.setAttribute('aria-current', 'page');
  document.querySelectorAll('.panel').forEach(panel => { panel.hidden = panel.id !== button.dataset.panel; });
  if (button.dataset.panel === 'replay') draw();
  if (button.dataset.panel === 'drill' && !drillState.sequence && !drillState.opening) openBuiltinDrill();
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
