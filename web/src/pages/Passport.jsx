import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api.js'
import { Button, Glass, Meter, Pill, useFetch } from '../ui.jsx'

const SECTIONS = [
  ['identity', 'Product identity'], ['image', 'Product image'], ['identifiers', 'Identifiers'],
  ['acquisition', 'Acquisition'], ['purchase', 'Purchase details'], ['documents', 'Documents'],
  ['warranty', 'Warranty'], ['service', 'Service history'], ['ownership', 'Ownership history'],
]

export function PassportView({ data, fileHref, imageSrc }) {
  const p = data.product || {}
  return (
    <>
      <p className="muted small">Sealit passport · generated {data.generated_at}. Missing means “not recorded”, not “doesn't exist”. User-entered or document-extracted info is not independently verified by Sealit.</p>
      {data.product && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
          <h2>{p.name}</h2>
          {(imageSrc || p.photo_url) && <img src={imageSrc || p.photo_url} alt="" style={{ maxWidth: 320, borderRadius: 10 }} />}
          <dl className="kv">
            <dt>Brand / model</dt><dd>{p.brand} {p.model}</dd>
            <dt>Manufacturer</dt><dd>{p.manufacturer || 'Not recorded'}</dd>
            <dt>Model number</dt><dd>{p.model_number || 'Not recorded'}</dd>
            <dt>Category</dt><dd>{p.category || 'Not recorded'}</dd>
            <dt>Status</dt><dd>{p.status}</dd>
          </dl>
          {p.description && <p>{p.description}</p>}
        </Glass>
      )}
      {data.identifiers && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Identifiers</h3>
          {data.identifiers.length ? <ul>{data.identifiers.map((i, ix) => <li key={ix}>{i.type}: <b>{i.value}</b></li>)}</ul> : <p className="muted">None recorded</p>}
        </Glass>
      )}
      {data.acquisition && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Acquisition</h3>
          <dl className="kv"><dt>Method</dt><dd>{data.acquisition.method}</dd><dt>Date</dt><dd>{data.acquisition.date || 'Not recorded'}</dd>
          <dt>Current owner (as recorded)</dt><dd>{data.acquisition.current_owner}</dd></dl>
        </Glass>
      )}
      {data.purchases && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Purchase details</h3>
          {data.purchases.length ? data.purchases.map((pur) => (
            <p key={pur.id}>{pur.retailer || 'Purchase'}{pur.invoice ? ` · invoice ${pur.invoice}` : ''}{pur.date ? ` · ${pur.date}` : ''}{pur.total ? ` · ${pur.currency} ${pur.total}` : ''}</p>
          )) : <p className="muted">No purchase recorded</p>}
        </Glass>
      )}
      {data.documents && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Documents</h3>
          {data.documents.length ? data.documents.map((d) => (
            <div key={d.id}><b>{d.type}</b> — {d.title}
              <ul>{d.files.map((f) => <li key={f.id}><a href={fileHref(d.id, f.id)}>{f.name}</a></li>)}</ul>
            </div>
          )) : <p className="muted">None recorded</p>}
        </Glass>
      )}
      {data.warranties && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Warranty & coverage</h3>
          {data.warranties.length ? data.warranties.map((w) => (
            <div key={w.id} className="row simple"><div><b>{w.provider}</b><small>ends {w.end_date || 'unknown'}</small></div><Meter meter={w.meter} /></div>
          )) : <p className="muted">None recorded</p>}
        </Glass>
      )}
      {data.service && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Service history</h3>
          {data.service.length ? data.service.map((s) => <p key={s.id}>{s.date} · {s.type} — {s.provider} {s.work}</p>) : <p className="muted">None recorded</p>}
        </Glass>
      )}
      {data.ownership && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}><h3>Ownership history</h3>
          {data.ownership.length ? data.ownership.map((e) => (
            <p key={e.id}>{e.date} · {e.type_label} → {e.new_owner || '—'} <span className="muted small">({e.confirmation})</span></p>
          )) : <p className="muted">None recorded</p>}
        </Glass>
      )}
    </>
  )
}

export default function PassportPage() {
  const { id } = useParams()
  const { data, error } = useFetch(`products/${id}/passport/`)
  const [sections, setSections] = useState(Object.fromEntries(SECTIONS.map(([k]) => [k, true])))
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  const chosen = SECTIONS.filter(([k]) => sections[k]).map(([k]) => k).join(',')
  return (
    <>
      <Link className="back" to={`/products/${id}`}>← Product</Link>
      <h1>Product passport</h1>
      <PassportView data={data} fileHref={(eid, fid) => `/api/evidence/${eid}/files/${fid}/`} />
      <Glass style={{ padding: '1rem' }}>
        <h3>Export PDF</h3>
        <p className="muted small">Choose sections — generated locally, unselected information stays out.</p>
        {SECTIONS.map(([k, label]) => (
          <label key={k} className="check"><input type="checkbox" checked={!!sections[k]} onChange={(e) => setSections({ ...sections, [k]: e.target.checked })} /> {label}</label>
        ))}
        <div style={{ marginTop: '.8rem' }}>
          <a className="btn primary" href={`/api/products/${id}/passport.pdf?sections=${chosen}`}><span className="btn-in">Download PDF</span></a>
        </div>
      </Glass>
    </>
  )
}

export function PublicPassport() {
  const { token } = useParams()
  const [password, setPassword] = useState('')
  const [unlocked, setUnlocked] = useState(false)
  const [err, setErr] = useState('')
  const { data, error } = useFetch(unlocked || true ? `public/passports/${token}/` : null)
  const needsPassword = data && data.password_required
  const unlock = async (e) => {
    e.preventDefault()
    try { await api(`public/passports/${token}/unlock/`, { password }); setUnlocked(true) }
    catch (x) { setErr(x.message) }
  }
  if (needsPassword) {
    return (
      <div className="center"><Glass className="login">
        <h1 className="grad">Protected passport</h1>
        <p className="muted">The owner set a password on this link.</p>
        <form onSubmit={unlock}>
          <label>Link password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
          {err && <p className="err">{err}</p>}
          <Button type="submit">View passport</Button>
        </form>
      </Glass></div>
    )
  }
  if (error) return <div className="center"><Glass className="login"><h1 className="grad">Link unavailable</h1><p className="muted">{error.message}</p></Glass></div>
  if (!data || data.password_required) return <div className="boot"><i className="spin big" /></div>
  return (
    <div style={{ maxWidth: 860, margin: '0 auto', padding: '1rem' }}>
      <h1 className="grad">Shared passport</h1>
      <p className="muted small">Selected information the owner chose to share. This does not give access to the owner's account.</p>
      <PassportView data={data} fileHref={(_eid, fid) => `/api/public/passports/${token}/files/${fid}/`}
        imageSrc={`/api/public/passports/${token}/image/`} />
    </div>
  )
}

export function ReceivedPassport() {
  const { id } = useParams()
  const { data, error } = useFetch(`sharing/received/${id}/`)
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <Link className="back" to="/sharing">← Shared passports</Link>
      <h1>Shared passport</h1>
      <PassportView data={data} fileHref={(_eid, fid) => `/api/evidence/${_eid}/files/${fid}/`} />
    </>
  )
}
