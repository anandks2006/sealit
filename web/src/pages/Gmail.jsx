import { useState } from 'react'
import { api } from '../api.js'
import { Button, Glass, useFetch } from '../ui.jsx'

const CONSOLE = 'https://console.cloud.google.com'

function CopyRow({ label, value }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try { await navigator.clipboard.writeText(value); setCopied(true); setTimeout(() => setCopied(false), 1600) } catch { /* manual select fallback */ }
  }
  return (
    <div style={{ marginBottom: '.6rem' }}>
      <div className="muted small">{label}</div>
      <div className="row simple">
        <code style={{ wordBreak: 'break-all', flex: 1 }}>{value}</code>
        <Button variant="ghost" onClick={copy}>{copied ? 'Copied ✓' : 'Copy'}</Button>
      </div>
    </div>
  )
}

export default function Gmail() {
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`gmail/status/?r=${rev}`)
  const [q, setQ] = useState('invoice')
  const [messages, setMessages] = useState(null)
  const [msgErr, setMsgErr] = useState('')
  const [picked, setPicked] = useState({})
  const refresh = () => setRev((r) => r + 1)

  const search = async () => {
    setMsgErr('')
    try { setMessages(await api(`gmail/messages/?q=${encodeURIComponent(q)}`)) }
    catch (e) { setMsgErr(e.message) }
  }
  const doImport = async () => {
    const ids = Object.keys(picked).filter((k) => picked[k])
    if (!ids.length) return
    try {
      const r = await api('gmail/import/', { message_ids: ids })
      setMsgErr(`Imported ${r.imported} message(s) into your Evidence Inbox${r.skipped ? ` · ${r.skipped} skipped (already imported)` : ''}${r.failed ? ` · ${r.failed} failed (try again or reconnect Gmail)` : ''}.`)
      setPicked({})
      search()
    } catch (e) { setMsgErr(e.message) }
  }
  const disconnect = async () => {
    if (!confirm('Disconnect Gmail and delete stored credentials?')) return
    await api('gmail/disconnect/', {})
    refresh()
  }

  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  const conn = data.connection
  const connected = conn && conn.status === 'CONNECTED'

  return (
    <>
      <h1>Gmail</h1>
      <p className="muted">Optional. Connect your own Google account (read-only) to pull invoice emails into the Evidence Inbox. Signing in with Google proves who you are; this separately grants mail access — you can disconnect anytime.</p>

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Connection</h3>
        {connected ? (
          <>
            <p>Connected as <b>{conn.email || 'your Google account'}</b> <span className="pill ok">Connected</span></p>
            <p className="muted small">Last sync: {conn.last_sync_at || 'never'}</p>
            <div className="row-between">
              <span />
              <Button variant="ghost" onClick={disconnect}>Disconnect & revoke</Button>
            </div>
            <hr />
            <h3>Import messages</h3>
            <div className="row-between">
              <input className="search" style={{ flex: 1 }} placeholder="Search Gmail, e.g. invoice" value={q} onChange={(e) => setQ(e.target.value)} />
              <Button onClick={search}>Search</Button>
            </div>
            {msgErr && <p className="err">{msgErr}</p>}
            {messages && messages.messages.length === 0 && <p className="muted">No messages match. Try “invoice” or a retailer name.</p>}
            {messages && messages.messages.map((m) => (
              <label key={m.id} className="check">
                <input type="checkbox" disabled={m.imported} checked={!!picked[m.id]}
                  onChange={(e) => setPicked({ ...picked, [m.id]: e.target.checked })} />
                <span><b>{m.subject || '(no subject)'}</b> <span className="muted small">from {m.from}{m.imported ? ' · already imported' : ''}{m.attachments.length ? ` · ${m.attachments.join(', ')}` : ''}</span></span>
              </label>
            ))}
            {messages && <div style={{ marginTop: '.8rem' }}><Button onClick={doImport}>Import selected</Button></div>}
          </>
        ) : (
          <>
            <p>{data.configured ? <span className="pill ok">App configured</span> : <span className="pill warn">App not configured yet</span>}
              {' '}<span className="muted small">{conn ? `Status: ${conn.status}` : 'Not connected'}</span></p>
            <a className="btn primary" href="/integrations/gmail/connect/"><span className="btn-in">Connect Gmail</span></a>
            <p className="muted small">You'll be sent to Google to grant read-only access. Sealit never sees your Google password.</p>
          </>
        )}
      </Glass>

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Autopilot — receipts import themselves</h3>
        <p className="muted small">Save a Gmail search and Sealit sweeps it on a schedule (server command <code>gmail_auto_import</code>): new matches land in your Evidence Inbox automatically — still needing your review before anything is confirmed.</p>
        <AutoForm connection={data.connection} onSaved={refresh} />
      </Glass>

      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>One-time setup (staff, ~5 minutes)</h3>
        <ol style={{ marginLeft: '1.2rem' }}>
          <li>Create/select a project and <a href={`${CONSOLE}/apis/library/gmail.googleapis.com`} target="_blank" rel="noreferrer">enable the Gmail API</a>.</li>
          <li>Configure the <a href={`${CONSOLE}/apis/credentials/consent`} target="_blank" rel="noreferrer">OAuth consent screen</a> (External) and add yourself as a test user.</li>
          <li>Create a <a href={`${CONSOLE}/apis/credentials`} target="_blank" rel="noreferrer">Web OAuth client</a> and add <b>both</b> redirect URIs:</li>
        </ol>
        <CopyRow label="For Connect Gmail" value={data.redirect_uri} />
        <CopyRow label="For Sign in with Google" value={data.login_redirect_uri} />
        <ol start={4} style={{ marginLeft: '1.2rem' }}>
          <li>Save the Client ID + Secret below (staff only, stored encrypted — no files, no restart).</li>
          <li>Everyone can now tap <b>Sign in with Google</b> on the login page, and connect Gmail above.</li>
        </ol>
        {data.is_staff ? (
          <StaffForm initialId={data.app_client_id || ''} source={data.source} onSaved={refresh} />
        ) : (
          <p className="muted small">App credentials are configured by a staff user. {data.configured ? '' : 'Ask your Sealit administrator to complete steps 1–4.'}</p>
        )}
      </Glass>
    </>
  )
}

