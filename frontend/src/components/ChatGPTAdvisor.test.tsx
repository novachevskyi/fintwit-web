import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import ChatGPTAdvisor from './ChatGPTAdvisor'

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('opens the normal browser with a fresh account request even while an old login is pending', async () => {
  const popup = { location: { href: '' }, close: vi.fn() }
  const open = vi.spyOn(window, 'open').mockReturnValue(popup as unknown as Window)
  const fetch = vi.fn(async (url: string) => ({
    ok: true,
    json: async () => url.includes('/login')
      ? { url: 'https://auth.openai.com/test' }
      : { signed_in: true, account: 'a@example.com', accounts: [], model: null, login_pending: true },
  }))
  vi.stubGlobal('fetch', fetch)
  render(<ChatGPTAdvisor onComplete={() => {}} />)
  await screen.findByText(/Connected: a@example.com/)
  fireEvent.click(screen.getByRole('button', { name: 'Use a different account' }))
  await waitFor(() => expect(fetch).toHaveBeenCalledWith(
    '/api/advisor/chatgpt/login?new_account=true', { method: 'POST' },
  ))
  expect(await screen.findByText(/Choose the account you want/)).toBeInTheDocument()
  expect(open).toHaveBeenCalledWith('about:blank', '_blank')
  expect(popup.location.href).toBe('https://auth.openai.com/test')
})

it('lets the user activate a saved account using its distinct registration', async () => {
  const connected = {
    signed_in: true, account: 'a@example.com', client_id: 'first', model: null,
    accounts: [
      { client_id: 'first', email: 'a@example.com', active: true },
      { client_id: 'second', email: 'b@example.com', active: false },
    ],
  }
  const fetch = vi.fn(async (url: string) => ({
    ok: true, json: async () => url.endsWith('/account')
      ? { ...connected, account: 'b@example.com', client_id: 'second' } : connected,
  }))
  vi.stubGlobal('fetch', fetch)
  render(<ChatGPTAdvisor onComplete={() => {}} />)
  fireEvent.change(await screen.findByRole('combobox', { name: 'Saved ChatGPT account' }), { target: { value: 'second' } })
  await screen.findByText(/Connected: b@example.com/)
  expect(fetch).toHaveBeenCalledWith('/api/advisor/chatgpt/account', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ client_id: 'second' }),
  })
})
