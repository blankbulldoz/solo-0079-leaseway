import {byId, renderComparison, renderEvidence, renderFrame, renderHistory, renderMerge, renderMergeProof, renderRelays, renderTimeline} from './views.js';

const state = {recording: null, board: null, scope: null, tick: 0, merge: null, mergeReport: null};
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
  state.merge = null;
  state.mergeReport = null;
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
async function refreshMerges() {
  const catalogues = await api('/api/identities');
  byId('merge-select').replaceChildren(...catalogues.map(entry => {
    const option = document.createElement('option');
    option.value = entry.id;
    option.textContent = `${entry.caption} · ${entry.sources.length} 来源`;
    return option;
  }));
  byId('merge-select').disabled = catalogues.length === 0;
}
async function importIdentities(data) {
  const result = await api('/api/identities', jsonOptions(data));
  await refreshMerges();
  await loadMerge(result.id);
  message(`已导入换网合并 ${result.caption}`);
}
async function loadMerge(id) {
  const report = await api(`/api/identities/${id}/merge`);
  state.merge = id;
  state.mergeReport = report;
  byId('merge-select').value = id;
  byId('merge-proof').textContent = '尚未复核。';
  renderMerge(report);
  state.recording = null;
  byId('caption').textContent = report.caption;
  byId('horizon').textContent = `[0, ${report.horizon}) · ${report.sources.length} 份来源`;
  byId('fingerprint').textContent = `合并摘要\n${id}`;
  byId('scopes').replaceChildren(...report.sources.map(source => {
    const item = document.createElement('div');
    item.className = 'source-note';
    const name = document.createElement('strong');
    const detail = document.createElement('small');
    name.textContent = `${source.id} · ${source.source}`;
    detail.textContent = `[${source.window[0]}, ${source.window[1]}) · ${source.caption}`;
    item.append(name, detail);
    return item;
  }));
  byId('empty').hidden = true;
  byId('work').hidden = false;
  document.querySelectorAll('#tabs button').forEach(item => {
    if (item.dataset.panel === 'merge') item.setAttribute('aria-current', 'page');
    else item.removeAttribute('aria-current');
  });
  document.querySelectorAll('.panel').forEach(panel => { panel.hidden = panel.id !== 'merge'; });
  message('已打开换网合并');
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
byId('demo-merge').addEventListener('click', async () => {
  try { await importIdentities(await (await fetch('/examples/identities.json')).json()); } catch (error) { fail(error); }
});
byId('import').addEventListener('change', async event => {
  const [file] = event.target.files;
  if (!file) return;
  try { await importRecording(JSON.parse(await file.text())); } catch (error) { fail(error); }
  event.target.value = '';
});
byId('import-merge').addEventListener('change', async event => {
  const [file] = event.target.files;
  if (!file) return;
  try { await importIdentities(JSON.parse(await file.text())); } catch (error) { fail(error); }
  event.target.value = '';
});
byId('merge-select').addEventListener('change', event => loadMerge(event.target.value).catch(fail));
byId('recording').addEventListener('change', event => loadBoard(event.target.value).catch(fail));
byId('merge-verify').addEventListener('click', async () => {
  if (!state.merge) { message('先打开一份换网合并', true); return; }
  try {
    renderMergeProof(await api(`/api/identities/${state.merge}/verify`));
    message('来源编号与重放复核通过');
  } catch (error) { fail(error); }
});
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
  if (button.dataset.panel === 'merge' && state.mergeReport) renderMerge(state.mergeReport);
}));
new ResizeObserver(() => {
  if (state.board && !byId('replay').hidden) draw();
}).observe(byId('timeline'));
(async () => {
  try {
    await Promise.all([refreshRecordings(), refreshMerges()]);
    if (byId('recording').value) await loadBoard(byId('recording').value);
  } catch (error) { fail(error); }
})();
