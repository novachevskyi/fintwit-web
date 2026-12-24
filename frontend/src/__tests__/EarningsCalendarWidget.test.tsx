import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import EarningsCalendarWidget from '../components/EarningsCalendarWidget'

let fetchMock: ReturnType<typeof vi.fn>

const PAYLOAD = {
  start_date: '2026-09-03',
  end_date: '2026-09-04',
  days: [
    {
      date: '2026-09-03',
      count: 1,
      rows: [
        {
          symbol: 'AAPL',
          name: 'Apple Inc.',
          date: '2026-09-03',
          session: 'after-hours',
          session_emoji: '🌙',
          market_cap: 3_000_000_000_000,
          eps_forecast: 1.25,
          num_estimates: 12,
          fiscal_quarter_ending: 'Sep/2026',
          last_year_eps: 1.1,
          last_year_report_date: '08/01/2025',
          website: 'https://www.nasdaq.com/market-activity/stocks/aapl/earnings',
        },
      ],
    },
    {
      date: '2026-09-04',
      count: 0,
      rows: [],
    },
  ],
  source: 'nasdaq',
}

beforeEach(() => {
  fetchMock = vi.fn(() =>
    Promise.resolve({ ok: true, json: async () => PAYLOAD } as Response)
  )
  vi.stubGlobal('fetch', fetchMock)
})

describe('EarningsCalendarWidget', () => {
  it('labels fallback data and distinguishes failed dates from empty dates', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({
      ...PAYLOAD, source: 'tradingview', failed_dates: ['2026-09-04'],
    }) } as Response)
    render(<EarningsCalendarWidget />)
    await screen.findByText('AAPL')
    expect(screen.getByText(/TradingView.*US-listed/)).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Totals cover available reports only')
    expect(screen.getByText('Data unavailable for this date')).toBeInTheDocument()
    expect(screen.queryByText('No major earnings')).not.toBeInTheDocument()
  })

  it('shows saved-data warnings and preserves the true count after API trimming', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({
      ...PAYLOAD, source: 'tradingview', stale_dates: ['2026-09-03'], as_of: '2026-09-03T10:00:00Z',
      days: [{ ...PAYLOAD.days[0], count: 129 }],
    }) } as Response)
    render(<EarningsCalendarWidget />)
    await screen.findByText('AAPL')
    expect(screen.getByRole('status')).toHaveTextContent('Showing saved data')
    expect(screen.getByText('+128 more')).toBeInTheDocument()
  })

  it('keeps the reporting currency for non-dollar EPS', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({
      ...PAYLOAD, days: [{ ...PAYLOAD.days[0], rows: [{ ...PAYLOAD.days[0].rows[0], eps_currency: 'EUR' }] }],
    }) } as Response)
    render(<EarningsCalendarWidget />)
    expect(await screen.findByText((_, el) => el?.textContent === '🌙EUR 1.25 est.')).toBeInTheDocument()
  })

  it('renders earnings rows from the API payload', async () => {
    render(<EarningsCalendarWidget />)

    expect(screen.getByText(/earnings calendar/i)).toBeInTheDocument()

    await waitFor(() => {
      expect(screen.getByText('AAPL')).toBeInTheDocument()
    })

    // Emoji + EPS estimate render as sibling text nodes in the same span.
    expect(
      screen.getByText((_, el) => el?.textContent === '🌙$1.25 est.')
    ).toBeInTheDocument()
    expect(screen.getByText('No major earnings')).toBeInTheDocument()
  })

  it('shows a portfolio badge only for held tickers', async () => {
    const portfolioLookup = (symbol: string) => (symbol === 'AAPL' ? ('active' as const) : null)
    render(<EarningsCalendarWidget portfolioLookup={portfolioLookup} />)

    await waitFor(() => {
      expect(screen.getByLabelText('Currently in your portfolio')).toBeInTheDocument()
    })
  })

  it('shows an error message when the fetch fails', async () => {
    fetchMock.mockImplementation(() => Promise.resolve({ ok: false } as Response))
    render(<EarningsCalendarWidget />)

    await waitFor(() => {
      expect(screen.getByText(/could not load the earnings calendar/i)).toBeInTheDocument()
    })
  })
})

describe('EarningsCalendarWidget with reported results', () => {
  it('shows the actual EPS, coloured by the surprise, once a company has reported', async () => {
    const reported = structuredClone(PAYLOAD)
    Object.assign(reported.days[0].rows[0], { eps_actual: 1.31, surprise_pct: 4.8 })
    fetchMock.mockImplementation(() =>
      Promise.resolve({ ok: true, json: async () => reported } as Response)
    )

    render(<EarningsCalendarWidget />)

    const actual = await screen.findByText((_, el) => el?.textContent === '🌙$1.31 act.')
    expect(actual).toHaveClass('text-emerald-600')
  })
})
