import type { HeatmapMetadata } from '../types'

export default function HeatmapSourceNotice({ source, as_of, stale }: HeatmapMetadata) {
  if (!source) return null
  const provider = source === 'tradingview' ? 'TradingView' : 'Unusual Whales'
  return (
    <p className={`mb-3 text-xs ${stale ? 'text-amber-600 dark:text-amber-400' : 'text-zinc-500'}`} role={stale ? 'status' : undefined}>
      {provider} · S&amp;P 500 · Quotes may be delayed
      {stale && <> · Showing saved data{as_of ? ` from ${new Date(as_of).toLocaleString()}` : ''}; live refresh unavailable.</>}
    </p>
  )
}
