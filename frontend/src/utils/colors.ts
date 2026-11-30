/** Colour helpers for the category colours: readable under black text. */

export const isHex = (v?: string | null) => /^#[0-9a-fA-F]{6}$/.test((v || '').trim());

export function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.trim().slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function rgbToHex(r: number, g: number, b: number): string {
  return '#' + [r, g, b].map((x) => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, '0')).join('').toUpperCase();
}

export function hexToHsl(hex: string): [number, number, number] {
  const [r, g, b] = hexToRgb(hex).map((x) => x / 255);
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min;
  const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}

export function hslToHex(h: number, s: number, l: number): string {
  const k = (n: number) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return rgbToHex(f(0) * 255, f(8) * 255, f(4) * 255);
}

/** `amount` of white mixed into the colour: 0 — as is, 1 — white. */
export function tint(hex: string, amount: number): string {
  const [r, g, b] = hexToRgb(hex);
  return rgbToHex(r + (255 - r) * amount, g + (255 - g) * amount, b + (255 - b) * amount);
}

/** Relative luminance (WCAG). */
export function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map((x) => {
    const c = x / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast of black text on this colour (1…21). */
export const blackContrast = (hex: string) => (luminance(hex) + 0.05) / 0.05;

/**
 * The colour made light enough for black text on it: the same hue, raised
 * in lightness until the contrast reaches `min` (a soft background needs
 * more than a bold accent bar).
 */
export function readable(hex: string, min = 7): string {
  if (!isHex(hex)) return hex;
  if (blackContrast(hex) >= min) return hex.toUpperCase();
  const [h, s, l] = hexToHsl(hex);
  for (let x = l; x <= 0.99; x += 0.01) {
    const c = hslToHex(h, s, x);
    if (blackContrast(c) >= min) return c;
  }
  return '#F7F7F7';
}
