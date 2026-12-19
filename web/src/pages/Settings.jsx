import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Button, Glass, useFetch } from '../ui.jsx'

function Household() {
  const [rev, setRev] = useState(0)
  const { data } = useFetch(`household/?r=${rev}`)
  const [email, setEmail] = useState('')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const run = async (fn, after) => { setErr(''); setMsg(''); try { const r = await fn(); if (r?.message) setMsg(r.message); setRev((x) => x + 1); after?.() } catch (e) { setErr(e.message) } }
  if (!data) return null
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <h3>Household</h3>
      <p className="muted small">Let someone you trust view this registry and add products, receipts and service records. They can&apos;t see your account, export, Gmail or notifications, or share or transfer anything. Every action they take is recorded in the audit log under their name.</p>
      <form onSubmit={(e) => { e.preventDefault(); run(() => api('household/invite/', { email }), () => setEmail('')) }}>
        <label>Invite by email (they need a Sealit account)<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <Button type="submit">Send invite</Button>
      </form>
      {data.members.map((m) => (
        <div key={m.id} className="row simple"><div><b>{m.email}</b><small>{m.status === 'ACTIVE' ? 'Has access' : 'Invite pending'}</small></div>
          <Button variant="ghost" onClick={() => run(() => api(`household/remove/${m.id}/`, {}))}>Remove</Button></div>
      ))}
      {data.invites.map((i) => (
        <div key={i.id} className="row simple"><div><b>{i.owner} invited you</b><small>{i.owner_email}</small></div>
          <Button onClick={() => run(() => api(`household/accept/${i.id}/`, {}))}>Accept</Button>
          <Button variant="ghost" onClick={() => run(() => api(`household/remove/${i.id}/`, {}))}>Decline</Button></div>
      ))}
      {data.shared_with_me.map((s) => (
        <div key={s.owner_id} className="row simple"><div><b>{s.owner}&apos;s registry</b><small>You have access</small></div>
          <Button onClick={() => run(() => api('household/switch/', { owner_id: s.owner_id }), () => window.location.assign('/'))}>Open</Button>
          <Button variant="ghost" onClick={() => run(() => api(`household/remove/${s.membership_id}/`, {}))}>Leave</Button></div>
      ))}
      {msg && <p className="ok-msg">{msg}</p>}
      {err && <p className="err" role="alert">{err}</p>}
    </Glass>
  )
}

function Calendar() {
  const [url, setUrl] = useState('')
  const [err, setErr] = useState('')
  const go = async (path, body) => { setErr(''); try { setUrl((await api(path, body)).url) } catch (e) { setErr(e.message) } }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <h3>Calendar</h3>
      <p className="muted small">Subscribe in Google, Apple or Outlook calendar to see warranty ends, return deadlines, maintenance and claim follow-ups, with a reminder 3 days before. Anyone with the link can read it, so keep it private; regenerate to cut off an old link.</p>
      {url ? <input readOnly value={url} onFocus={(e) => e.target.select()} aria-label="Calendar link" /> : <Button onClick={() => go('calendar/')}>Show my calendar link</Button>}
      {url && <Button variant="ghost" onClick={() => go('calendar/regenerate/', {})}>Regenerate link</Button>}
      {err && <p className="err" role="alert">{err}</p>}
    </Glass>
  )
}

function ApiTokens() {
  const { data, error } = useFetch('tokens/')
  const [rev, setRev] = useState(0)
  const [name, setName] = useState('')
  const [raw, setRaw] = useState('')
  const [err, setErr] = useState('')
  const create = async (e) => {
    e.preventDefault(); setErr('')
    try {
      const r = await api('tokens/', { name: name || 'Browser extension' })
      setRaw(r.token); setName(''); setRev((x) => x + 1)
    } catch (x) { setErr(x.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <h3>API tokens</h3>
      <p className="muted small">For the Sealit browser extension and scripts. Tokens act as you — keep them secret, revoke anytime. Shown once at creation.</p>
      <form onSubmit={create}>
        <label>Token name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Browser extension" /></label>
        <Button type="submit">Create token</Button>
      </form>
      {raw && (
        <div style={{ marginTop: '.7rem' }}>
          <label>New token — copy it now<input readOnly value={raw} onClick={(e) => e.target.select()} /></label>
          <p className="muted small">It won't be shown again.</p>
        </div>
      )}
      {err && <p className="err">{err}</p>}
      {error && <p className="err">{error.message}</p>}
      {data && data.results.map((t) => (
        <div key={t.id} className="row simple">
          <div><b>{t.name || 'Unnamed token'}</b><small>{t.masked} · created {String(t.created_at).slice(0, 10)}{t.last_used_at ? ` · last used ${String(t.last_used_at).slice(0, 10)}` : ' · never used'}</small></div>
          <Button variant="ghost" onClick={async () => { await api(`tokens/${t.id}/revoke/`, {}); setRev((x) => x + 1) }}>Revoke</Button>
        </div>
      ))}
      {data && data.results.length === 0 && <p className="muted small">No tokens yet.</p>}
    </Glass>
  )
}

function urlB64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = window.atob(base64)
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)))
}

function PushCard() {
  const { data } = useFetch('push/status/')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  if (!data) return null
  if (!data.enabled) {
    return (
      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Phone notifications</h3>
        <p className="muted small">Web Push isn't configured on this server (SEALIT_VAPID_* keys). Email and in-app reminders still work.</p>
      </Glass>
    )
  }
  const enable = async () => {
    setBusy(true); setMsg('')
    try {
      const perm = await Notification.requestPermission()
      if (perm !== 'granted') { setMsg('Permission denied — enable notifications for Sealit in your browser settings.'); return }
      const reg = await navigator.serviceWorker.ready
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToUint8Array(data.public_key) })
      await api('push/subscribe/', { subscription: sub.toJSON() })
      setMsg('Push notifications on for this device.')
      window.location.reload()
    } catch (e) { setMsg(e.message) }
    setBusy(false)
  }
  const disable = async () => {
    try {
      const reg = await navigator.serviceWorker.ready
      const sub = await reg.pushManager.getSubscription()
      if (sub) { await api('push/unsubscribe/', { endpoint: sub.endpoint }); await sub.unsubscribe() }
      setMsg('Push notifications off on this device.')
      window.location.reload()
    } catch (e) { setMsg(e.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <h3>Phone notifications</h3>
      <p className="muted small">{data.subscribed ? 'This device receives push reminders (warranty, returns, lending, maintenance).' : 'Get warranty, return-window and lending reminders as phone notifications.'}</p>
      {msg && <p className="muted small">{msg}</p>}
      {data.subscribed
        ? <Button variant="ghost" loading={busy} onClick={disable}>Disable on this device</Button>
        : <Button loading={busy} onClick={enable}>Enable notifications</Button>}
    </Glass>
  )
}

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

      <Household />
      <ApiTokens />
      <PushCard />
      <Calendar />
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
