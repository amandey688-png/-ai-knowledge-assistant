import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, cached, load, streamChat, type Action, type Draft, type Message, type Source, type ToolStep } from './api'

type Conversation = { id: number; title: string }

const EXAMPLES = [
  'How many casual leaves am I entitled to in a year?',
  'What is the reimbursement limit for travel?',
  'How many leaves do I have left?',
  'Apply for two days of casual leave from 10 December.',
  'My laptop is not charging. Raise an IT ticket and draft an email to my manager.',
]

const TOOL_LABELS: Record<string, string> = {
  search_knowledge_base: 'Policy document search',
  get_employee_profile: 'Your profile lookup',
  get_leave_balance: 'Leave balance check',
  create_leave_request: 'Leave request',
  create_ticket: 'Support ticket',
  list_my_requests: 'Your requests list',
  draft_email: 'Email draft',
}
const STATUS_LABELS: Record<string, string> = {
  running: 'running',
  ok: 'done',
  pending_confirmation: 'needs your confirmation',
  invalid_input: 'rejected: invalid input',
  rejected: 'rejected: not allowed',
  error: 'failed',
}

const blank = (role: Message['role'], content: string, id: Message['id']): Message =>
  ({ id, role, content, sources: [], tools: [], drafts: [], actions: [] })

export default function Chat() {
  const [conversations, setConversations] = useState<Conversation[]>(cached<Conversation[]>('/conversations') ?? [])
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const bottom = useRef<HTMLDivElement>(null)

  const loadConversations = () => load<Conversation[]>('/conversations').then(setConversations).catch(() => {})
  useEffect(() => {
    loadConversations()
    // keep the list of chats up to date (for example after chatting in another tab)
    const timer = setInterval(() => { if (!document.hidden) loadConversations() }, 5000)
    return () => clearInterval(timer)
  }, [])
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'end' }) }, [messages])

  async function open(id: number | null) {
    setError('')
    setConversationId(id)
    if (id === null) return setMessages([])
    const path = `/conversations/${id}/messages`
    setMessages(cached<Message[]>(path) ?? [])  // shown at once if opened before, then refreshed
    try {
      setMessages(await load<Message[]>(path))
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function send(text: string) {
    text = text.trim()
    if (!text || busy) return
    setBusy(true)
    setError('')
    setInput('')
    setMessages((m) => [...m, blank('user', text, `u${Date.now()}`), blank('assistant', '', 'live')])
    const patchLive = (change: (m: Message) => Message) =>
      setMessages((all) => all.map((m) => (m.id === 'live' ? change(m) : m)))
    let finished = false
    try {
      await streamChat(text, conversationId, (event) => {
        if (event.type === 'start') setConversationId(event.conversation_id)
        else if (event.type === 'text') patchLive((m) => ({ ...m, content: m.content + event.text }))
        else if (event.type === 'tool')
          patchLive((m) => {
            const running = m.tools.findIndex((t) => t.name === event.name && t.status === 'running')
            const tools = [...m.tools]
            if (event.status !== 'running' && running >= 0) tools[running] = event
            else tools.push(event)
            return { ...m, tools }
          })
        else if (event.type === 'done') {
          finished = true
          patchLive(() => event.message)
        }
      })
      if (!finished) throw new Error('The connection closed before the answer was complete. Please try again.')
    } catch (e) {
      setError((e as Error).message)
      setMessages((all) => all.filter((m) => m.id !== 'live' || m.content))
    } finally {
      setBusy(false)
      loadConversations()
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    send(input)
  }

  function onActionResolved(messageId: Message['id'], action: Action) {
    setMessages((all) => [
      ...all.map((m) => (m.id === messageId ? { ...m, actions: m.actions.map((a) => (a.id === action.id ? action : a)) } : m)),
      blank('event', action.message ?? '', `e${action.id}`),
    ])
  }

  return (
    <div className="chat-layout">
      <aside className="history">
        <button className="btn primary new-chat" onClick={() => open(null)} disabled={busy}>New chat</button>
        <div className="label">Recent</div>
        {conversations.length === 0 && <p className="muted small">No conversations yet.</p>}
        {conversations.map((c) => (
          <button key={c.id} className={'history-item' + (c.id === conversationId ? ' on' : '')}
            onClick={() => open(c.id)} disabled={busy} title={c.title}>{c.title}</button>
        ))}
      </aside>

      <section className="chat">
        <div className="messages" aria-live="polite">
          {messages.length === 0 && (
            <div className="empty">
              <h2>Ask about a policy, or ask me to raise a request</h2>
              <p className="muted">Answers come from the company documents and your own records. Nothing is created until you confirm it.</p>
              <div className="examples">
                {EXAMPLES.map((q) => <button key={q} className="example" onClick={() => send(q)} disabled={busy}>{q}</button>)}
              </div>
            </div>
          )}
          {messages.map((m) => <MessageView key={m.id} message={m} live={m.id === 'live'} onActionResolved={onActionResolved} />)}
          <div ref={bottom} />
        </div>

        {error && <div className="banner error" role="alert">{error}</div>}
        <form className="composer" onSubmit={onSubmit}>
          <label htmlFor="chat-input" className="sr-only">Message</label>
          <textarea id="chat-input" value={input} rows={1} maxLength={2000} disabled={busy}
            placeholder="Ask about a policy, or ask me to raise a request…"
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(input) } }} />
          <button className="btn primary" disabled={busy || !input.trim()}>{busy ? 'Working…' : 'Send'}</button>
        </form>
      </section>
    </div>
  )
}

