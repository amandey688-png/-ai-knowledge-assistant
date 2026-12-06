import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, cache, cached, load as fetchCached, setToken, type User } from './api'

/** Loads data for a page and exposes loading / error / reload, so every page handles them the same way.
 *  The data is fetched again every few seconds while the tab is visible, so pages stay up to date. */
const LIVE_MS = 4000
function useLoad<T>(path: string) {
  const [data, setData] = useState<T | null>(cached<T>(path) ?? null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(!cache.has(path))
  const load = useCallback(() => {
    fetchCached<T>(path)
      .then((d) => { setData(d); setError('') })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }, [path])
  useEffect(() => {
    load()
    const timer = setInterval(() => { if (!document.hidden) load() }, LIVE_MS)
    return () => clearInterval(timer)
  }, [load])
  const reload = () => { setLoading(true); load() }
  return { data, error, loading, reload }
}

function Status({ loading, error, empty, children }: { loading: boolean; error: string; empty?: string | false; children: ReactNode }) {
  if (error) return <div className="banner error" role="alert">{error}</div>
  if (loading) return <Loader />
  if (empty) return <p className="muted">{empty}</p>
  return <>{children}</>
}

/** The one loading indicator used everywhere: three bouncing dots and a label. */
export const Loader = ({ label = 'Loading' }: { label?: string }) => (
  <div className="loader" role="status"><span className="bounce" aria-hidden="true"><i /><i /><i /></span>{label}</div>
)

/** Plain-language labels for the status values stored in the database. */
const LABELS: Record<string, string> = {
  indexed: 'Ready to use', failed: 'Could not be read', pending: 'Waiting for approval', approved: 'Approved',
  rejected: 'Not approved', cancelled: 'Cancelled', open: 'Open', in_progress: 'Being worked on', closed: 'Closed',
  low: 'Low', medium: 'Medium', high: 'High', pending_confirmation: 'Needs confirmation',
}
const FORMATS: Record<string, string> = { pdf: 'PDF', docx: 'Word', txt: 'Text', md: 'Text' }
const Pill = ({ value }: { value: string }) => <span className={'pill ' + value}>{LABELS[value] ?? value.replace('_', ' ')}</span>

/** Shows a document's text: lines starting with # are headings, lines starting with - are list items. */
function DocumentReader({ id, onClose }: { id: number; onClose: () => void }) {
  const { data, error, loading } = useLoad<{ title: string; content: string; uploaded_at: string }>(`/documents/${id}/content`)
  return (
    <section className="panel reader" aria-label="Document">
      <div className="row"><h2>{data?.title ?? 'Document'}</h2><span style={{ flex: 1 }} />
        <button className="btn small" onClick={onClose}>Close</button></div>
      <Status loading={loading} error={error}>
        {data && <p className="muted small">Last updated {when(data.uploaded_at)}</p>}
        {data?.content.split('\n').filter((line) => line.trim()).map((line, i) => {
          const heading = /^(#{1,6})\s+(.*)$/.exec(line)
          if (heading) return heading[1].length === 1 ? <h3 key={i} className="doc-title">{heading[2]}</h3> : <h4 key={i}>{heading[2]}</h4>
          if (/^[-*]\s+/.test(line)) return <p key={i} className="doc-item">{line.replace(/^[-*]\s+/, '')}</p>
          return <p key={i}>{line}</p>
        })}
      </Status>
    </section>
  )
}
const when = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })

// ---------- Login ----------

