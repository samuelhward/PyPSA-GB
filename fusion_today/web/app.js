// Reads data/index.json, data/day-<date>.json and data/weeks.json, all written by fusion_today/webpage.py.
{
const $ = id => document.getElementById(id);
const el = (tag, text = '', cls = '') => {
  const e = document.createElement(tag);
  e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const svgEl = (tag, attrs, text) => {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text) e.textContent = text;
  return e;
};
const getJson = async name => {
  const reply = await fetch(`data/${name}.json`);
  if (!reply.ok) throw new Error(`${name}: ${reply.status}`);
  return reply.json();
};

const london = options => new Intl.DateTimeFormat('en-GB', { timeZone: 'Europe/London', ...options });
const clock = london({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const weekday = london({ weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const noon = day => new Date(`${day}T12:00:00Z`);  // a safe instant inside a date-only string
const longDate = day => london({ weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(noon(day)).replace(',', '');
const shortDate = day => london({ day: 'numeric', month: 'short', year: 'numeric' }).format(noon(day));
const isoToday = () => london({ year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
  .split('/').reverse().join('-');
const isYesterday = day => (noon(isoToday()) - noon(day)) === 864e5;

const money = gbp => {
  const size = Math.abs(gbp), sign = gbp < 0 ? '−' : '';
  if (size >= 995000) return `${sign}£${(size / 1e6).toFixed(size < 1e7 ? 2 : 1)}m`;
  if (size >= 1000) return `${sign}£${Math.round(size / 1000)}k`;
  return `${sign}£${Math.round(size)}`;
};
const price = p => `${p < 0 ? '−' : ''}£${Math.abs(p).toFixed(2)}`;
const hoursText = h => `${h % 1 ? h.toFixed(1) : h} hour${h === 1 ? '' : 's'}`;

const state = s => s.down > 0 ? 'down' : s.up > 0 ? 'up' : s.sold > 0 ? 'sold' : 'off';
const STATE_TEXT = { sold: 'Sold and ran', down: 'Sold, then turned down', up: 'Switched on by the grid operator', off: 'Off: price below its running cost' };

function figures(list, items) {
  list.replaceChildren(...items.map(([label, value]) => {
    const box = el('div');
    box.append(el('dt', label), el('dd', value));
    return box;
  }));
}

// Columns show what the plant was paid per MWh of its capacity, so their area is its revenue. The line is the price.
// With `compare`, there are no columns: a second line shows the real price instead.
function drawChart(svg, slots, { full, low, high, cost, ticks, name, label, compare = false }) {
  const width = svg.clientWidth, height = svg.clientHeight, left = 42, top = 14, bottom = 26;
  if (!width) return;
  const step = (width - left) / slots.length;
  const x = i => left + i * step;
  const y = v => top + (high - v) / (high - low) * (height - top - bottom);
  const id = `${svg.id}-hatch`;
  const hatch = svgEl('pattern', { id, width: 6, height: 6, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' });
  hatch.append(svgEl('line', { x1: 0, y1: 0, x2: 0, y2: 6, class: 'hatch' }));
  svg.replaceChildren(hatch);

  const gap = high - low > 120 ? 50 : 25;
  for (let v = Math.ceil(low / gap) * gap; v <= high; v += gap) {
    svg.append(svgEl('line', { x1: left, x2: width, y1: y(v), y2: y(v), class: v === 0 ? 'zero' : 'grid' }),
      svgEl('text', { x: left - 8, y: y(v) + 4, 'text-anchor': 'end' }, `${v < 0 ? '−' : ''}£${Math.abs(v)}`));
  }
  // Neighbouring half-hours in the same state are joined into one shape.
  for (let i = 0; !compare && i < slots.length;) {
    const kind = state(slots[i]);
    let j = i, path = `M${x(i)} ${y(0)}`;
    for (; j < slots.length && state(slots[j]) === kind; j++) {
      const paid = y(slots[j].revenue / full);
      path += `L${x(j)} ${paid}L${x(j + 1)} ${paid}`;
    }
    if (kind !== 'off') {
      const shape = svgEl('path', { d: `${path}L${x(j)} ${y(0)}Z`, class: kind });
      if (kind === 'down') shape.setAttribute('fill', `url(#${id})`);
      svg.append(shape);
    }
    i = j;
  }
  const line = key => slots.map((s, i) => `${i ? 'L' : 'M'}${x(i)} ${y(s[key])}L${x(i + 1)} ${y(s[key])}`).join('');
  if (compare) svg.append(svgEl('path', { class: 'price real', d: line('real') }));
  svg.append(svgEl('path', { class: 'price', d: line('price') }),
    svgEl('line', { x1: left, x2: width, y1: y(cost), y2: y(cost), class: compare ? 'cost' : 'halo' }),
    svgEl('line', { x1: left, x2: width, y1: y(cost), y2: y(cost), class: 'cost' }));
  ticks(slots).forEach(([i, text]) => {
    if (x(i) < width - 34) svg.append(svgEl('text', { x: x(i), y: height - 7 }, text));
  });

  svg.setAttribute('aria-label', name);
  const cross = svgEl('line', { y1: top, y2: height - bottom, class: 'cross', visibility: 'hidden' });
  svg.append(cross);
  const tip = $('tip');
  let at = -1;
  const show = i => {
    at = Math.max(0, Math.min(slots.length - 1, i));
    const s = slots[at], middle = x(at) + step / 2, box = svg.getBoundingClientRect();
    cross.setAttribute('x1', middle);
    cross.setAttribute('x2', middle);
    cross.setAttribute('visibility', 'visible');
    const [first, ...rest] = compare
      ? [`${price(s.real)}/MWh real`, `${price(s.price)}/MWh in the model`, label(s)]
      : [`${price(s.price)}/MWh`, label(s), STATE_TEXT[state(s)], `Earned ${money(s.revenue)}`];
    tip.replaceChildren(el('b', first), ...rest.map(text => el('div', text)));
    tip.hidden = false;
    svg.setAttribute('aria-label', [first, ...rest].join('. '));
    const place = box.left + middle + 14;
    tip.style.left = `${place + tip.offsetWidth > innerWidth - 8 ? Math.max(8, place - tip.offsetWidth - 28) : place}px`;
    tip.style.top = `${Math.max(8, box.top + top)}px`;
  };
  const hide = () => { at = -1; tip.hidden = true; cross.setAttribute('visibility', 'hidden'); svg.setAttribute('aria-label', name); };
  svg.onpointermove = svg.onpointerdown = e => show(Math.floor((e.clientX - svg.getBoundingClientRect().left - left) / step));
  svg.onpointerleave = svg.onblur = hide;
  svg.onkeydown = e => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (e.key === 'Escape') hide();
    if (move) { e.preventDefault(); show(at < 0 ? 0 : at + move); }
  };
}

const dayTicks = slots => slots.map((s, i) => [i, clock.format(new Date(s.start))])
  .filter(([, t]) => ['00:00', '06:00', '12:00', '18:00'].includes(t));
const weekTicks = slots => slots.map((s, i) => [i, new Date(s.start)])
  .filter(([, t]) => clock.format(t) === '00:00').map(([i, t]) => [i, london({ weekday: 'short' }).format(t)]);

const redraws = new Map();
const watcher = new ResizeObserver(entries => entries.forEach(e => redraws.get(e.target)?.()));
function chart(svg, slots, options) {
  redraws.set(svg, () => drawChart(svg, slots, options));
  redraws.get(svg)();
  watcher.observe(svg);
}

function bar(tag, name, share, value) {
  const row = el(tag), track = el('span', '', 'track'), fill = el('i');
  fill.style.width = `${Math.max(0, share) * 100}%`;
  track.append(fill);
  row.append(el('span', name), track, el('span', value, 'value'));
  return row;
}

function showDay(day, index) {
  const s = day.summary, slots = day.half_hours, plant = day.plant;
  const latest = day.date === index.latest;
  $('when').textContent = `${!latest ? 'Comparison day' : isYesterday(day.date) ? 'Yesterday' : 'Latest day with data'}, ${longDate(day.date)}`;
  $('finding').textContent = s.generated_mwh > 0
    ? `A ${plant.capacity_mw} MW fusion plant would have made ${money(s.profit_gbp)} after running costs`
    : `A ${plant.capacity_mw} MW fusion plant would have stayed off all day`;

  const hours = kind => slots.filter(h => state(h) === kind).length / 2;
  const story = [];
  if (hours('off')) story.push(`Prices were below its £${plant.marginal_cost} running cost for ${hoursText(hours('off') + hours('up'))}.`);
  if (hours('down')) story.push(`The grid had too much power for ${hoursText(hours('down'))}, so it would have been told to turn down after selling.`);
  if (hours('up')) story.push(`The grid ran short for ${hoursText(hours('up'))} while it was off, so it would have been switched on.`);
  if (!story.length) story.push('The price stayed above its running cost all day, so it would have run flat out.');
  $('story').textContent = `${story.join(' ')} That is before the cost of building it.`;

  figures($('figures'), [
    ['of full output', `${Math.round(s.capacity_factor * 100)}%`],
    ['average sale price per MWh', s.price_captured === null ? 'None sold' : `£${Math.round(s.price_captured)}`],
    ['revenue', money(s.revenue_gbp)],
    ['running costs', money(s.running_cost_gbp)],
  ]);

  const kinds = ['sold', 'down', 'up'].filter(hours);
  $('day-legend').replaceChildren(...[...kinds.map(k => [k, STATE_TEXT[k]]), ['price', 'Wholesale price']].map(([k, text]) => {
    const item = el('li');
    item.append(el('i', '', `k-${k}`), text);
    return item;
  }), el('li', `Dashed line: £${plant.marginal_cost} running cost`));

  const prices = slots.map(h => h.price);
  const label = h => `${clock.format(new Date(h.start))} to ${clock.format(new Date(+new Date(h.start) + 18e5))}`;
  chart($('day-chart'), slots, {
    full: plant.capacity_mw / 2, low: Math.min(0, ...prices) * 1.1, high: Math.max(50, ...prices) * 1.05,
    cost: plant.marginal_cost, ticks: dayTicks, label,
    name: `Half-hourly price and what fusion earned on ${longDate(day.date)}. Use the arrow keys to read each half-hour.`,
  });

  const head = el('tr');
  head.append(...['Time', 'Fusion', 'Price £/MWh', 'Generated MWh', 'Earned £'].map(t => el('th', t)));
  $('day-table').replaceChildren(head, ...slots.map(h => {
    const row = el('tr');
    row.append(...[label(h), STATE_TEXT[state(h)], h.price.toFixed(2), Math.round(h.sold - h.down + h.up), Math.round(h.revenue).toLocaleString('en-GB')].map(t => el('td', t)));
    return row;
  }));

  const best = Math.max(...index.days.map(d => d.profit_gbp), 1);
  $('days').replaceChildren(...index.days.map(d => {
    const row = bar('button', shortDate(d.date), d.profit_gbp / best, money(d.profit_gbp));
    row.type = 'button';
    row.setAttribute('aria-pressed', d.date === day.date);
    if (d.note) row.append(el('small', d.note));
    row.onclick = () => { location.hash = d.date; $('day').scrollIntoView(); };
    return row;
  }));

  const fusionMw = s.generated_mwh / (slots.length / 2);
  const mix = Object.entries(day.mix_mw).sort((a, b) => b[1] - a[1]);
  const biggest = Math.max(...mix.map(m => m[1]));
  const gw = mw => (Math.abs(mw) < 50 ? '0.0' : `${mw < 0 ? '−' : ''}${(Math.abs(mw) / 1000).toFixed(1)}`);
  const fusion = bar('div', 'Fusion (imagined)', fusionMw / biggest, gw(fusionMw));
  fusion.className = 'fusion';
  $('mix').replaceChildren(...mix.map(([name, mw]) => bar('div', name, mw / biggest, gw(mw))), fusion);
  $('mix-note').textContent = `Average output in GW.${day.small_scale_included ? '' : ' Solar and small wind farms are missing for this day.'}`;
  $('attribution').textContent = `${day.attribution.join('. ')}.`;
}

function legend(items) {
  const list = el('ul', '', 'legend');
  list.append(...items.map(([key, text]) => {
    const item = el('li');
    item.append(el('i', '', `k-${key}`), text);
    return item;
  }), el('li', 'Dashed line: £12 running cost'));
  return list;
}

function showWeeks(weeks) {
  const high = Math.max(...weeks.flatMap(w => w.hours.map(h => Math.max(h.price, h.real ?? 0)))) * 1.05;
  const signed = (value, text) => `${value > 0 ? '+' : ''}${text}`;
  $('weeks').replaceChildren(...weeks.map(w => {
    const box = el('div', '', 'week'), bleed = el('div', '', 'bleed'), list = el('dl', '', 'figures');
    const all = w.hours.length;
    bleed.append(svgEl('svg', { id: `week-${w.id}`, class: 'chart', tabindex: 0, role: 'img' }));
    if (w.provisional) {
      const [low, highEnd] = w.cases;
      box.append(el('h3', `${w.title}, ${w.dates}: provisional`),
        el('p', `Fusion keeps somewhere between ${money(low.profit_gbp)} and ${money(highEnd.profit_gbp)} after running and start-up costs. It depends on what it asks when the grid operator needs it switched on. Gas plants nearby asked about £${highEnd.offer}/MWh.`));
      const range = el('div', '', 'bars range');
      range.append(...w.cases.map(c => {
        const row = bar('div', `Asks ${price(c.offer)}`, c.profit_gbp / highEnd.profit_gbp, money(c.profit_gbp));
        row.className = 'fusion';
        row.append(el('small', `Runs in ${c.hours_running} of ${all} hours, ${c.starts} start${c.starts === 1 ? '' : 's'}`));
        return row;
      }));
      figures(list, [
        [`of ${all} hours sold in the model`, String(w.hours_sold)],
        [`of ${all} hours when the real price covered its cost`, String(w.real_hours_above_cost)],
        ['average price in the model, per MWh', `£${Math.round(w.model_price_average)}`],
        ['average real price, per MWh', `£${Math.round(w.real_price_average)}`],
      ]);
      const gw = mw => (mw / 1000).toFixed(1);
      box.append(range, el('h4', 'Why provisional'),
        el('p', `The model's average price is close, but it misses the real peaks and dips. It also turned gas plants up by ${gw(w.gas_turned_up_mw)} GW on average to balance the grid, against ${gw(w.real_gas_turned_up_mw)} GW in reality, so it probably switches fusion on too often.`),
        list, legend([['real', 'Real wholesale price'], ['price', "Model's price without fusion"]]), bleed);
    } else {
      figures(list, [
        [`of ${all} hours sold in the market`, String(w.hours_sold)],
        ['left after running costs, at model prices', money(w.profit_gbp)],
        ['the same at real prices', money(w.profit_at_real_prices_gbp)],
        ['change in gas output', `${w.gas_change_mwh < 0 ? '−' : '+'}${Math.abs(w.gas_change_mwh / 1000).toFixed(0)} GWh`],
        ['change in cost of balancing the grid', signed(w.balancing_cost_change_gbp, money(w.balancing_cost_change_gbp))],
      ]);
      box.append(el('h3', `${w.title}, ${w.dates}: the result holds`),
        el('p', 'Fusion ran flat out, and would have at real prices too. It mostly replaced gas.'),
        list, legend([['sold', 'Sold in the wholesale market'], ['price', "Model's wholesale price"]]), bleed);
    }
    return box;
  }));
  weeks.forEach(w => chart($(`week-${w.id}`), w.hours, {
    full: 400, low: Math.min(0, ...w.hours.map(h => h.real ?? 0)) * 1.05, high, cost: 12, ticks: weekTicks,
    compare: w.provisional, label: h => weekday.format(new Date(h.start)),
    name: `${w.provisional ? 'Hourly price in the model and in reality' : 'Hourly model price and what fusion earned'}, ${w.dates}. Use the arrow keys to read each hour.`,
  }));
}

async function start() {
  const index = await getJson('index');
  let wanted;
  const route = async () => {
    const hash = location.hash.slice(1);
    const date = index.days.some(d => d.date === hash) ? hash : index.latest;
    wanted = date;
    const day = await getJson(`day-${date}`);
    if (wanted === date) showDay(day, index);
  };
  const failed = error => { console.error(error); $('when').textContent = "This day's results couldn't be loaded. Reload the page to try again."; };
  addEventListener('hashchange', () => route().catch(failed));
  await route();
}
start().catch(error => { console.error(error); $('when').textContent = "The daily results couldn't be loaded. Reload the page to try again."; });
getJson('weeks').then(showWeeks).catch(error => { console.error(error); $('weeks').textContent = "The model weeks couldn't be loaded."; });
}
