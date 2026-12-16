export const F1_RED = '#e10600';
export const CYAN = '#00d2ff';
export const PURPLE = '#7b2ff7';
export const GREEN = '#00e676';
export const ORANGE = '#ff8800';
export const YELLOW = '#ffc906';

export const CHART_COLORS = [
  F1_RED, CYAN, PURPLE, GREEN, ORANGE,
  '#ff6b9d', YELLOW, '#39b54a', '#ff4081', '#00bcd4',
  '#8e44ad', '#e67e22', '#1abc9c', '#e74c3c', '#3498db',
  '#f39c12', '#2ecc71', '#9b59b6', '#e91e63', '#00acc1',
];

export const TEAM_COLORS = {
  'Racing Bulls': '#6692FF',
  'Audi': '#B2BCC2',
  'Cadillac': '#C5A46D',
  'Red Bull Racing': '#3671C6',
  'Ferrari': '#E8002D',
  'Mercedes': '#27F4D2',
  'McLaren': '#FF8000',
  'Aston Martin': '#229971',
  'Alpine': '#FF87BC',
  'Williams': '#64C4FF',
  'AlphaTauri': '#6692FF',
  'RB': '#6692FF',
  'Kick Sauber': '#52E252',
  'Alfa Romeo': '#C92D4B',
  'Haas F1 Team': '#B6BABD',
};

export const DRIVERS = ['VER', 'HAM', 'LEC', 'NOR', 'SAI', 'PIA', 'ALO', 'RUS', 'PER', 'STR'];

/** First season with FastF1 lap/telemetry data. */
export const FIRST_SEASON = 2018;

/** Seasons from the current year back to `from` (newest first). */
export function seasonOptions(from = FIRST_SEASON) {
  const current = new Date().getUTCFullYear();
  const years = [];
  for (let y = current; y >= from; y -= 1) years.push(y);
  return years;
}

export const NAV_ITEMS = [
  { href: '/', label: 'Race Data', icon: '📊' },
  { href: '/telemetry', label: 'Telemetry', icon: '🏎️' },
  { href: '/predictions', label: 'ML Baseline', icon: '🤖' },
  { href: '/advanced', label: 'Model Card', icon: '🧠' },
  { href: '/engineer', label: 'AI Engineer', icon: '💬' },
  { href: '/season', label: 'Season', icon: '🏆' },
  { href: '/fantasy', label: 'Fantasy F1', icon: '🎮' },
  { href: '/h2h', label: 'Head to Head', icon: '⚔️' },
  { href: '/strategy', label: 'Strategy', icon: '🛞' },
  { href: '/radar', label: 'Radar', icon: '🕸️' },
  { href: '/laptimes', label: 'Lap Times', icon: '⏱️' },
  { href: '/calendar', label: 'Calendar', icon: '📅' },
  { href: '/replay', label: 'Race Replay', icon: '🏁' },
];
