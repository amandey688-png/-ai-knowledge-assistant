import { useCallback, useEffect, useState } from 'react'
import { api, cache, hasToken, load, setToken, type User } from './api'
import Chat from './Chat'
import { Admin, Documents, Loader, Login, MyRequests } from './Pages'

type View = 'chat' | 'documents' | 'requests' | 'admin'
const VIEWS: { id: View; label: string; adminOnly?: boolean }[] = [
  { id: 'chat', label: 'Chat' },
  { id: 'documents', label: 'Documents' },
  { id: 'requests', label: 'My requests' },
  { id: 'admin', label: 'Admin', adminOnly: true },
]

export default function App() {
  const [user, setUser] = useState<User | null>(null)
  const [checking, setChecking] = useState(hasToken())
  const [view, setView] = useState<View>('chat')

  const signOut = useCallback(() => {
    setToken('')
    cache.clear()
    setUser(null)
    setView('chat')
  }, [])

  const loadUser = useCallback(() => {
    api<User>('/me').then((me) => {
      setUser(me)
      // fetch every page's data now, so each tab opens instantly
      const pages = ['/conversations', '/documents', '/my/requests']
      if (me.is_admin) pages.push('/admin/logs', '/admin/tickets', '/admin/leave-requests')
      pages.forEach((path) => { load(path).catch(() => {}) })
    }).catch(signOut).finally(() => setChecking(false))
  }, [signOut])

  useEffect(() => { if (hasToken()) loadUser() }, [loadUser])
  useEffect(() => {
    window.addEventListener('session-expired', signOut)
    return () => window.removeEventListener('session-expired', signOut)
  }, [signOut])

  if (checking) {
    return (
      <div className="splash" role="status">
        <div className="logo-mark big-mark" aria-hidden="true" />
        <div className="splash-name">Meridian Works <span>Assistant</span></div>
        <Loader label="Getting things ready" />
      </div>
    )
  }
  if (!user) return <Login onSignedIn={() => { setChecking(true); loadUser() }} />

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand"><div className="logo-mark" aria-hidden="true" />Meridian Works <span>Assistant</span></div>
        <nav aria-label="Main">
          {VIEWS.filter((v) => !v.adminOnly || user.is_admin).map((v) => (
            <button key={v.id} className={view === v.id ? 'on' : ''} aria-current={view === v.id ? 'page' : undefined}
              onClick={() => setView(v.id)}>{v.label}</button>
          ))}
        </nav>
        <div className="who">
          <div className="avatar" aria-hidden="true">{user.name.split(' ').map((w) => w[0]).join('').slice(0, 2)}</div>
          <div><strong>{user.name}</strong><div className="muted small">{user.role} · {user.department}</div></div>
          <button className="btn small" onClick={signOut}>Sign out</button>
        </div>
      </header>
      {/* key={user.id} drops all page state when a different employee signs in */}
      {view === 'chat' && <Chat key={user.id} />}
      {view === 'documents' && <Documents user={user} />}
      {view === 'requests' && <MyRequests />}
      {view === 'admin' && user.is_admin ? <Admin /> : null}
    </div>
  )
}
