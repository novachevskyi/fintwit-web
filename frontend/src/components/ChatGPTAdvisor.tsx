import { useEffect, useState } from 'react'

type Account = { client_id: string; email: string | null; active: boolean }
type Status = {
  signed_in: boolean; account: string | null; model: string | null
  client_id?: string; accounts?: Account[]; login_error?: string; login_pending?: boolean
}

export default function ChatGPTAdvisor({ onComplete }: { onComplete: () => void }) {
  const [status, setStatus] = useState<Status | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    let active = true
    const refresh = async () => {
      try {
        const response = await fetch('/api/advisor/chatgpt/status')
        if (response.ok && active) setStatus(await response.json())
      } catch { /* The page's main connection state reports backend outages. */ }
    }
    void refresh()
    const timer = window.setInterval(() => void refresh(), 5000)
    return () => { active = false; window.clearInterval(timer) }
  }, [])

  async function login(newAccount = false) {
    const popup = window.open('about:blank', '_blank')
    setBusy(true)
    try {
      const response = await fetch(`/api/advisor/chatgpt/login?new_account=${newAccount}`, { method: 'POST' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Could not start sign-in.')
      if (popup) popup.location.href = result.url
      else window.location.assign(result.url)
      setMessage(newAccount
        ? 'Choose the account you want on OpenAI’s sign-in page, then return here.'
        : 'Finish signing in with OpenAI, then return here.')
      setStatus(current => current ? { ...current, login_pending: true } : current)
    } catch (error) {
      popup?.close()
      setMessage((error as Error).message)
    } finally { setBusy(false) }
  }

  async function selectAccount(clientId: string) {
    setBusy(true)
    try {
      const response = await fetch('/api/advisor/chatgpt/account', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: clientId }),
      })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Could not change account.')
      setStatus(result)
      setMessage('ChatGPT account changed.')
    } catch (error) { setMessage((error as Error).message) }
    finally { setBusy(false) }
  }

  async function cancelLogin() {
    setBusy(true)
    try {
      const response = await fetch('/api/advisor/chatgpt/login/cancel', { method: 'POST' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'Could not cancel sign-in.')
      setStatus(current => current ? { ...current, login_pending: false } : current)
      setMessage('Sign-in cancelled. You can close the OpenAI sign-in window.')
    } catch (error) { setMessage((error as Error).message) }
    finally { setBusy(false) }
  }

  async function check() {
    setBusy(true)
    setMessage('Collecting market evidence and asking ChatGPT. This can take a few minutes.')
    try {
      const response = await fetch('/api/advisor/chatgpt/check', { method: 'POST' })
      const result = await response.json()
      if (!response.ok) throw new Error(result.detail || 'The market check could not finish.')
      setMessage(result.summary)
      onComplete()
    } catch (error) {
      setMessage((error as Error).message)
    } finally { setBusy(false) }
  }

  return (
    <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <h2 className="text-sm font-semibold">ChatGPT market check</h2>
      <p className="mt-2 text-sm text-zinc-500">
        {status?.signed_in ? `Connected: ${status.account}. Uses your ChatGPT plan allowance.` : 'Connect your ChatGPT Plus or Pro account to run the advisor.'}
      </p>
      {(status?.accounts?.length ?? 0) > (status?.signed_in ? 1 : 0) && (
        <select aria-label="Saved ChatGPT account" value={status?.signed_in ? status.client_id : ''}
          disabled={busy || status?.login_pending}
          onChange={event => void selectAccount(event.target.value)}
          className="mt-3 max-w-full rounded border bg-transparent px-2 py-1 text-sm">
          {!status?.signed_in && <option value="" disabled>Choose a saved account</option>}
          {status?.accounts?.map(account => (
            <option key={account.client_id} value={account.client_id}>
              {account.email || 'ChatGPT account'} · {account.client_id.slice(-6)}
            </option>
          ))}
        </select>
      )}
      <div className="mt-3 flex flex-wrap gap-3">
        <button type="button" onClick={() => void login()} disabled={busy || status?.login_pending} className="rounded-lg border px-3 py-2 text-sm disabled:opacity-50">Continue with ChatGPT</button>
        <button type="button" onClick={() => void login(true)} disabled={busy} className="rounded-lg border px-3 py-2 text-sm disabled:opacity-50">Use a different account</button>
        {status?.login_pending && <button type="button" onClick={() => void cancelLogin()} disabled={busy} className="rounded-lg border px-3 py-2 text-sm disabled:opacity-50">Cancel sign-in</button>}
        <button type="button" onClick={() => void check()} disabled={busy || !status?.signed_in || status?.login_pending} className="rounded-lg bg-zinc-900 px-3 py-2 text-sm text-white disabled:opacity-50 dark:bg-zinc-100 dark:text-zinc-900">{busy ? 'Running…' : 'Run market check'}</button>
      </div>
      {(message || status?.login_error) && <p className="mt-3 whitespace-pre-wrap text-sm" role="status">{message || status?.login_error}</p>}
    </section>
  )
}
