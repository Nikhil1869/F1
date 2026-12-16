import { describe, expect, it } from 'vitest';
import { contrastRatio, readableTextColor } from '../color';

describe('readableTextColor', () => {
  it('lightens a dark team colour until small text passes WCAG AA', () => {
    expect(contrastRatio('#3671c6', '#171d24')).toBeLessThan(4.5);
    const fixed = readableTextColor('#3671c6');
    expect(contrastRatio(fixed, '#171d24')).toBeGreaterThanOrEqual(4.5);
    expect(fixed).not.toBe('#ffffff');
  });

  it('keeps colours that already pass and falls back for bad input', () => {
    expect(readableTextColor('#ff8000')).toBe('#ff8000');
    expect(readableTextColor(undefined)).toBe('#f0f0f5');
  });
});
