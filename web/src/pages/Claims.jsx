import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { Button, Glass, useFetch } from '../ui.jsx'

const STATUSES = [['SUBMITTED', 'Submitted'], ['IN_PROGRESS', 'In progress'], ['RESOLVED', 'Resolved'], ['REJECTED', 'Rejected']]
const when = (d) => new Date(d).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })

export function ClaimsList({ rev }) {
  const { data } = useFetch(`claims/?r=${rev}`)
  if (!data || data.results.length === 0) return null
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <h2>Claims</h2>
      {data.results.map((c) => (
        <Link key={c.id} to={`/claims/${c.id}`} className="row simple">
          <div><b>{c.product}</b><small>{c.provider || 'Provider'}{c.reference ? ` · ${c.reference}` : ''} · {c.open ? `open ${c.days_open} days` : c.status_label}</small></div>
          <span className="pill">{c.status_label}</span>
        </Link>
      ))}
    </Glass>
  )
}

export function StartClaim({ warranty, onDone }) {
  const nav = useNavigate()
  const [f, setF] = useState({ description: '', claim_reference: '' })
  const [err, setErr] = useState('')
  const submit = async (e) => {
    e.preventDefault(); setErr('')
    try { const c = await api('claims/', { ...f, warranty_id: warranty.id }); onDone?.(); nav(`/claims/${c.id}`) } catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit}>
      <label>What went wrong?<textarea required rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label>
      <label>Provider&apos;s reference (if they gave one)<input value={f.claim_reference} onChange={(e) => setF({ ...f, claim_reference: e.target.value })} /></label>
      {err && <p className="err" role="alert">{err}</p>}
      <Button type="submit">Start claim</Button>
    </form>
  )
}

export function ClaimPage() {
  const { id } = useParams()
  const nav = useNavigate()
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`claims/${id}/?r=${rev}`)
  const [f, setF] = useState({ status: '', note: '', resolution: '', follow_up_on: '' })
  const [err, setErr] = useState('')
  if (error) return <p className="err">{error.message} <Link to="/warranties">Back</Link></p>
  if (!data) return <div className="skeleton" />
  const save = async (e) => {
    e.preventDefault(); setErr('')
    try {
      await api(`claims/${id}/update/`, { ...f, follow_up_on: f.follow_up_on || undefined, resolution: f.resolution || undefined })
      setF({ status: '', note: '', resolution: '', follow_up_on: '' }); setRev((r) => r + 1)
    } catch (x) { setErr(x.message) }
  }
  return (
    <>
      <button className="back" onClick={() => nav(-1)}>← Back</button>
      <div className="head"><h1>{data.product}</h1>
        <p className="muted">{data.provider || 'Warranty provider'} · {data.status_label}{data.open ? ` · open ${data.days_open} days` : ''}{data.reference ? ` · ref ${data.reference}` : ''}</p></div>
      {data.open && data.follow_up_on && <p className="hint">Next follow-up: {data.follow_up_on}. Sealit will remind you then.</p>}
      {data.claim_contact && <p className="muted small">Claim contact: {data.claim_contact}</p>}
      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h2>Timeline</h2>
        {data.updates.map((u) => (
          <div key={u.id} className="kv"><span>{when(u.at)}</span><b>{u.status_label ? `${u.status_label}. ` : ''}{u.note}</b></div>
        ))}
        {data.resolution && <p className="hint">Resolution: {data.resolution}</p>}
      </Glass>
      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h2>Log an update</h2>
        <form onSubmit={save}>
          <label>Status<select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
            <option value="">No change</option>{STATUSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          <label>What happened?<textarea rows={3} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder="e.g. Called them, they asked for the serial number" /></label>
          {(f.status === 'RESOLVED' || f.status === 'REJECTED') && <label>Outcome<input value={f.resolution} onChange={(e) => setF({ ...f, resolution: e.target.value })} placeholder="e.g. Replacement unit" /></label>}
          {data.open && !['RESOLVED', 'REJECTED'].includes(f.status) && <label>Chase again on<input type="date" value={f.follow_up_on} onChange={(e) => setF({ ...f, follow_up_on: e.target.value })} /></label>}
          {err && <p className="err" role="alert">{err}</p>}
          <Button type="submit">Save update</Button>
        </form>
      </Glass>
      <a className="btn primary" href={`/api/products/${data.product_id}/claim-kit.pdf?${new URLSearchParams({ warranty_id: data.warranty_id, claim_id: data.id, issue: data.description })}`}>
        <span className="btn-in">Download claim kit (PDF)</span></a>
    </>
  )
}
