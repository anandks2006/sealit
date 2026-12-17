import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Button, Glass, useFetch } from '../ui.jsx'

export default function Settings({ user, onDeleted }) {
  const { data, error } = useFetch('profile/')
  const [f, setF] = useState(null)
  const [pw, setPw] = useState({ old_password: '', new_password1: '', new_password2: '' })
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [confirmDelete, setConfirmDelete] = useState('')
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  const form = f || data
  const set = (k) => (e) => setF({ ...form, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const setPwField = (k) => (e) => setPw({ ...pw, [k]: e.target.value })

  const saveProfile = async (e) => {
    e.preventDefault(); setErr(''); setMsg('')
    try {
      const photo = document.getElementById('profile-photo')?.files?.[0]
      let saved
      if (photo) {
        const fd = new FormData()
        Object.entries(form).forEach(([k, v]) => { if (typeof v !== 'object') fd.append(k, v) })
        fd.append('profile_photo', photo)
        saved = await api('profile/', fd)
      } else {
        saved = await api('profile/', form)
      }
      setF(saved); setMsg('Profile saved.')
    } catch (x) { setErr(x.message) }
  }
  const changePassword = async (e) => {
    e.preventDefault(); setErr(''); setMsg('')
    try {
      await api(data.has_usable_password ? 'password-change/' : 'set-password/', pw)
      setMsg(data.has_usable_password ? 'Password changed.' : 'Password set — you can now also sign in with email + password.')
      window.location.reload()
    } catch (x) { setErr(x.message) }
  }
  const doDelete = async () => {
    try { await api('delete-account/', { confirmation: confirmDelete }); onDeleted && onDeleted() }
    catch (x) { setErr(x.message) }
  }

  return (
    <>
      <h1>Settings</h1>
      {msg && <p className="ok-msg">{msg}</p>}
      {err && <p className="err">{err}</p>}

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Profile</h3>
        <form onSubmit={saveProfile}>
          <div className="two">
            <label>Display name<input value={form.display_name || ''} onChange={set('display_name')} /></label>
            <label>Preferred currency<input maxLength={3} value={form.preferred_currency || ''} onChange={set('preferred_currency')} /></label>
          </div>
          <div className="two">
            <label>Date format<select value={form.preferred_date_format} onChange={set('preferred_date_format')}>
              <option value="YYYY-MM-DD">YYYY-MM-DD</option><option value="DD/MM/YYYY">DD/MM/YYYY</option><option value="MM/DD/YYYY">MM/DD/YYYY</option>
            </select></label>
            <label>Time zone<input value={form.timezone_name || ''} onChange={set('timezone_name')} placeholder="Europe/London" /></label>
          </div>
          <label>Profile photo (optional)<input id="profile-photo" type="file" accept="image/*" /></label>
          <label className="check"><input type="checkbox" checked={!!form.email_notifications} onChange={set('email_notifications')} /> Email me warranty reminders</label>
          <label>Warn me this many days before a warranty expires<input type="number" min="0" value={form.warranty_reminder_days ?? 30} onChange={set('warranty_reminder_days')} /></label>
          <Button type="submit">Save profile</Button>
        </form>
        <dl className="kv" style={{ marginTop: '1rem' }}>
          <dt>Email</dt><dd>{data.email}</dd>
          <dt>Account created</dt><dd>{String(data.created_at).slice(0, 10)}</dd>
        </dl>
      </Glass>

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Security</h3>
        <form onSubmit={changePassword}>
          {data.has_usable_password ? (
            <label>Current password<input type="password" autoComplete="current-password" value={pw.old_password} onChange={setPwField('old_password')} required /></label>
          ) : (
            <p className="muted small">This account signs in with Google and has no password yet. Set one to also sign in with email + password.</p>
          )}
          <label>New password<input type="password" autoComplete="new-password" value={pw.new_password1} onChange={setPwField('new_password1')} required /></label>
          <label>Confirm new password<input type="password" autoComplete="new-password" value={pw.new_password2} onChange={setPwField('new_password2')} required /></label>
          <Button type="submit">{data.has_usable_password ? 'Change password' : 'Set password'}</Button>
        </form>
        <p className="muted small" style={{ marginTop: '.8rem' }}>
          Prefer Google? <a href="/accounts/google/login/">Sign in with Google</a> · mailbox access is separate, under <Link to="/gmail">Gmail</Link>.
        </p>
      </Glass>

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Your data</h3>
        <p><a className="btn ghost" href="/api/export/"><span className="btn-in">Export my records (ZIP)</span></a></p>
        <p className="muted small">Structured JSON for all records plus your original evidence files, with a manifest.</p>
      </Glass>

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Insurance snapshot</h3>
        <p className="muted small">Insurer-ready inventory of everything you own — serials, photos and documented purchase values. Download it now, before you ever need to file a claim.</p>
        <p>
          <a className="btn primary" href="/api/insurance-snapshot.pdf"><span className="btn-in">Download PDF</span></a>{' '}
          <a className="btn ghost" href="/api/insurance-snapshot.csv"><span className="btn-in">Download CSV</span></a>
        </p>
      </Glass>

      <Glass style={{ padding: '1rem' }}>
        <h3>Delete account</h3>
        <p className="muted small">Permanently deletes your account, products, evidence files and share links. Export first if you might want the data.</p>
        <label>Type DELETE to confirm<input value={confirmDelete} onChange={(e) => setConfirmDelete(e.target.value)} /></label>
        <Button variant="ghost" disabled={confirmDelete.trim().toUpperCase() !== 'DELETE'} onClick={doDelete}>Delete my account</Button>
      </Glass>
    </>
  )
}
