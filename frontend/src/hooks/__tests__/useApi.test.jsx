import { act, renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useApi } from '../useApi';

describe('useApi', () => {
  it('does nothing while the key is null', () => {
    const fetcher = vi.fn();
    const { result } = renderHook(() => useApi(null, fetcher));
    expect(result.current).toMatchObject({ loading: false, data: null, error: null });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('loads data for a key and exposes errors', async () => {
    const { result, rerender } = renderHook(({ k, f }) => useApi(k, f), {
      initialProps: { k: 'a', f: () => Promise.resolve({ ok: 1 }) },
    });
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toEqual({ ok: 1 }));
    const err = Object.assign(new Error('down'), { status: 503 });
    rerender({ k: 'b', f: () => Promise.reject(err) });
    expect(result.current.data).toBeNull(); // never shows data for the old key
    await waitFor(() => expect(result.current.error).toBe(err));
  });

  it('ignores a slow response for a previous key', async () => {
    let resolveOld;
    const slow = () => new Promise((r) => { resolveOld = r; });
    const { result, rerender } = renderHook(({ k, f }) => useApi(k, f), { initialProps: { k: 'old', f: slow } });
    rerender({ k: 'new', f: () => Promise.resolve('fresh') });
    await waitFor(() => expect(result.current.data).toBe('fresh'));
    await act(async () => { resolveOld('stale'); });
    expect(result.current.data).toBe('fresh');
  });

  it('retry refetches the same key', async () => {
    const fetcher = vi.fn()
      .mockRejectedValueOnce(Object.assign(new Error('busy'), { status: 503 }))
      .mockResolvedValueOnce('ok');
    const { result } = renderHook(() => useApi('k', fetcher));
    await waitFor(() => expect(result.current.error).toBeTruthy());
    act(() => result.current.retry());
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe('ok'));
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});
