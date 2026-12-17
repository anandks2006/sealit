import { useState } from 'react'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass } from '../ui.jsx'

const G_LOGO = (
  <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#FFC107" d="M43.6 20.1H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 8 3l5.7-5.7C34.3 6.1 29.4 4 24 4 13 4 4 13 4 24s9 20 20 20 20-9 20-20c0-1.3-.1-2.6-.4-3.9z" />
    <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 15.1 18.9 12 24 12c3.1 0 5.8 1.2 8 3l5.7-5.7C34.3 6.1 29.4 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
    <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" />
    <path fill="#1976D2" d="M43.6 20.1H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C36.9 39.2 44 34 44 24c0-1.3-.1-2.6-.4-3.9z" />
  </svg>
)

export function GoogleButton({ label }) {
  return (
    <a href="/accounts/google/login/" style={{
      display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '.6rem', background: '#fff',
      color: '#3c4043', border: '1px solid #dadce0', borderRadius: 10, padding: '.7rem 1rem',
      fontWeight: 600, textDecoration: 'none', width: '100%', marginTop: '.8rem',
    }}>
      {G_LOGO} {label}
    </a>
  )
}

export default function Login({ onLogin }) {
  const [mode, setMode] = useState('signin') // signin | register | forgot
  const [f, setF] = useState({ email: '', password: '', password2: '', display_name: '' })
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr(''); setMsg('')
    try {
      if (mode === 'signin') onLogin((await api('login/', { email: f.email, password: f.password })).user)
      else if (mode === 'register') onLogin((await api('register/', f)).user)
      else { await api('password-reset/', { email: f.email }); setMsg('If that account exists, a reset link is on its way (when email delivery is configured).') }
    } catch (x) { setErr(x.message); setBusy(false) }
  }

  return (
    <div className="center">
      <Glass className="login" initial={{ opacity: 0, y: 24, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ type: 'spring', stiffness: 200, damping: 24 }}>
        <h1 className="grad">Sealit</h1>
        <p className="muted">Everything you own, with the proof to back it up.</p>
        <form onSubmit={submit}>
          {mode === 'register' && (
            <label>Display name (optional)<input value={f.display_name} onChange={set('display_name')} autoComplete="name" /></label>
          )}
          <label>Email<input type="email" autoComplete="username" required value={f.email} onChange={set('email')} /></label>
          {mode !== 'forgot' && (
            <>
              <label>Password<input type="password" autoComplete={mode === 'register' ? 'new-password' : 'current-password'} required value={f.password} onChange={set('password')} /></label>
              {mode === 'register' && (
                <label>Confirm password<input type="password" autoComplete="new-password" required value={f.password2} onChange={set('password2')} /></label>
              )}
            </>
          )}
          {err && <motion.p role="alert" className="err" initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }}>{err}</motion.p>}
          {msg && <p className="ok-msg">{msg}</p>}
          <Button type="submit" loading={busy}>
            {mode === 'signin' ? 'Sign in' : mode === 'register' ? 'Create account' : 'Send reset link'}
          </Button>
        </form>
        {mode !== 'forgot' && <GoogleButton label={mode === 'register' ? 'Continue with Google' : 'Sign in with Google'} />}
        <div style={{ marginTop: '.9rem', display: 'flex', justifyContent: 'space-between' }}>
          {mode === 'signin' && (
            <>
              <button type="button" className="classic" onClick={() => { setMode('register'); setErr('') }}>Create an account</button>
              <button type="button" className="classic" onClick={() => { setMode('forgot'); setErr('') }}>Forgot password?</button>
            </>
          )}
          {mode !== 'signin' && (
            <button type="button" className="classic" onClick={() => { setMode('signin'); setErr(''); setMsg('') }}>Back to sign in</button>
          )}
        </div>
      </Glass>
    </div>
  )
}

export function ResetPassword() {
  const params = new URLSearchParams(window.location.search)
  const [f, setF] = useState({ new_password1: '', new_password2: '' })
  const [err, setErr] = useState('')
  const [done, setDone] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try {
      await api('password-reset/confirm/', { uid: params.get('uid') || '', token: params.get('token') || '', ...f })
      setDone(true)
    } catch (x) { setErr(x.message) }
  }
  return (
    <div className="center">
      <Glass className="login">
        <h1 className="grad">Set a new password</h1>
        {done ? (
          <><p className="muted">Password updated. You can now sign in with it.</p>
            <a className="btn primary" href="/"><span className="btn-in">Go to Sealit</span></a></>
        ) : (
          <form onSubmit={submit}>
            <label>New password<input type="password" autoComplete="new-password" required value={f.new_password1} onChange={set('new_password1')} /></label>
            <label>Confirm new password<input type="password" autoComplete="new-password" required value={f.new_password2} onChange={set('new_password2')} /></label>
            {err && <p className="err">{err}</p>}
            <Button type="submit">Set password</Button>
          </form>
        )}
      </Glass>
    </div>
  )
}
