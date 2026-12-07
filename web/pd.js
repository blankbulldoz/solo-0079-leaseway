import {byId} from './views.js';
import {renderIdentity, renderPdFrame, renderPdTimeline} from './pd-views.js';

const state = {recording: null, board: null, pool: null, tick: 0};
const api = async (url, options = {}) => {
  const response = await fetch(url, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || '请求未完成');
  return value;
};
const jsonOptions = value => ({method: 'POST', headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(value)});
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
function currentPool() {
  return state.board.pools.find(pool => pool.id === state.pool);
}
function switchPanel(name) {
  document.querySelectorAll('#tabs button').forEach(button => {
    if (button.dataset.panel === name) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  document.querySelectorAll('.panel').forEach(panel => {
    panel.hidden = panel.id !== name;
  });
  if (name === 'pool') drawTimeline();
}
function drawTimeline() {
  if (state.board && state.pool && !byId('pool').hidden) {
    renderPdTimeline(state.board, state.pool, state.tick);
  }
}

async function loadBoard(id) {
  const request = ++boardRequest;
  const board = await api(`/api/pd/recordings/${id}/board`);
  if (request !== boardRequest) return;
  state.recording = id;
  state.board = board;
  state.tick = 0;
  byId('identity-summary').textContent = '';
  for (const key of ['identity-current', 'identity-transitions', 'supply',
    'holders', 'pd-exchanges']) {
    byId(key).replaceChildren();
  }
  state.pool = board.pools[0].id;
  byId('caption').textContent = board.caption;
  byId('horizon').textContent = `[0, ${board.horizon}) · ${board.event_count} 个委派事件`;
  byId('tick').max = board.horizon - 1;
  byId('tick').value = 0;
  byId('tick-label').value = 0;
  byId('fingerprint').textContent = `录制摘要\n${id}`;
  byId('pools').replaceChildren(...board.pools.map(pool => {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.pool = pool.id;
    button.setAttribute('aria-current', pool.id === state.pool);
    const name = document.createElement('strong');
    const prefix = document.createElement('small');
    name.textContent = pool.id;
    prefix.textContent = pool.cidr;
    button.append(name, prefix);
    button.addEventListener('click', () => {
      state.pool = pool.id;
      document.querySelectorAll('#pools button').forEach(item =>
        item.setAttribute('aria-current', item.dataset.pool === state.pool));
      updatePoolNote();
      refreshFrame();
    });
    return button;
  }));
  byId('recording').value = id;
  byId('recording').disabled = false;
  byId('empty').hidden = true;
  byId('work').hidden = false;
  updatePoolNote();
  await refreshFrame();
}

function updatePoolNote() {
  const pool = currentPool();
  if (!pool) return;
  byId('supply-note').textContent =
    `首选 ${pool.preferred_ticks} 刻度后转弃用 · 有效 ${pool.valid_ticks} 刻度后才可复用`;
}

async function refreshFrame() {
  const request = ++frameRequest;
  try {
    const frame = await api(`/api/pd/recordings/${state.recording}/frame?pool=${
      encodeURIComponent(state.pool)}&tick=${state.tick}`);
    if (request !== frameRequest) return;
    renderPdFrame(frame, queryIdentityFromHolder);
    drawTimeline();
  } catch (error) { if (request === frameRequest) fail(error); }
}

async function importPdRecording(data) {
  const result = await api('/api/pd/recordings', jsonOptions(data));
  await refreshPdRecordings();
  await loadBoard(result.id);
  message(`已导入 ${result.caption}`);
}

async function refreshPdRecordings() {
  const records = await api('/api/pd/recordings');
  byId('recording').replaceChildren(...records.map(record => {
    const option = document.createElement('option');
    option.value = record.id;
    option.textContent = `${record.caption} · ${record.event_count} 事件`;
    return option;
  }));
  byId('recording').disabled = records.length === 0;
}

async function queryIdentity(duid, iaid) {
  const url = `/api/pd/recordings/${state.recording}/delegation?duid=${encodeURIComponent(duid)}` +
    `&iaid=${encodeURIComponent(iaid)}&pool=${encodeURIComponent(state.pool)}`;
  const report = await api(url);
  renderIdentity(report);
  byId('identity-duid').value = duid;
  byId('identity-iaid').value = iaid;
  byId('duid').value = duid;
  byId('iaid').value = iaid;
}

function queryIdentityFromHolder(duid, iaid) {
  byId('duid').value = duid;
  byId('iaid').value = iaid;
  queryIdentity(duid, iaid)
    .then(() => switchPanel('identity'))
    .catch(fail);
}

byId('demo-fragment').addEventListener('click', async () => {
  try {
    await importPdRecording(await (await fetch('/examples/pd-fragment.json')).json());
  } catch (error) { fail(error); }
});
byId('demo-sparse').addEventListener('click', async () => {
  try {
    await importPdRecording(await (await fetch('/examples/pd-sparse32.json')).json());
  } catch (error) { fail(error); }
});
byId('import').addEventListener('change', async event => {
  const [file] = event.target.files;
  if (!file) return;
  try { await importPdRecording(JSON.parse(await file.text())); }
  catch (error) { fail(error); }
  event.target.value = '';
});
byId('recording').addEventListener('change', event => loadBoard(event.target.value).catch(fail));
byId('tick').addEventListener('input', async event => {
  state.tick = Number(event.target.value);
  byId('tick-label').value = state.tick;
  await refreshFrame();
});
byId('lookup').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    await queryIdentity(byId('duid').value.trim(), byId('iaid').value.trim());
    switchPanel('identity');
  } catch (error) { fail(error); }
});
byId('identity-form').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    await queryIdentity(byId('identity-duid').value.trim(), byId('identity-iaid').value.trim());
  } catch (error) { fail(error); }
});
document.querySelectorAll('#tabs button').forEach(button => button.addEventListener('click', () => {
  switchPanel(button.dataset.panel);
}));
new ResizeObserver(() => {
  if (state.board && !byId('pool').hidden) drawTimeline();
}).observe(byId('pd-timeline'));

(async () => {
  try {
    await refreshPdRecordings();
    if (byId('recording').value) await loadBoard(byId('recording').value);
  } catch (error) { fail(error); }
})();
