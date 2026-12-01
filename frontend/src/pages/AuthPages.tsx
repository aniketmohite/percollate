import { useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { ErrorBanner } from '../components/ui'
import { useAuth } from '../features/auth/AuthContext'

// Return path after sign-in: only an in-app project path (defence in depth for router open-redirect advisories such as
// GHSA-wrjc-x8rr-h8h6: '//host' or '/\\host' targets can never be produced).
export function safeReturnPath(p: unknown): string {
  return typeof p === 'string' && /^\/projects(?:\/[A-Za-z0-9_-]+)*\/?$/.test(p) ? p : '/projects'
}

function AuthForm({ mode }: { mode: 'login' | 'register' }) {
  const { user, login, register } = useAuth()
  const nav = useNavigate()
  const loc = useLocation() as { state?: { from?: string } }
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  if (user) return <Navigate to={safeReturnPath(loc.state?.from)} replace />

  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null)
    try {
      await (mode === 'login' ? login(email, password) : register(email, password))
      nav(safeReturnPath(loc.state?.from), { replace: true })
    } catch (err) { setError(err) } finally { setBusy(false) }
  }

  return (
    <main className="auth">
      <form className="card auth-card" onSubmit={submit} noValidate>
        <h1>Percollate</h1>
        <p className="muted">{mode === 'login' ? 'Sign in to your bid workbench.' : 'Create an account for your bid workbench.'}</p>
        <ErrorBanner error={error} />
        <label>Email<input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
        <label>Password
          <input type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={password}
                 onChange={(e) => setPassword(e.target.value)} required minLength={mode === 'register' ? 10 : 1} />
        </label>
        {mode === 'register' && <p className="hint">At least 10 characters.</p>}
        <button className="btn primary" disabled={busy || !email || !password}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}</button>
        <p className="small">{mode === 'login' ? <>No account? <Link to="/register">Create one</Link></> : <>Have an account? <Link to="/login">Sign in</Link></>}</p>
      </form>
    </main>
  )
}

export const LoginPage = () => <AuthForm mode="login" />
export const RegisterPage = () => <AuthForm mode="register" />
