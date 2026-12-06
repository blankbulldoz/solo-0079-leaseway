import {colors, word} from './words.js';

const svgNode = (tag, attrs = {}) => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
};

export function drawCapacity(target, legend, timeline, horizon, position) {
  const width = Math.max(270, target.clientWidth - 28);
  const left = 32, right = width - 13, top = 8, base = 120;
  const x = tick => left + (right - left) * tick / horizon;
  const size = timeline[0].size;
  const y = count => base - (base - top) * count / Math.max(1, size);
  const svg = svgNode('svg', {viewBox: `0 0 ${width} 150`, role: 'img', 'aria-label': '地址池构成堆叠图'});
  const keys = Object.keys(colors);
  timeline.forEach((row, index) => {
    let lower = 0;
    const end = timeline[index + 1]?.tick ?? horizon;
    for (const key of keys) {
      const upper = lower + row[key];
      if (upper > lower) svg.append(svgNode('rect', {x: x(row.tick), y: y(upper),
        width: x(end) - x(row.tick), height: y(lower) - y(upper), fill: colors[key]}));
      lower = upper;
    }
  });
  const text = (label, at, fromTop) => {
    const node = svgNode('text', {x: at, y: fromTop});
    node.textContent = label;
    svg.append(node);
  };
  text(String(size), 2, top + 8);
  text('0', 2, base + 4);
  const step = Math.max(1, Math.ceil(horizon / 10));
  for (let tick = 0; tick < horizon; tick += step) {
    svg.append(svgNode('line', {x1: x(tick), x2: x(tick), y1: base, y2: base + 5, stroke: '#698377'}));
    text(tick, x(tick) - 3, base + 20);
  }
  svg.append(svgNode('line', {x1: x(position), x2: x(position), y1: top, y2: base,
    stroke: '#192822', 'stroke-dasharray': '3 3', 'stroke-width': 2}));
  target.replaceChildren(svg);
  legend.replaceChildren(...keys.map(key => {
    const label = document.createElement('span');
    const swatch = document.createElement('i');
    swatch.className = 'swatch';
    swatch.style.background = colors[key];
    label.append(swatch, word(key));
    return label;
  }));
}
