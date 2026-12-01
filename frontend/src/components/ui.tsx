import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, Navigate, useLocation } from 'react-router-dom'
import { ApiError } from '../api/client'
import { useAuth } from '../features/auth/AuthContext'

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return <div className="muted" role="status" aria-live="polite"><span className="spinner" /> {label}</div>
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null
  const msg = error instanceof ApiError ? error.body.message : 'Something went wrong.'
  const ref = error instanceof ApiError && error.body.request_id ? ` (ref ${error.body.request_id})` : ''
  return <div className="banner error" role="alert">{msg}{ref}</div>
}

export function ProtectedRoute({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  const loc = useLocation()
  if (loading) return <main className="page"><Spinner /></main>
  if (!user) return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  return <>{children}</>
}

/** Page frame for signed-in pages. `journey` pages (Files, Review, Decision, projects) render their own content width. */
export function Layout({ children, wide = false, context, flow, journey = false }: { children: ReactNode; wide?: boolean; context?: ReactNode; flow?: ReactNode; journey?: boolean }) {
  const { user, logout } = useAuth()
  return (
    <div className={journey ? 'jr' : undefined}>
      <div className="j-masthead">
      <header className={`j-topbar${wide ? ' j-wide' : ''}`}>
        <div className="j-topbar-inner">
          <Link to="/projects" className="j-brand"><span className="j-brand-mark" aria-hidden="true">P</span>Percollate</Link>
          {context && <span className="j-context">{context}</span>}
          <span className="spacer" />
          {user && <AccountMenu email={user.email} onSignOut={logout} />}
        </div>
      </header>
      {flow}
      </div>
      {journey ? children : <main className={wide ? 'page page-wide' : 'page'}>{children}</main>}
    </div>
  )
}

/** Profile button in the top bar; opens the signed-in account's details and Sign out. */
function AccountMenu({ email, onSignOut }: { email: string; onSignOut: () => unknown }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const btn = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); btn.current?.focus() } }
    document.addEventListener('pointerdown', away); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc) }
  }, [open])
  const initial = (email.trim()[0] || '?').toUpperCase()
  return (
    <div className="j-account" ref={box}>
      <button ref={btn} type="button" className="j-avatar" aria-label="Account" aria-haspopup="true" aria-expanded={open}
              aria-controls="account-menu" title={email} onClick={() => setOpen((o) => !o)}>{initial}</button>
      {open && (
        <div id="account-menu" className="j-account-menu" role="group" aria-label="Account">
          <div className="j-account-head">
            <span className="j-avatar large" aria-hidden="true">{initial}</span>
            <span className="j-account-id"><span className="j-muted j-small">Signed in as</span><strong className="j-account-email">{email}</strong></span>
          </div>
          <div className="j-account-links">
            <Link to="/projects" onClick={() => setOpen(false)}>Your bid projects</Link>
            <button type="button" onClick={() => { setOpen(false); onSignOut() }}>Sign out</button>
          </div>
        </div>)}
    </div>
  )
}

export function formatBytes(n: number) {
  return n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`
}
