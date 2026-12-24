import { useEffect, useState } from 'react'
import type { RedditSourceStatus } from '../types'

function timestamp(value?: string | null) {
  return value ? new Date(value).toLocaleString() : 'not yet collected'
}

/** Poll health even while cached posts remain visible; never trigger a scrape. */
export default function RedditSourceNotice() {
  const [data, setData] = useState<RedditSourceStatus | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      const request = new AbortController()
      const cancel = () => request.abort()
      controller.signal.addEventListener('abort', cancel, { once: true })
      const timeout = setTimeout(cancel, 15_000)
      try {
        const response = await fetch('/api/reddit/status', { signal: request.signal })
        if (!response.ok) throw new Error('Source status unavailable')
        const payload = await response.json()
        if (!payload.provider || !Array.isArray(payload.warnings)) throw new Error('Invalid status')
        if (!controller.signal.aborted) {
          setData(payload)
          setFailed(false)
        }
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      } finally {
        clearTimeout(timeout)
        controller.signal.removeEventListener('abort', cancel)
        if (!controller.signal.aborted) timer = setTimeout(load, 30_000)
      }
    }
    load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])

  const warnings = [...(data?.warnings ?? [])]
  if (failed) warnings.unshift('Cannot check Reddit source health. The backend may be offline; displayed results may be stale. Retrying automatically.')
  const warning = warnings.length > 0
  return (
    <aside
      role={warning ? 'alert' : 'status'}
      aria-label="Reddit source status"
      className={`rounded-xl border px-3 py-2 text-xs ${warning
        ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
        : 'border-zinc-200 bg-zinc-50 text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400'}`}
    >
      <p className="font-semibold">
        {data?.label ?? 'Reddit source'} · {warning ? 'Attention needed' : data?.state === 'ok' ? 'Collection responding' : 'Checking / waiting for collection'}
      </p>
      {data?.note && <p className="mt-1">{data.note}</p>}
      {data?.worker?.state === 'scraping' && data.analysis?.total != null && (
        <p className="mt-1">Local analysis: {data.analysis.new_done}/{data.analysis.new_total} new texts · {data.analysis.cached} cached posts. The first run can take several minutes.</p>
      )}
      {warnings.length > 0 && (
        <ul className="mt-1 list-disc space-y-1 pl-4">
          {warnings.map((message) => <li key={message}>{message}</li>)}
        </ul>
      )}
      {data && (
        <details className="mt-1">
          <summary className="cursor-pointer">Collection times and source details</summary>
          <p className="mt-1">Trend report: {timestamp(data.report_at)}. Next trend attempt: {timestamp(data.worker?.next_attempt_at)}.</p>
          {data.subreddits?.map((sub) => (
            <p key={sub.subreddit} className="mt-1">
              r/{sub.subreddit}: {sub.state} · last collected {timestamp(sub.last_success_at)} · newest post {timestamp(sub.newest_post_at)}
            </p>
          ))}
          {data.provider === 'arctic_shift' && <a className="mt-1 inline-block underline" href="https://status.arctic-shift.photon-reddit.com" target="_blank" rel="noreferrer">Arctic Shift service status</a>}
        </details>
      )}
    </aside>
  )
}
