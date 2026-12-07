import { byId } from './views.js';
import { word } from './words.js';

const TIER_META = {
  confirmed: ['已证实绑定', 'badge-ok'],
  uncertain: ['存疑占用', 'badge-warn'],
  conflicted: ['证据冲突', 'badge-conflict'],
  free: ['空闲 / 独占可分配', 'badge-free'],
  quarantined: ['隔离中', 'badge-held'],
};

const CAUSE_META = {
  watermark_expanded: ['完整水位扩大', 'cause-water'],
  binding_confirmed: ['绑定被证实', 'cause-proof'],
  evidence_conflict: ['冲突证据仲裁', 'cause-conflict'],
  record_update: ['记录更新', 'cause-update'],
};

const node = (tag, className, text) => {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined && text !== null) element.textContent = text;
  return element;
};

const mono = text => node('span', 'mono', text ?? '—');

function anchorButton(anchor, onAnchor, label) {
  const button = node('button', 'anchor-chip');
  button.type = 'button';
  const text = label
    ?? (anchor.kind === 'address'
      ? `⌖ ${anchor.ip}`
      : anchor.kind === 'tick'
        ? `刻度 ${anchor.tick}${anchor.event ? ` · ${anchor.event}` : ''}`
        : (anchor.event || '锚点'));
  button.textContent = text;
  button.title = `${anchor.scope ? anchor.scope + ' / ' : ''}${anchor.ip ?? ''}${anchor.tick != null ? ' @tick ' + anchor.tick : ''}`;
  button.addEventListener('click', () => onAnchor(anchor));
  return button;
}

function anchorChips(anchors, onAnchor, limit = 4) {
  const wrap = node('span', 'anchor-chips');
  for (const anchor of (anchors ?? []).slice(0, limit)) {
    if (!anchor || (!anchor.ip && anchor.tick == null && !anchor.event)) continue;
    wrap.append(anchorButton(anchor, onAnchor));
  }
  return wrap;
}

function badge(text, className) {
  return node('span', `badge ${className}`, text);
}

function tierBadge(tier, exclusive) {
  const [label, className] = TIER_META[tier] ?? [tier, 'badge-free'];
  const badgeNode = badge(exclusive && tier === 'free' ? '独占段可分配' : label, className);
  if (exclusive) badgeNode.title = '该地址位于备节点独占且主节点已退池的范围';
  return badgeNode;
}

function tableWrap(headings) {
  const table = node('table');
  const head = table.createTHead().insertRow();
  for (const title of headings) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = title;
    head.append(cell);
  }
  const body = table.createTBody();
  return {
    table, body,
    addRow: buildRow => {
      const row = body.insertRow();
      buildRow(row);
      return row;
    },
  };
}

function renderMeta(sequence, stage) {
  const drill = sequence.drill;
  const report = stage.report;
  const meta = byId('drill-meta');
  meta.replaceChildren();
  const grid = node('dl', 'drill-meta-grid');
  const items = [
    ['工况', `${drill.caption}（${drill.id}）`],
    ['快照刻度', `tick ${drill.snapshot_tick} · 主节点给出当时状态`],
    ['交割刻度', `tick ${drill.cutover_tick} · 此后请求到达备节点`],
    ['有效完整水位', Object.entries(report.effective_watermarks)
      .map(([scope, tick]) => `${scope}=tick ${tick}`).join('　')],
    ['已应用批次', stage.applied_batches.length ? stage.applied_batches.join(' → ') : '无（初始视图）'],
    ['跑批规模', `${report.exchanges.length} 个交割后交换 · ${report.scope_reports.reduce((n, s) => n + s.dispositions.length, 0)} 个地址处置`],
  ];
  for (const [key, value] of items) {
    grid.append(node('dt', null, key), node('dd', null, value));
  }
  meta.append(grid);
  const rules = node('div', 'policy-list');
  for (const rule of sequence.policy) rules.append(node('p', null, rule));
  meta.append(rules);
}

function renderStageBar(sequence, stageIndex, onStage) {
  const bar = byId('drill-stagebar');
  bar.replaceChildren();
  sequence.stages.forEach((stage, index) => {
    const button = node('button', `stage-chip${index === stageIndex ? ' active' : ''}`,
      index === 0 ? '① 初始交接视图' : `补入 ${stage.batch_id} · ${stage.title.replace(/^补采[^，]*，?/, '').slice(0, 22)}`);
    button.type = 'button';
    button.setAttribute('aria-current', index === stageIndex ? 'step' : 'false');
    button.title = stage.title;
    button.addEventListener('click', () => onStage(index));
    bar.append(button);
  });
}

