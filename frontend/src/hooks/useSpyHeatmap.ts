import { useEffect, useState } from 'react'
import type { HeatmapMetadata, SpyHeatmapDateRange, SpyHeatmapItem, SpyHeatmapResponse } from '../types'

export function useSpyHeatmap(range: SpyHeatmapDateRange = 'one_day') {
  const [data, setData] = useState<SpyHeatmapItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [metadata, setMetadata] = useState<HeatmapMetadata>({})

  useEffect(() => {
    const controller = new AbortController()

    setLoading(true)
    setError(false)

    fetch(`/api/spy-heatmap?date=${range}`, { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error('Failed to fetch SPY heatmap')
        return res.json() as Promise<SpyHeatmapResponse>
      })
      .then((payload) => {
        setData(Array.isArray(payload?.data) ? payload.data : [])
        setMetadata({ source: payload.source, as_of: payload.as_of, stale: payload.stale })
      })
      .catch((err) => {
        if (err.name === 'AbortError') return
        setError(true)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })

    return () => controller.abort()
  }, [range])

  return { data, loading, error, metadata }
}
