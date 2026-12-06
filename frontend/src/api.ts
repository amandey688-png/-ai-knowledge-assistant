// All calls to the backend go through this file. The Claude API key never reaches the browser:
// the frontend only talks to our own /api, and holds a short-lived login token.

export type User = { id: number; name: string; email: string; department: string; role: string; is_admin: number }
export type Source = { n: number; document: string; section: string; page: number | null; text: string }
export type ToolStep = { name: string; status: string }
export type Draft = { id: number; to: string; subject: string; body: string }
export type Action = {
  id: number
  tool_name: 'create_leave_request' | 'create_ticket'
  payload: Record<string, string | number>
  status: 'pending' | 'confirmed' | 'cancelled' | 'failed'
  result: { id?: number; error?: string } | null
  message?: string
}
export type Message = {
  id: number | string
  role: 'user' | 'assistant' | 'event'
  content: string
  sources: Source[]
  tools: ToolStep[]
  drafts: Draft[]
  actions: Action[]
}
export type ChatEvent =
  | { type: 'start'; conversation_id: number }
  | { type: 'text'; text: string }
  | { type: 'tool'; name: string; status: string }
  | { type: 'error'; message: string }
  | { type: 'done'; conversation_id: number; message: Message }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

let token = globalThis.localStorage?.getItem('token') ?? ''

export function setToken(value: string) {
  token = value
  if (value) localStorage.setItem('token', value)
  else localStorage.removeItem('token')
}
export const hasToken = () => token !== ''

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers: Record<string, string> = { Authorization: `Bearer ${token}` }
  if (typeof init.body === 'string') headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch('/api' + path, { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check that the backend is running.')
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail
      : res.status === 422 ? 'That input is not valid. Please check it and try again.'
      : 'The server returned an error. Please try again.'
    // an expired session anywhere except the login form sends the user back to sign-in
    if (res.status === 401 && !path.startsWith('/auth/')) window.dispatchEvent(new Event('session-expired'))
    throw new ApiError(res.status, detail)
  }
  return res
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await request(path, init)).json()
}

/** The last answer for each GET path. A page that was seen before is shown at once from here while a fresh
 *  copy loads in the background. Emptied on sign-out so one employee never sees another's data. */
export const cache = new Map<string, unknown>()
export const cached = <T,>(path: string) => cache.get(path) as T | undefined
export const load = <T,>(path: string) => api<T>(path).then((data) => { cache.set(path, data); return data })

/** Turns a stream of text chunks into parsed Server-Sent Events. Chunks can split anywhere. */
export function createSSEParser(onEvent: (event: ChatEvent) => void) {
  let buffer = ''
  return (chunk: string) => {
    buffer += chunk.replace(/\r\n/g, '\n')
    let end: number
    while ((end = buffer.indexOf('\n\n')) >= 0) {
      const frame = buffer.slice(0, end)
      buffer = buffer.slice(end + 2)
      for (const line of frame.split('\n')) {
        if (!line.startsWith('data:')) continue
        try {
          onEvent(JSON.parse(line.slice(5).trim()))
        } catch {
          // ignore a malformed frame rather than break the whole stream
        }
      }
    }
  }
}

export async function streamChat(message: string, conversationId: number | null, onEvent: (event: ChatEvent) => void) {
  const res = await request('/chat', {
    method: 'POST',
    body: JSON.stringify({ message, conversation_id: conversationId }),
  })
  const reader = res.body!.getReader()
  const decoder = new TextDecoder()
  const feed = createSSEParser(onEvent)
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    feed(decoder.decode(value, { stream: true }))
  }
}