type DemoAccount = { name: string; email: string; department: string; role: string; is_admin: number }

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [demo, setDemo] = useState<DemoAccount[]>([])
  useEffect(() => { api<DemoAccount[]>('/auth/demo-accounts').then(setDemo).catch(() => {}) }, [])

  async function signIn(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { token } = await api<{ token: string }>('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) })
      setToken(token)
      onSignedIn()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login">
      <section className="login-hero">
        <div className="logo-mark big-mark" aria-hidden="true" />
        <h1>Meridian Works <span>Assistant</span></h1>
        <p>Your workplace questions answered, and your requests handled, in one place.</p>
        <ul>
          <li>Policy answers with the source shown</li>
          <li>Your own leave balance and requests</li>
          <li>Leave requests and tickets, saved only when you confirm</li>
        </ul>
      </section>
      <section className="login-side">
      <h2>Sign in</h2>
      <p className="muted">Use your work email to continue.</p>
      <form className="panel form" onSubmit={signIn}>
        <label htmlFor="email">Work email</label>
        <input id="email" type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        {error && <div className="banner error" role="alert">{error}</div>}
        <button className="btn primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
      {demo.length > 0 && (
        <div className="panel">
          <div className="label">Demo accounts · password for all: demo1234</div>
          <div className="demo-list">
            {demo.map((a) => (
              <button key={a.email} className="demo" type="button" onClick={() => { setEmail(a.email); setPassword('demo1234') }}>
                <strong>{a.name}</strong>
                <span className="muted small">{a.role} · {a.department}{a.is_admin ? ' · admin' : ''}</span>
              </button>
            ))}
          </div>
        </div>
      )}
      </section>
    </main>
  )
}

// ---------- Documents ----------

type Doc = {
  id: number; filename: string; title: string; file_type: string; version: number
  chunk_count: number; status: string; error: string | null; uploaded_at: string; uploaded_by: string | null
}