function MessageView({ message, live, onActionResolved }: {
  message: Message; live: boolean; onActionResolved: (id: Message['id'], a: Action) => void
}) {
  if (message.role === 'user') return <div className="msg user">{message.content}</div>
  if (message.role === 'event') return <div className="msg event">{message.content}</div>
  return (
    <div className="msg assistant">
      {message.tools.length > 0 && <ToolTrace tools={message.tools} />}
      {message.content
        ? <div className="answer">{withCitations(message.content)}</div>
        : live && <div className="thinking" role="status"><span className="bounce" aria-hidden="true"><i /><i /><i /></span><span className="shimmer">Thinking</span></div>}
      {message.actions.map((a) => <ActionCard key={a.id} action={a} onResolved={(r) => onActionResolved(message.id, r)} />)}
      {message.drafts.map((d) => <DraftCard key={d.id} draft={d} />)}
      {message.sources.length > 0 && <Sources sources={message.sources} />}
    </div>
  )
}

/** Renders [1] markers as small citation chips. */
function withCitations(text: string): ReactNode[] {
  return text.split(/(\[\d+\])/g).map((part, i) =>
    /^\[\d+\]$/.test(part) ? <sup key={i} className="cite-ref">{part.slice(1, -1)}</sup> : part)
}

function ToolTrace({ tools }: { tools: ToolStep[] }) {
  return (
    <ul className="trace" aria-label="Actions the assistant took">
      {tools.map((t, i) => (
        <li key={i} className={'step ' + t.status}>
          <span className="step-name">{TOOL_LABELS[t.name] ?? t.name}</span>
          <code>{t.name}</code>
          <span className="step-status">{STATUS_LABELS[t.status] ?? t.status}</span>
        </li>
      ))}
    </ul>
  )
}

function Sources({ sources }: { sources: Source[] }) {
  return (
    <div className="sources">
      <div className="label">Sources</div>
      {sources.map((s) => (
        <details key={s.n} className="source">
          <summary>
            <span className="cite-ref">{s.n}</span>
            <strong>{s.document}</strong> · {s.section}{s.page ? ` · page ${s.page}` : ''}
          </summary>
          <blockquote>{s.text}</blockquote>
        </details>
      ))}
    </div>
  )
}

const FIELD_LABELS: Record<string, string> = {
  leave_type: 'Leave type', start_date: 'From', end_date: 'To', days: 'Working days', reason: 'Reason',
  category: 'Category', priority: 'Priority', title: 'Title', description: 'Description',
}

function ActionCard({ action, onResolved }: { action: Action; onResolved: (a: Action) => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const what = action.tool_name === 'create_leave_request' ? 'leave request' : `${action.payload.category} ticket`

  async function resolve(verb: 'confirm' | 'cancel') {
    setBusy(true)
    setError('')
    try {
      onResolved(await api<Action>(`/actions/${action.id}/${verb}`, { method: 'POST' }))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={'card action ' + action.status}>
      <div className="card-title">
        {action.status === 'pending' && `Create this ${what}?`}
        {action.status === 'confirmed' && `Created: ${what} #${action.result?.id}`}
        {action.status === 'cancelled' && `Cancelled: ${what} was not created`}
        {action.status === 'failed' && `Not created: ${action.result?.error ?? 'validation failed'}`}
      </div>
      <dl>
        {Object.entries(action.payload).map(([key, value]) => (
          <div key={key}><dt>{FIELD_LABELS[key] ?? key}</dt><dd>{String(value)}</dd></div>
        ))}
      </dl>
      {action.status === 'pending' && (
        <div className="row">
          <button className="btn confirm" onClick={() => resolve('confirm')} disabled={busy}>{busy ? 'Saving…' : 'Confirm'}</button>
          <button className="btn" onClick={() => resolve('cancel')} disabled={busy}>Cancel</button>
          <span className="muted small">Nothing is saved until you confirm.</span>
        </div>
      )}
      {error && <div className="banner error" role="alert">{error}</div>}
    </div>
  )
}

function DraftCard({ draft }: { draft: Draft }) {
  const [copied, setCopied] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(`To: ${draft.to}\nSubject: ${draft.subject}\n\n${draft.body}`)
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return (
    <div className="card draft">
      <div className="card-title">Email draft <span className="pill">not sent</span></div>
      <dl>
        <div><dt>To</dt><dd>{draft.to}</dd></div>
        <div><dt>Subject</dt><dd>{draft.subject}</dd></div>
      </dl>
      <pre className="draft-body">{draft.body}</pre>
      <div className="row"><button className="btn" onClick={copy}>{copied ? 'Copied' : 'Copy draft'}</button></div>
    </div>
  )
}
