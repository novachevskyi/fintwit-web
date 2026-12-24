import { useCallback, useEffect, useState } from 'react'
import type { RedditTrendReport } from '../types'

const EMPTY: RedditTrendReport = {
  available: true,
  captured_at: null,
  subreddits: [],
  tickers: [],
}

/**
 * Latest stored Reddit trend ranking (issue #6).
 *
 * The endpoint serves the last completed worker run, so this is a plain fetch
 * polling once a minute. Keep the last completed report if refreshing fails.
 */
export function useRedditTrends(limit = 10) {
  const [data, setData] = useState<RedditTrendReport>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  const load = useCallback(
    (signal?: AbortSignal) => {
      setError(false)

      return fetch(`/api/reddit/trends?limit=${limit}`, { signal })
        .then((res) => {
          if (!res.ok) throw new Error('Failed to fetch Reddit trends')
          return res.json()
        })
        .then((payload) => {
          setData({ ...EMPTY, ...(payload ?? {}) })
        })
        .catch((err) => {
          if (err.name === 'AbortError') return
          setError(true)
        })
        .finally(() => {
          if (!signal?.aborted) setLoading(false)
        })
    },
    [limit],
  )

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      await load(controller.signal)
      if (!controller.signal.aborted) timer = setTimeout(poll, 60_000)
    }
    poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [load])

  return { data, loading, error, refresh: load }
}