export function Documents({ user }: { user: User }) {
  const { data, error, loading, reload } = useLoad<Doc[]>('/documents')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const [reading, setReading] = useState<number | null>(null)

  async function upload(file: File | undefined) {
    if (!file) return
    setBusy(true)
    setNotice(null)
    const body = new FormData()
    body.append('file', file)
    try {
      const doc = await api<Doc>('/documents', { method: 'POST', body })
      setNotice({ kind: 'ok', text: `"${doc.title}" was added. The assistant can answer from it now.` })
      reload()
    } catch (e) {
      setNotice({ kind: 'error', text: (e as Error).message })
    } finally {
      setBusy(false)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  async function remove(doc: Doc) {
    if (!window.confirm(`Remove "${doc.title}"? The assistant will no longer answer from it.`)) return
    try {
      await api(`/documents/${doc.id}`, { method: 'DELETE' })
      setNotice({ kind: 'ok', text: `"${doc.title}" was removed.` })
      if (reading === doc.id) setReading(null)
      reload()
    } catch (e) {
      setNotice({ kind: 'error', text: (e as Error).message })
    }
  }

  return (
    <main className="page">
      <div className="row"><h1>Documents</h1></div>
      <p className="muted">These are the company documents the assistant answers from. Open any of them to read it.</p>
      {user.is_admin ? (
        <div className="panel upload">
          <label htmlFor="file" className="label">Add a document (PDF, Word or text file, up to 10 MB)</label>
          <input id="file" ref={fileInput} type="file" accept=".pdf,.docx,.txt,.md" disabled={busy}
            onChange={(e) => upload(e.target.files?.[0])} />
          <span className="muted small">{busy ? 'Reading the document…' : 'Adding a file with the same name as an existing one replaces it.'}</span>
        </div>
      ) : null}
      {notice && <div className={'banner ' + notice.kind} role="status">{notice.text}</div>}
      <Status loading={loading} error={error} empty={data?.length === 0 && 'No documents yet.'}>
        <div className="table-wrap panel">
          <table>
            <thead><tr><th>Document</th><th>Format</th><th>Last updated</th><th>Added by</th><th>Status</th><th /></tr></thead>
            <tbody>
              {data?.map((d) => (
                <tr key={d.id}>
                  <td><strong>{d.title}</strong>{d.version > 1 && <div className="muted small">Updated {d.version - 1} time{d.version > 2 ? 's' : ''}</div>}</td>
                  <td>{FORMATS[d.file_type] ?? d.file_type}</td>
                  <td>{when(d.uploaded_at)}</td>
                  <td>{d.uploaded_by ?? 'Company'}</td>
                  <td><Pill value={d.status} /></td>
                  <td><div className="row">
                    <button className="btn small" onClick={() => setReading(d.id)} disabled={d.status !== 'indexed'}>Read</button>
                    {user.is_admin ? <button className="btn small" onClick={() => remove(d)}>Remove</button> : null}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Status>
      {reading !== null && <DocumentReader key={reading} id={reading} onClose={() => setReading(null)} />}
    </main>
  )
}

// ---------- My Requests ----------

type Balance = { leave_type: string; entitled: number; used: number; pending: number; available: number }
type Leave = { id: number; employee?: string; leave_type: string; start_date: string; end_date: string; days: number; reason: string; status: string; created_at: string }
type Ticket = { id: number; employee?: string; category: string; priority: string; title: string; description: string; status: string; created_at: string }
type DraftRow = { id: number; to_email: string; subject: string; body: string; created_at: string }
type Mine = { balances: Balance[]; leave_requests: Leave[]; tickets: Ticket[]; drafts: DraftRow[] }

function LeaveTable({ rows, showEmployee }: { rows: Leave[]; showEmployee?: boolean }) {
  if (rows.length === 0) return <p className="muted">No leave requests.</p>
  return (
    <div className="table-wrap panel">
      <table>
        <thead><tr><th>#</th>{showEmployee && <th>Employee</th>}<th>Leave</th><th>From</th><th>To</th><th>Days</th><th>Reason</th><th>Status</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="num">{r.id}</td>{showEmployee && <td>{r.employee}</td>}
              <td>{r.leave_type}</td><td>{r.start_date}</td><td>{r.end_date}</td><td className="num">{r.days}</td>
              <td>{r.reason}</td><td><Pill value={r.status} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TicketTable({ rows, showEmployee }: { rows: Ticket[]; showEmployee?: boolean }) {
  if (rows.length === 0) return <p className="muted">No tickets.</p>
  return (
    <div className="table-wrap panel">
      <table>
        <thead><tr><th>#</th>{showEmployee && <th>Employee</th>}<th>Category</th><th>Priority</th><th>Title</th><th>Status</th><th>Created</th></tr></thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td className="num">{t.id}</td>{showEmployee && <td>{t.employee}</td>}
              <td>{t.category}</td><td><Pill value={t.priority} /></td>
              <td><strong>{t.title}</strong><div className="muted small">{t.description}</div></td>
              <td><Pill value={t.status} /></td><td>{when(t.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function MyRequests() {
  const { data, error, loading } = useLoad<Mine>('/my/requests')
  return (
    <main className="page">
      <div className="row"><h1>My requests</h1></div>
      <p className="muted">Your leave, tickets and email drafts. This page updates by itself when anything changes.</p>
      <Status loading={loading} error={error}>
        {data && <>
          <h2>Leave balance</h2>
          <div className="tiles">
            {data.balances.map((b) => (
              <div key={b.leave_type} className="tile">
                <div className="label">{b.leave_type} leave</div>
                <div className="big">{b.available}<span className="muted small"> days available</span></div>
                <div className="muted small">{b.entitled} per year · {b.used} taken · {b.pending} waiting for approval</div>
              </div>
            ))}
          </div>
          <h2>Leave requests</h2>
          <LeaveTable rows={data.leave_requests} />
          <h2>Tickets</h2>
          <TicketTable rows={data.tickets} />
          <h2>Email drafts</h2>
          {data.drafts.length === 0 ? <p className="muted">No drafts.</p> : data.drafts.map((d) => (
            <details key={d.id} className="panel source">
              <summary><strong>{d.subject}</strong> · to {d.to_email} · {when(d.created_at)} <span className="pill">not sent</span></summary>
              <pre className="draft-body">{d.body}</pre>
            </details>
          ))}
        </>}
      </Status>
    </main>
  )
}

// ---------- Admin ----------

type Log = { id: number; ts: string; employee: string | null; tool_name: string; input: string; output: string; status: string; duration_ms: number; conversation_id: number | null }

function pretty(json: string) {
  try { return JSON.stringify(JSON.parse(json), null, 2) } catch { return json }
}

export function Admin() {
  const [tab, setTab] = useState<'logs' | 'tickets' | 'leave' | 'docs'>('logs')
  const logs = useLoad<Log[]>('/admin/logs')
  const tickets = useLoad<Ticket[]>('/admin/tickets')
  const leave = useLoad<Leave[]>('/admin/leave-requests')
  const docs = useLoad<Doc[]>('/documents')
  const reloadAll = () => { logs.reload(); tickets.reload(); leave.reload(); docs.reload() }

  return (
    <main className="page">
      <h1>Admin</h1>
      <p className="muted">Every tool call the agent makes is recorded here, including rejected ones. Documents are added and removed on the Documents page.</p>
      <div className="row">
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === 'logs'} className={tab === 'logs' ? 'on' : ''} onClick={() => setTab('logs')}>Activity log ({logs.data?.length ?? 0})</button>
          <button role="tab" aria-selected={tab === 'tickets'} className={tab === 'tickets' ? 'on' : ''} onClick={() => setTab('tickets')}>Tickets ({tickets.data?.length ?? 0})</button>
          <button role="tab" aria-selected={tab === 'leave'} className={tab === 'leave' ? 'on' : ''} onClick={() => setTab('leave')}>Leave requests ({leave.data?.length ?? 0})</button>
          <button role="tab" aria-selected={tab === 'docs'} className={tab === 'docs' ? 'on' : ''} onClick={() => setTab('docs')}>Documents ({docs.data?.length ?? 0})</button>
        </div>
        <button className="btn small" onClick={reloadAll}>Refresh</button>
      </div>

      {tab === 'logs' && (
        <Status loading={logs.loading} error={logs.error} empty={logs.data?.length === 0 && 'No tool calls yet. Ask the assistant something first.'}>
          <div className="log panel">
            {logs.data?.map((l) => (
              <details key={l.id}>
                <summary>
                  <span className="muted">{when(l.ts)}</span>
                  <code>{l.tool_name}</code>
                  <span>{l.employee ?? 'system'}</span>
                  <Pill value={l.status} />
                  <span className="muted small num">{l.duration_ms} ms</span>
                </summary>
                <div className="log-detail">
                  <div><div className="label">Input</div><pre>{pretty(l.input)}</pre></div>
                  <div><div className="label">Output</div><pre>{pretty(l.output)}</pre></div>
                </div>
              </details>
            ))}
          </div>
        </Status>
      )}
      {tab === 'tickets' && <Status loading={tickets.loading} error={tickets.error}><TicketTable rows={tickets.data ?? []} showEmployee /></Status>}
      {tab === 'leave' && <Status loading={leave.loading} error={leave.error}><LeaveTable rows={leave.data ?? []} showEmployee /></Status>}
      {tab === 'docs' && (
        <Status loading={docs.loading} error={docs.error} empty={docs.data?.length === 0 && 'No documents yet.'}>
          <div className="table-wrap panel">
            <table>
              <thead><tr><th>Document</th><th>File</th><th>Version</th><th>Chunks</th><th>Uploaded</th><th>By</th><th>Status</th></tr></thead>
              <tbody>
                {docs.data?.map((d) => (
                  <tr key={d.id}>
                    <td><strong>{d.title}</strong></td><td>{d.filename}</td><td className="num">{d.version}</td>
                    <td className="num">{d.chunk_count}</td><td>{when(d.uploaded_at)}</td><td>{d.uploaded_by ?? 'Company'}</td>
                    <td><Pill value={d.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Status>
      )}
    </main>
  )
}