function renderTimeline(sequence, stage, onAnchor) {
  const card = byId('drill-timeline');
  card.replaceChildren();
  const top = node('div', 'card-top');
  top.append(node('h2', null, '交接时间轴（点击刻度回查帧）'));
  card.append(top);
  const body = node('div', 'timeline-body');
  const horizon = sequence.drill.horizon;
  const firstScope = stage.report.scope_reports[0]?.scope;
  const track = node('div', 'drill-track');
  const pct = tick => `${(tick / horizon) * 100}%`;
  const baseline = node('div', 'track-baseline');
  track.append(baseline);

  const addMarker = (tick, className, label, anchor, size = '') => {
    const marker = node('button', `track-marker ${className} ${size}`);
    marker.type = 'button';
    marker.style.left = pct(tick);
    marker.title = label;
    marker.append(node('i'));
    marker.append(node('span', 'track-label', label));
    if (anchor) marker.addEventListener('click', () => onAnchor(anchor));
    track.append(marker);
  };

  addMarker(sequence.drill.snapshot_tick, 'mark-snapshot', `快照 ${sequence.drill.snapshot_tick}`,
    { kind: 'tick', scope: firstScope, tick: sequence.drill.snapshot_tick });
  for (const scopeReport of stage.report.scope_reports) {
    if (scopeReport.watermark == null) continue;
    addMarker(scopeReport.watermark, 'mark-water', `${scopeReport.scope} 水位 ${scopeReport.watermark}`,
      { kind: 'tick', scope: scopeReport.scope, tick: scopeReport.watermark }, 'small');
  }
  const workloadTicks = [...new Set(stage.report.exchanges.map(row => row.event.tick))].sort((a, b) => a - b);
  for (const tick of workloadTicks) {
    const row = stage.report.exchanges.find(item => item.event.tick === tick);
    addMarker(tick, 'mark-work', `交割后跑批 @${tick}`,
      { kind: 'tick', scope: row?.scope || firstScope, tick }, 'dot');
  }
  addMarker(sequence.drill.cutover_tick, 'mark-cut', `交割 ${sequence.drill.cutover_tick}`,
    { kind: 'tick', scope: firstScope, tick: sequence.drill.cutover_tick }, 'cut');

  for (const tick of [0, horizon]) {
    const axis = node('span', 'track-axis', String(tick));
    axis.style.left = pct(tick);
    track.append(axis);
  }
  body.append(track);
  const legend = node('div', 'track-legend');
  for (const [className, text] of [
    ['mark-snapshot', '主节点快照'], ['mark-water', '作用域完整水位'],
    ['mark-cut', '交割刻度'], ['mark-work', '交割后工况'],
  ]) {
    const item = node('span', null, '');
    item.append(node('i', `legend-dot ${className}`), document.createTextNode(text));
    legend.append(item);
  }
  body.append(legend);
  card.append(body);
}

function renderHighlights(stage, onAnchor) {
  const wrap = byId('drill-highlights');
  wrap.replaceChildren();
  const h = stage.report.highlights;
  const cards = [
    { key: 'safe', title: '✅ 安全续租 · 已证实绑定续用原地址', items: h.safe_renewals, tone: 'hl-safe',
      render: item => [mono(item.ip), node('span', null, `${item.scope} · ${item.client}`),
        anchorChips(item.anchors, onAnchor, 2), node('span', 'hl-meta', `ACK 至 tick ${item.until}`)] },
    { key: 'uncertain', title: '⚠️ 暂不能确认的占用 · 不得给其他终端', items: h.uncertain, tone: 'hl-warn',
      render: item => [mono(item.ip), node('span', null, `${item.scope} · 线索 ${item.client ?? '未知'}`),
        anchorChips(item.anchors, onAnchor, 3)] },
    { key: 'conflict', title: '⛔ 证据互相冲突 · 地址冻结待仲裁', items: h.conflicts, tone: 'hl-conflict',
      render: item => [mono(item.ip), node('span', null, `${item.scope} · ${item.conflicts.length} 组冲突意见`),
        anchorChips(item.anchors, onAnchor, 3)] },
    { key: 'exclusive', title: '🟢 独占段 · 主节点退池后仍可新分配', items: h.exclusive_allocations, tone: 'hl-exclusive',
      render: item => [mono(item.ip), node('span', null, `${item.scope} · ${item.client} · ${word(item.reply)}`),
        anchorChips(item.anchors, onAnchor, 2), node('span', 'hl-meta', word(item.reason))] },
  ];
  for (const card of cards) {
    const section = node('div', `highlight-card ${card.tone}`);
    section.append(node('h3', null, `${card.title}（${card.items.length}）`));
    if (!card.items.length) {
      section.append(node('p', 'empty-row', '当前阶段没有该类结果（补入记录后可能被证实或仲裁）。'));
    } else {
      const list = node('div', 'hl-list');
      for (const item of card.items) {
        const row = node('div', 'hl-row');
        for (const content of card.render(item)) row.append(content);
        list.append(row);
      }
      section.append(list);
    }
    wrap.append(section);
  }
}

