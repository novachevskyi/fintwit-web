import type { EarningsMetadata } from '../types'

export default function EarningsSourceNotice({ source, sources, as_of, failed_dates = [], stale_dates = [] }: EarningsMetadata) {
  const names = (sources?.length ? sources : [source]).map((name) => name === 'tradingview' ? 'TradingView' : name === 'nasdaq' ? 'Nasdaq' : name)
  const partial = failed_dates.length > 0
  const stale = stale_dates.length > 0
  return (
    <div className="mb-3 text-xs text-zinc-500">
      <p>{names.join(' + ')} · US-listed companies · Dates and estimates may change.</p>
      {(partial || stale) && (
        <p role="status" className="mt-1 text-amber-600 dark:text-amber-400">
          {partial && <>Unavailable dates: {failed_dates.join(', ')}. Totals cover available reports only. </>}
          {stale && <>Showing saved data for {stale_dates.join(', ')}{as_of ? `; last updated ${new Date(as_of).toLocaleString()}` : ''}.</>}
        </p>
      )}
    </div>
  )
}
