import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { getFantasyDrivers, simulateFantasy } from '@/lib/api';
import FantasyPage from '../page';

vi.mock('@/lib/api', () => ({ getFantasyDrivers: vi.fn(), simulateFantasy: vi.fn() }));

it('enforces the optional cap and submits the affordable selection once', async () => {
  const codes = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF'];
  getFantasyDrivers.mockResolvedValue({
    budget: 100,
    drivers: codes.map((driver, i) => ({ driver, cost: [25, 20, 20, 20, 20, 15][i] })),
  });
  simulateFantasy.mockResolvedValue(null);
  render(<FantasyPage />);
  fireEvent.click(await screen.findByRole('checkbox', { name: /100-credit challenge/ }));
  const pick = (code) => fireEvent.click(screen.getByRole('button', { name: new RegExp(code) }));
  codes.slice(0, 5).forEach(pick);
  const simulate = screen.getByRole('button', { name: /Simulate Race/ });
  expect(simulate).toBeDisabled();
  expect(screen.getByText(/105 \/ 100 credits/)).toBeVisible();
  pick('AAA');
  pick('FFF');
  expect(simulate).toBeEnabled();
  fireEvent.click(simulate);
  expect(simulateFantasy).toHaveBeenCalledExactlyOnceWith(codes.slice(1), true);
  await screen.findByRole('button', { name: /Simulate Race/ });
});
