import {table, byId} from './views.js';
import {drawPdTimeline} from './pd-timeline.js';
import {pdWord, supplyStateClass, describePdReply} from './pd-words.js';

export function renderPdTimeline(board, pool, tick) {
  drawPdTimeline(byId('pd-timeline'), byId('pd-legend'), board.timeline[pool],
                 board.horizon, tick);
}

function supplyBar(row) {
  const wrap = document.createElement('div');
  wrap.className = 'supply-bar';
  const fill = document.createElement('i');
  const ratio = row.total_blocks ? row.available_blocks / row.total_blocks : 0;
  fill.style.width = `${Math.max(ratio > 0 ? 1.5 : 0, ratio * 100)}%`;
  fill.className = supplyStateClass[row.state] ?? '';
  wrap.append(fill);
  return wrap;
}

function stateBadge(text, className) {
  const badge = document.createElement('span');
  badge.className = `badge ${className}`;
  badge.textContent = text;
  return badge;
}

export function renderSupply(rows) {
  const target = byId('supply');
  if (!rows.length) {
    table(target, ['请求长度', '可委派 / 总数', '受占用网格块', '供给状态'], [],
          '该聚合没有可核算的委派长度。');
    return;
  }
  const grid = document.createElement('table');
  const head = grid.createTHead().insertRow();
  for (const title of ['请求长度', '可委派 / 总数', '受占用网格块', '剩余比例', '供给状态']) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = title;
    head.append(cell);
  }
  const body = grid.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    line.insertCell().textContent = `/${row.length}`;
    const counts = line.insertCell();
    counts.className = 'num';
    counts.textContent = `${row.available_blocks.toLocaleString('zh-CN')} / ${row.total_blocks.toLocaleString('zh-CN')}`;
    line.insertCell().className = 'num';
    line.lastChild.textContent = row.blocked_blocks.toLocaleString('zh-CN');
    line.insertCell().append(supplyBar(row));
    const stateCell = line.insertCell();
    stateCell.append(stateBadge(pdWord(row.state), supplyStateClass[row.state]));
    stateCell.title = row.state === 'fragmented'
      ? `空闲地址 ${row.free_addresses} 个，但找不到对齐的 /${row.length} 整块`
      : row.state === 'exhausted'
        ? '聚合内已没有足够的空闲地址容纳该长度块'
        : `同长度已持有 ${row.held_same_length} 块`;
  }
  target.replaceChildren(grid);
}

export function renderHolders(frame, onIdentity) {
  const target = byId('holders');
  if (!frame.active.length) {
    table(target, ['DUID', 'IAID', '委派前缀', '长度', '状态', '申请刻度', '首选截止', '可复用刻度'],
          [], '此帧没有仍占住前缀的委派。');
    return;
  }
  const grid = document.createElement('table');
  const head = grid.createTHead().insertRow();
  for (const title of ['DUID', 'IAID', '委派前缀', '长度', '状态', '申请', '首选→弃用', '真正可复用']) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = title;
    head.append(cell);
  }
  const body = grid.createTBody();
  for (const row of frame.active) {
    const line = body.insertRow();
    line.className = 'holder-row';
    line.tabIndex = 0;
    line.setAttribute('role', 'button');
    line.setAttribute('aria-label', `查看 ${row.duid} IAID ${row.iaid} 的委派明细`);
    const duidCell = line.insertCell();
    duidCell.className = 'mono';
    duidCell.textContent = row.duid;
    line.insertCell().className = 'num';
    line.lastChild.textContent = row.iaid;
    const prefixCell = line.insertCell();
    prefixCell.className = 'mono strong';
    prefixCell.textContent = row.prefix;
    line.insertCell().textContent = `/${row.length}`;
    const stateCell = line.insertCell();
    stateCell.append(stateBadge(pdWord(row.state),
      row.state === 'preferred' ? 'state-ok' : 'state-fragment'));
    line.insertCell().className = 'num';
    line.lastChild.textContent = row.granted_at;
    line.insertCell().className = 'num boundary';
    line.lastChild.textContent = row.preferred_until;
    const reuseCell = line.insertCell();
    reuseCell.className = 'num boundary';
    reuseCell.textContent = row.valid_until;
    const activate = () => onIdentity?.(row.duid, row.iaid);
    line.addEventListener('click', activate);
    line.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); activate(); }
    });
  }
  target.replaceChildren(grid);
}

export function renderPdExchanges(frame) {
  table(byId('pd-exchanges'),
    ['事件', '操作', 'DUID / IAID', '块 / 请求长度', '答复', '原因', '首选截止', '可复用'],
    frame.exchanges.map(row => {
      const event = row.event;
      const target = row.prefix ?? (event.length != null ? `请求 /${event.length}` : '—');
      return [
        event.id, pdWord(`${event.kind}_event`), `${event.duid} / ${event.iaid}`,
        target, describePdReply(row.reply, row.prefix), pdWord(row.reason),
        row.preferred_until ?? '—', row.valid_until ?? '—',
      ];
    }), '此刻度没有该聚合的委派事件。');
}

export function renderPdFrame(frame, onIdentity) {
  renderSupply(frame.supply);
  renderHolders(frame, onIdentity);
  renderPdExchanges(frame);
}

export function renderIdentity(report) {
  byId('identity-summary').textContent =
    `DUID ${report.duid} · IAID ${report.iaid} · 涉及聚合：${report.pools.join('、') || '无'}`;
  table(byId('identity-current'),
    ['聚合', '委派前缀', '长度', '当前状态', '申请刻度', '续租于', '首选截止', '真正可复用'],
    report.current.map(row => [
      row.pool, row.prefix, `/${row.length}`, pdWord(row.state), row.granted_at,
      row.renewed_at ?? '—', row.preferred_until, row.valid_until,
    ]), '该 DUID+IAID 在录制结束时没有仍有效的委派。');
  table(byId('identity-transitions'),
    ['刻度', '来源事件', '语义变化', '前缀', '状态边界', '首选截止', '可复用'],
    report.transitions.map(row => {
      const beforeState = row.before ? pdWord(row.before.state) : '—';
      const afterState = row.after ? pdWord(row.after.state) : '已归还';
      const boundary = row.after ?? row.before;
      return [
        row.tick, row.event, pdWord(row.cause), row.block,
        `${beforeState} → ${afterState}`,
        boundary?.preferred_until ?? '—', boundary?.valid_until ?? '—',
      ];
    }), '录制中没有该 DUID+IAID 的委派记录。');
}