function AutoForm({ connection, onSaved }) {
  const [enabled, setEnabled] = useState(null)
  const [query, setQuery] = useState(null)
  const [msg, setMsg] = useState('')
  const effEnabled = enabled ?? !!connection?.auto_import_enabled
  const effQuery = query ?? connection?.auto_import_query ?? 'invoice OR receipt OR "order confirmation"'
  const save = async () => {
    try {
      const r = await api('gmail/auto-import/', { enabled: effEnabled, query: effQuery })
      setMsg(r.enabled ? 'Autopilot on — new matching mail will be swept into your inbox.' : 'Autopilot off.')
      onSaved()
    } catch (e) { setMsg(e.message) }
  }
  return (
    <div>
      <label>Gmail search query<input value={effQuery} onChange={(e) => setQuery(e.target.value)} /></label>
      <label className="check"><input type="checkbox" checked={effEnabled} onChange={(e) => setEnabled(e.target.checked)} /> Enable autopilot sweeps</label>
      {connection?.last_auto_import_at && <p className="muted small">Last sweep: {new Date(connection.last_auto_import_at).toLocaleString()}</p>}
      {msg && <p className="muted small">{msg}</p>}
      <Button onClick={save}>Save autopilot settings</Button>
    </div>
  )
}

function StaffForm({ initialId, source, onSaved }) {
  const [clientId, setClientId] = useState(initialId)
  const [secret, setSecret] = useState('')
  const [err, setErr] = useState('')
  const [done, setDone] = useState('')
  const submit = async (e) => {
    e.preventDefault()
    try {
      await api('gmail/app-config/', { client_id: clientId, client_secret: secret })
      setSecret('')
      setDone('Saved. Google sign-in and Connect Gmail are now available.')
      onSaved()
    } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit}>
      <label>OAuth Client ID<input value={clientId} onChange={(e) => setClientId(e.target.value)} required placeholder="…apps.googleusercontent.com" /></label>
      <label>OAuth Client Secret<input type="password" value={secret} onChange={(e) => setSecret(e.target.value)}
        placeholder={source === 'database' ? 'Leave blank to keep saved secret' : ''} autoComplete="new-password" /></label>
      <p className="muted small">Encrypted at rest, never shown again. Current source: {source || 'not configured'}.</p>
      {err && <p className="err">{err}</p>}
      {done && <p className="ok-msg">{done}</p>}
      <Button type="submit">Save app credentials</Button>
    </form>
  )
}
