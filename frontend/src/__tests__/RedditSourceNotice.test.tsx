import { act, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import RedditSourceNotice from '../components/RedditSourceNotice'
import { RedditTrendsWidget } from '../components/RedditTrendsWidget'

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

const status = {
  provider: 'arctic_shift', label: 'Arctic Shift archive', state: 'warning',
  note: 'Public archive. Collection can be delayed or interrupted.',
  warnings: ['r/stocks: collection failed. Showing saved data.'],
  subreddits: [],
}

it('labels the source and highlights collection failures', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => status })))
  render(<RedditSourceNotice />)
  expect(await screen.findByRole('alert')).toHaveTextContent('collection failed')
  expect(screen.getByText(/Collection can be delayed/)).toBeInTheDocument()
})

it('warns if the backend stops responding and automatically checks again', async () => {
  vi.useFakeTimers()
  const fetch = vi.fn()
    .mockResolvedValueOnce({ ok: true, json: async () => ({ ...status, state: 'ok', warnings: [] }) })
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValue({ ok: true, json: async () => ({ ...status, state: 'ok', warnings: [] }) })
  vi.stubGlobal('fetch', fetch)
  await act(async () => { render(<RedditSourceNotice />) })
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
  expect(screen.getByRole('alert')).toHaveTextContent('backend may be offline')
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('retains the last ranking if polling fails', async () => {
  vi.useFakeTimers()
  const fetch = vi.fn().mockResolvedValueOnce({ ok: true, json: async () => ({
    available: true, captured_at: new Date().toISOString(), subreddits: ['stocks'],
    source: { provider: 'arctic_shift', comparison_available: false },
    tickers: [{ symbol: 'NVDA', mentions: 10, previous_mentions: 0, momentum: 0,
      sentiment_score: 0.2, sentiment: 'bullish', is_emerging: false }],
  }) }).mockRejectedValue(new Error('offline'))
  vi.stubGlobal('fetch', fetch)
  await act(async () => { render(<RedditTrendsWidget />) })
  expect(screen.getByText('NVDA')).toBeInTheDocument()
  expect(screen.getByText(/momentum and emerging labels withheld/)).toBeInTheDocument()
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
  expect(screen.getByText('NVDA')).toBeInTheDocument()
  expect(screen.getByText(/Refresh failing/)).toBeInTheDocument()
})