function renderDispositions(stage, onAnchor) {
  const target = byId('drill-dispositions');
  const summary = byId('drill-dispo-summary');
  target.replaceChildren();
  let total = 0;
  const tierCounts = {};
  for (const scopeReport of stage.report.scope_reports) {
    total += scopeReport.dispositions.length;
    for (const [tier, count] of Object.entries(scopeReport.counts)) {
      tierCounts[tier] = (tierCounts[tier] ?? 0) + count;
    }
    const block = node('div', 'scope-block');
    const head = node('div', 'scope-block-head');
    head.append(node('h3', null, `作用域 ${scopeReport.scope} · ${scopeReport.cidr}`));
    head.append(node('span', 'caption', `完整水位 tick ${scopeReport.watermark ?? '—'} · 池 ${scopeReport.address_size} 地址`));
    block.append(head);
    for (const range of scopeReport.exclusive_ranges) {
      block.append(node('p', 'exclusive-note',
        `独占段 ${range.start}–${range.end}：tick ${range.exclusive_from} 起备节点独占；主节点 tick ${range.primary_withdraw_tick} 通告退池（${range.notice}）。`));
    }
    const { table, body, addRow } = tableWrap(
      ['地址（点击回查）', '处置', '终端', '已知租期至', '主张租期', '依据链 / 冲突', '锚点']);
    for (const disp of scopeReport.dispositions) {
      addRow(row => {
        const ipCell = node('td');
        ipCell.append(anchorButton({ kind: 'address', scope: disp.scope, ip: disp.ip }, onAnchor, disp.ip));
        row.append(ipCell);
        const tierCell = node('td');
        tierCell.append(tierBadge(disp.tier, disp.exclusive));
        row.append(tierCell);
        row.append(node('td', null, disp.client ?? '—'));
        row.append(node('td', 'mono', disp.until ?? '—'));
        row.append(node('td', 'mono', disp.claimed_until ? `至 ${disp.claimed_until}（未证实）` : '—'));
        const basisCell = node('td', 'basis-cell');
        for (const basis of disp.basis) {
          const label = basis.origin === 'snapshot' ? `快照@${basis.tick}`
            : basis.origin === 'complete_event' ? `完整事件@${basis.tick} ${basis.ref ?? ''}`
              : basis.origin === 'evidence' ? `证据 ${basis.ref ?? ''}@${basis.tick}`
                : `独占声明@${basis.tick}`;
          const chip = anchorButton(
            { kind: 'tick', scope: disp.scope, tick: basis.tick, event: basis.ref && basis.origin !== 'exclusive_decl' ? basis.ref : undefined },
            onAnchor, label);
          chip.classList.add('basis-chip');
          basisCell.append(chip);
        }
        for (const pair of disp.conflicts) {
          const conflict = node('div', 'conflict-line');
          conflict.append(badge('冲突', 'badge-conflict'));
          conflict.append(document.createTextNode(
            ` ${pair.a.ref ?? pair.a.source}@${pair.a.tick}(${pair.a.state}${pair.a.client ? '→' + pair.a.client : ''}) ⚔ ${pair.b.ref ?? pair.b.source}@${pair.b.tick}(${pair.b.state}${pair.b.client ? '→' + pair.b.client : ''})`));
          basisCell.append(conflict);
        }
        row.append(basisCell);
        const anchorCell = node('td');
        anchorCell.append(anchorChips([
          { kind: 'tick', scope: disp.scope, tick: disp.basis[0]?.tick },
          { kind: 'address', scope: disp.scope, ip: disp.ip },
        ], onAnchor, 2));
        row.append(anchorCell);
      });
    }
    block.append(table);
    target.append(block);
  }
  summary.textContent = `共 ${total} 个地址：` + Object.entries(tierCounts)
    .map(([tier, count]) => `${TIER_META[tier]?.[0] ?? tier} ${count}`).join(' · ');
}

