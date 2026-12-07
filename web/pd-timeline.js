import {pdColors, pdWord} from './pd-words.js';

const svgNode = (tag, attrs = {}) => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
};

// 委派状态随刻度堆叠图：首选 + 已弃用仍有效（两者都占住前缀）。
export function drawPdTimeline(target, legend, timeline, horizon, position) {
  const width = Math.max(270, target.clientWidth - 28);
  const left = 32, right = width - 13, top = 8, base = 120;
  const x = tick => left + (right - left) * tick / horizon;
  const peak = Math.max(1, ...timeline.map(row => row.preferred + row.deprecated));
  const y = count => base - (base - top) * count / peak;
  const svg = svgNode('svg', {viewBox: `0 0 ${width} 150`, role: 'img',
    'aria-label': '前缀委派状态堆叠图'});
  const keys = Object.keys(pdColors);
  timeline.forEach((row, index) => {
    let lower = 0;
    const end = timeline[index + 1]?.tick ?? horizon;
    for (const key of keys) {
      const upper = lower + row[key];
      if (upper > lower) {
        svg.append(svgNode('rect', {x: x(row.tick), y: y(upper),
          width: Math.max(1, x(end) - x(row.tick)), height: y(lower) - y(upper),
          fill: pdColors[key]}));
      }
      lower = upper;
    }
  });
  const text = (label, at, fromTop) => {
    const node = svgNode('text', {x: at, y: fromTop});
    node.textContent = label;
    svg.append(node);
  };
  text(String(peak), 2, top + 8);
  text('0', 2, base + 4);
  const step = Math.max(1, Math.ceil(horizon / 10));
  for (let tick = 0; tick < horizon; tick += step) {
    svg.append(svgNode('line', {x1: x(tick), x2: x(tick), y1: base, y2: base + 5,
      stroke: '#698377'}));
    text(tick, x(tick) - 3, base + 20);
  }
  svg.append(svgNode('line', {x1: x(position), x2: x(position), y1: top, y2: base,
    stroke: '#192822', 'stroke-dasharray': '3 3', 'stroke-width': 2}));
  target.replaceChildren(svg);
  legend.replaceChildren(...keys.map(key => {
    const label = document.createElement('span');
    const swatch = document.createElement('i');
    swatch.className = 'swatch';
    swatch.style.background = pdColors[key];
    label.append(swatch, pdWord(key));
    return label;
  }));
}
