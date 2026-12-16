/**
 * Colour helpers for readable text on the app's dark surfaces.
 * Team colours are kept as the hue but lightened until small text reaches
 * the WCAG AA contrast ratio (4.5:1).
 */
const SURFACE = '#171d24'; // --bg-card in globals.css

function rgb(hex) {
  const h = hex.replace('#', '');
  const full = h.length === 3 ? h.split('').map((c) => c + c).join('') : h;
  return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16));
}

function luminance(hex) {
  const [r, g, b] = rgb(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

function mixWithWhite(hex, amount) {
  const toHex = (v) => Math.round(v).toString(16).padStart(2, '0');
  return `#${rgb(hex).map((v) => toHex(v + (255 - v) * amount)).join('')}`;
}

/** The team colour, lightened only as much as needed for readable small text. */
export function readableTextColor(hex, background = SURFACE, target = 4.5) {
  if (!/^#?[0-9a-f]{3}([0-9a-f]{3})?$/i.test(hex || '')) return '#f0f0f5';
  const base = hex.startsWith('#') ? hex : `#${hex}`;
  for (let step = 0; step <= 20; step += 1) {
    const candidate = mixWithWhite(base, step / 20);
    if (contrastRatio(candidate, background) >= target) return candidate;
  }
  return '#ffffff';
}
