const el = (id) => document.getElementById(id);
const year = el('year');
const round = el('round');
const group = el('group');
const first = el('driver-one');
const second = el('driver-two');
const views = [...document.querySelectorAll('[data-view]')];
const params = new URLSearchParams(location.search);
const number = new Intl.NumberFormat('en', { maximumFractionDigits: 2 });
const date = new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeZone: 'UTC' });
let results;
let currentView = 'race';

function setOptions(select, options, selected) {
  select.replaceChildren(...options.map(([key, label]) => new Option(label, key)));
  if (options.some(([key]) => key === selected)) select.value = selected;
}

function cell(tag, value, scope) {
  const node = document.createElement(tag);
  node.textContent = value ?? '—';
  if (scope) node.scope = scope;
  return node;
}

function table(id, headers, rows) {
  const target = el(id);
  const head = target.tHead || target.createTHead();
  head.replaceChildren();
  head.insertRow().append(...headers.map((label) => cell('th', label, 'col')));
  const body = target.tBodies[0] || target.createTBody();
  body.replaceChildren(...rows.map(([name, ...rest]) => {
    const row = document.createElement('tr');
    row.append(cell('th', name, 'row'), ...rest.map((value) => cell('td', value)));
    return row;
  }));
}

function loadSeason(roundPreference, driverOne, driverTwo) {
  const season = results[year.value];
  const rounds = Object.entries(season);
  const defaultRound = rounds.at(-1)[0];
  setOptions(round, rounds.map(([key, race]) => [key, race.name]), roundPreference ?? defaultRound);
  if (!(round.value in season) || !season[roundPreference]) round.value = defaultRound;
  const drivers = [...new Set(rounds.flatMap(([, race]) => race.entries.map((entry) => entry.driver)))].sort();
  const choices = drivers.map((code) => [code, code]);
  setOptions(first, choices, driverOne);
  setOptions(second, choices, driverTwo ?? drivers[1]);
  keepDriversDistinct(second);
}

function keepDriversDistinct(changed) {
  if (first.value && first.value === second.value) {
    const other = changed === first ? second : first;
    other.value = [...other.options].find((option) => option.value !== changed.value)?.value ?? '';
  }
}

function renderRace(race) {
  const leader = race.entries.find(({ position }) => position === 1);
  el('race-meta').textContent = `Round ${round.value} · ${date.format(new Date(race.date + 'T00:00:00Z'))}`;
  el('race-name').textContent = race.name;
  el('winner').textContent = leader.driver;
  el('winner-grid').textContent = leader.grid > 0 ? `P${leader.grid}` : '—';
  el('winner-points').textContent = number.format(leader.points);
  table('race-table', ['Driver', 'Constructor', 'Finish', 'Grid', 'Places gained', 'Points'], race.entries.map((entry) => {
    const change = entry.grid > 0 && entry.position != null ? entry.grid - entry.position : null;
    return [entry.driver, entry.team, entry.position, entry.grid || null,
      change > 0 ? `+${change}` : change, number.format(entry.points)];
  }));
}

function renderSeason(season) {
  const standings = new Map();
  for (const [key, race] of Object.entries(season)) {
    if (Number(key) > Number(round.value)) break;
    for (const entry of race.entries) {
      const name = entry[group.value];
      const total = standings.get(name) ?? { points: 0, wins: 0 };
      total.points += entry.points;
      total.wins += Number(entry.position === 1);
      standings.set(name, total);
    }
  }
  const sorted = [...standings].sort(([nameA, a], [nameB, b]) =>
    b.points - a.points || b.wins - a.wins || nameA.localeCompare(nameB));
  el('points-cutoff').textContent = `Round ${round.value}`;
  table('season-table', [group.value === 'driver' ? 'Driver' : 'Constructor', 'Grand Prix points', 'Wins'],
    sorted.map(([name, total]) => [name, number.format(total.points), total.wins]));
}

function renderComparison(season) {
  const stats = { firstPoints: 0, secondPoints: 0, firstAhead: 0, secondAhead: 0 };
  const rows = Object.entries(season).map(([key, race]) => {
    const a = race.entries.find((entry) => entry.driver === first.value);
    const b = race.entries.find((entry) => entry.driver === second.value);
    stats.firstPoints += a?.points ?? 0;
    stats.secondPoints += b?.points ?? 0;
    if (a?.position && b?.position) {
      stats.firstAhead += Number(a.position < b.position);
      stats.secondAhead += Number(b.position < a.position);
    }
    return [`R${key} · ${race.name}`, a?.position, b?.position, a?.points, b?.points];
  });
  const { firstPoints, secondPoints, firstAhead, secondAhead } = stats;
  el('compare-summary').textContent = `${first.value} ${number.format(firstPoints)} pts · ${second.value} ${number.format(secondPoints)} pts. Finished ahead ${firstAhead}–${secondAhead}.`;
  table('compare-table', ['Grand Prix', `${first.value} finish`, `${second.value} finish`, `${first.value} pts`, `${second.value} pts`], rows);
}

function updateUrl() {
  const url = new URL(location.href);
  url.search = new URLSearchParams({
    year: year.value, round: round.value, view: currentView,
    group: group.value, driver1: first.value, driver2: second.value,
  });
  history.replaceState(null, '', url);
}

function render() {
  const season = results[year.value];
  renderRace(season[round.value]);
  if (currentView === 'season') renderSeason(season);
  if (currentView === 'compare') renderComparison(season);
  for (const button of views) {
    const active = currentView === button.dataset.view;
    button.setAttribute('aria-pressed', String(active));
    el(button.dataset.view).hidden = !active;
  }
  el('status').textContent = '';
  updateUrl();
}

async function load() {
  try {
    const response = await fetch('./results.json');
    if (!response.ok) throw new Error('Results unavailable');
    results = await response.json();
    const years = Object.keys(results).sort().reverse();
    const count = years.reduce((total, key) => total + Object.keys(results[key]).length, 0);
    el('race-count').textContent = number.format(count);
    el('coverage-years').textContent = `${years.at(-1)}–${years[0]} · F1DB snapshot`;
    setOptions(year, years.map((key) => [key, key]), params.get('year'));
    if (views.some((button) => button.dataset.view === params.get('view'))) currentView = params.get('view');
    if (params.get('group') === 'team') group.value = 'team';
    loadSeason(params.get('round'), params.get('driver1'), params.get('driver2'));
    render();
    year.disabled = round.disabled = el('share').disabled = false;
    el('report').hidden = false;
  } catch {
    el('status').textContent = 'Results could not load. Refresh the page to try again.';
  }
}

year.addEventListener('change', () => {
  loadSeason(null, first.value, second.value);
  render();
});
round.addEventListener('change', render);
group.addEventListener('change', render);
for (const driver of [first, second]) {
  driver.addEventListener('change', () => {
    keepDriversDistinct(driver);
    render();
  });
}
for (const button of views) {
  button.addEventListener('click', () => {
    currentView = button.dataset.view;
    render();
  });
}
el('share').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText(location.href);
    el('status').textContent = 'Link copied.';
  } catch {
    el('status').textContent = 'Copy the link from your browser address bar.';
  }
});

load();
