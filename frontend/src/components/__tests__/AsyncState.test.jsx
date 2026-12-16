import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AsyncBoundary, ErrorState } from '../ui/AsyncState';
import DataStatusBadge from '../ui/DataStatusBadge';

describe('ErrorState', () => {
  it('shows a provider-outage notice with retry for 503', () => {
    const onRetry = vi.fn();
    render(<ErrorState error={{ status: 503, message: 'Results unavailable' }} onRetry={onRetry} />);
    expect(screen.getByRole('alert')).toHaveTextContent('Data provider unavailable');
    expect(screen.getByRole('alert')).toHaveTextContent('Results unavailable');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('shows 404 as "no data" status, not an alarming error, with no retry', () => {
    render(<ErrorState error={{ status: 404, message: 'VER has no lap 9' }} onRetry={() => {}} />);
    expect(screen.getByRole('status')).toHaveTextContent('No data for this selection');
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('does not offer retry for invalid input (400)', () => {
    render(<ErrorState error={{ status: 400, message: 'Bad year' }} onRetry={() => {}} />);
    expect(screen.queryByRole('button')).toBeNull();
  });

  describe('429 with Retry-After', () => {
    beforeEach(() => vi.useFakeTimers());
    afterEach(() => vi.useRealTimers());
    it('disables retry until the wait is over', () => {
      render(<ErrorState error={{ status: 429, message: 'Slow down', retryAfter: 2 }} onRetry={() => {}} />);
      const button = screen.getByRole('button');
      expect(button).toBeDisabled();
      expect(button).toHaveTextContent('in 2s');
      act(() => { vi.advanceTimersByTime(2100); });
      expect(button).toBeEnabled();
    });
  });
});

describe('AsyncBoundary', () => {
  it('renders loading, then empty, then content', () => {
    const { rerender } = render(<AsyncBoundary loading loadingLabel="Loading laps">{() => 'x'}</AsyncBoundary>);
    expect(screen.getByRole('status')).toHaveTextContent('Loading laps');
    rerender(<AsyncBoundary data={[]} isEmpty={(d) => !d.length}>{() => 'x'}</AsyncBoundary>);
    expect(screen.getByRole('status')).toHaveTextContent('Nothing to show yet');
    rerender(<AsyncBoundary data={[1]} isEmpty={(d) => !d.length}>{(d) => `items:${d.length}`}</AsyncBoundary>);
    expect(screen.getByText('items:1')).toBeInTheDocument();
  });
});

describe('DataStatusBadge', () => {
  it('shows status as text, with cache age, and a full description for screen readers', () => {
    render(<DataStatusBadge provenance={{
      status: 'CACHED', label: 'Cached', description: 'Served from cache.', provider: 'FastF1',
      originalStatus: 'HISTORICAL', cacheAgeSeconds: 7200, notes: [],
    }} />);
    expect(screen.getByText('Cached')).toBeInTheDocument();
    expect(screen.getByText('· 2 h ago')).toBeInTheDocument();
    expect(screen.getByText(/Source: FastF1/)).toBeInTheDocument();
  });
  it('renders nothing without provenance', () => {
    const { container } = render(<DataStatusBadge provenance={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