function renderExchanges(stage, onAnchor) {
  const target = byId('drill-exchanges');
  const summary = byId('drill-exchange-summary');
  target.replaceChildren();
  const { table, addRow } = tableWrap(
    ['刻度/seq', '工况事件', '作用域', '操作', '终端', '地址', '答复', '原因', '租期至', '知识层', '锚点']);
  for (const row of stage.report.exchanges) {
    const event = row.event;
    addRow(line => {
      line.append(node('td', 'mono', `${event.tick}/${event.seq}`));
      line.append(node('td', 'mono', event.id));
      line.append(node('td', null, row.scope ?? '—'));
      line.append(node('td', null, word(event.kind)));
      line.append(node('td', null, event.client));
      const ipCell = node('td');
      const ip = row.ip ?? event.ip;
      if (ip) ipCell.append(anchorButton({ kind: 'address', scope: row.scope, ip }, onAnchor, ip));
      else ipCell.textContent = '—';
      line.append(ipCell);
      const replyCell = node('td');
      replyCell.append(badge(row.reply ? word(row.reply) : '无答复',
        row.reply === 'ack' ? 'badge-ok' : row.reply === 'nak' ? 'badge-conflict' : row.reply === 'offer' ? 'badge-water' : 'badge-free'));
      line.append(replyCell);
      line.append(node('td', null, word(row.reason)));
      line.append(node('td', 'mono', row.until ?? '—'));
      const tierCell = node('td');
      tierCell.append(tierBadge(row.knowledge_tier ?? row.tier, row.pool === 'exclusive'));
      line.append(tierCell);
      const anchorCell = node('td');
      anchorCell.append(anchorChips(row.anchors, onAnchor, 3));
      line.append(anchorCell);
    });
  }
  target.append(table);
  summary.textContent = `${stage.report.exchanges.length} 个事件 · 按 (tick, seq) 全序，到期优先`;
}

function renderChanges(sequence, stageIndex, onStage, onAnchor) {
  const batchWrap = byId('drill-batches');
  batchWrap.replaceChildren();
  sequence.drill.late_batches.forEach((batch, index) => {
    const stage = sequence.stages[index + 1];
    const applied = stageIndex >= index + 1;
    const card = node('div', `batch-card${applied ? ' applied' : ''}`);
    const head = node('div', 'batch-head');
    head.append(badge(batch.id, applied ? 'badge-ok' : 'badge-water'));
    head.append(node('strong', null, batch.title));
    const button = node('button', applied ? 'secondary' : 'primary', applied ? '查看该阶段' : '补入并重跑');
    button.type = 'button';
    button.addEventListener('click', () => onStage(index + 1));
    head.append(button);
    card.append(head);
    if (batch.note) card.append(node('p', 'batch-note', batch.note));
    const meta = [];
    if (Object.keys(batch.watermarks).length) {
      meta.push('水位调整：' + Object.entries(batch.watermarks).map(([s, t]) => `${s}→${t}`).join('，'));
    }
    if (batch.evidence.length) meta.push(`新增证据 ${batch.evidence.length} 条：` + batch.evidence.map(e => e.id).join('、'));
    if (meta.length) card.append(node('p', 'batch-meta', meta.join('　')));
    batchWrap.append(card);
  });

  const target = byId('drill-changes');
  target.replaceChildren();
  if (!sequence.evolution.length) {
    target.append(node('p', 'empty-row', '工况没有配置迟到批次。'));
    return;
  }
  for (const step of sequence.evolution) {
    const group = node('div', 'change-group');
    group.append(node('h3', null, `${step.batch_id} · ${step.title}`));
    if (!step.changes.length) {
      group.append(node('p', 'empty-row', '本次补入没有改变处置或答复。'));
      target.append(group);
      continue;
    }
    const { table, addRow } = tableWrap(['归因', '对象', '地址', '变化说明', '前后对比', '锚点']);
    for (const change of step.changes) {
      addRow(row => {
        const causeCell = node('td');
        const [label, className] = CAUSE_META[change.cause] ?? [change.cause, 'cause-update'];
        causeCell.append(badge(label, className));
        row.append(causeCell);
        row.append(node('td', null, change.subject === 'disposition' ? '地址处置' : '交换答复'));
        const ipCell = node('td');
        if (change.ip) ipCell.append(anchorButton({ kind: 'address', scope: change.scope, ip: change.ip }, onAnchor, change.ip));
        else ipCell.textContent = '—';
        row.append(ipCell);
        row.append(node('td', 'change-detail', change.detail));
        const diff = node('td', 'change-diff');
        diff.append(node('div', 'diff-before', `前：${JSON.stringify(change.before)}`));
        diff.append(node('div', 'diff-after', `后：${JSON.stringify(change.after)}`));
        row.append(diff);
        const anchorCell = node('td');
        anchorCell.append(anchorChips(change.anchors, onAnchor, 4));
        row.append(anchorCell);
      });
    }
    group.append(table);
    target.append(group);
  }
}

export function renderDrill(sequence, hooks) {
  const stage = sequence.stages[hooks.stageIndex] ?? sequence.stages[0];
  renderMeta(sequence, stage);
  renderStageBar(sequence, hooks.stageIndex, hooks.onStage);
  renderTimeline(sequence, stage, hooks.onAnchor);
  renderHighlights(stage, hooks.onAnchor);
  renderDispositions(stage, hooks.onAnchor);
  renderExchanges(stage, hooks.onAnchor);
  renderChanges(sequence, hooks.stageIndex, hooks.onStage, hooks.onAnchor);
  byId('drill-reset').hidden = hooks.stageIndex === 0;
}
