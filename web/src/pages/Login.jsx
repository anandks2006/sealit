import { useState } from 'react'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass } from '../ui.jsx'

export default function Login({ onLogin }) {
  const [f, setF] = useState({ email: '', password: '' })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { onLogin((await api('login/', f)).user) } catch (x) { setErr(x.message); setBusy(false) }
  }
  return (
    <div className="center">
      <Glass className="login" initial={{ opacity: 0, y: 24, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ type: 'spring', stiffness: 200, damping: 24 }}>
        <h1 className="grad">Sealit</h1>
        <p className="muted">Everything you own, with the proof to back it up.</p>
        <form onSubmit={submit}>
          <label>Email<input type="email" autoComplete="username" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
          <label>Password<input type="password" autoComplete="current-password" required value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
          {err && <motion.p role="alert" className="err" initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }}>{err}</motion.p>}
          <Button type="submit" loading={busy}>Sign in</Button>
        </form>
        <a className="classic" href="/accounts/register/">Create an account</a>
      </Glass>
    </div>
  )
}
