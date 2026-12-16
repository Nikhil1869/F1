import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { analyzeLaptimes, getLaptimeRaces } from '@/lib/api';
import LaptimesPage from '../page';

vi.mock('@/lib/api', () => ({ analyzeLaptimes: vi.fn(), getLaptimeRaces: vi.fn() }));
const events = [{ round: 1, name: 'Alpha' }, { round: 2, name: 'Beta' }];

beforeEach(() => vi.resetAllMocks());

it('retries the race list after a schedule outage', async () => {
  getLaptimeRaces.mockRejectedValueOnce({ status: 503, message: 'Schedule unavailable' })
    .mockResolvedValueOnce({ events });
  render(<LaptimesPage />);
  fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
  expect(await screen.findByRole('option', { name: /Beta/ })).toBeInTheDocument();
  expect(analyzeLaptimes).not.toHaveBeenCalled();
});

it('ignores an analysis that fails after the user selects another race', async () => {
  getLaptimeRaces.mockResolvedValue({ events });
  let reject;
  analyzeLaptimes.mockImplementation(() => new Promise((_, fail) => { reject = fail; }));
  render(<LaptimesPage />);
  await screen.findByRole('option', { name: /Beta/ });
  await act(async () => fireEvent.click(screen.getByRole('button', { name: /Analyze/ })));
  fireEvent.change(screen.getByLabelText(/Race:/), { target: { value: '1' } });
  await act(async () => reject({ status: 503, message: 'Beta unavailable' }));
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getByRole('button', { name: /Analyze/ })).toBeEnabled();
});
