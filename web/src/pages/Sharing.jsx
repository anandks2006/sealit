import { useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, item, list, useFetch } from '../ui.jsx'

const SECTIONS = [
  ['identity', 'Product identity'], ['image', 'Product image'], ['identifiers', 'Identifiers'],
  ['acquisition', 'Acquisition'], ['purchase', 'Purchase details'], ['documents', 'Documents'],
  ['warranty', 'Warranty details'], ['service', 'Service history'], ['ownership', 'Ownership history'],
]

const checks = (state, set) => SECTIONS.map(([k, label]) => (
  <label key={k} className="check">
    <input type="checkbox" checked={!!state[k]} onChange={(e) => set({ ...state, [k]: e.target.checked })} /> {label}
  </label>
))
const chosen = (state) => SECTIONS.filter(([k]) => state[k]).map(([k]) => k)
const allOn = () => Object.fromEntries(SECTIONS.map(([k]) => [k, k === 'identity']))

export default function Sharing() {
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`sharing/?r=${rev}`)
  const [linkUrl, setLinkUrl] = useState('')
  const refresh = () => setRev((r) => r + 1)
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <h1>Shared passports</h1>
      <p className="muted">Sharing shows only the sections and files you select — never your whole account. Revoke any time; access stops immediately.</p>
      {linkUrl && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
          <h3>Your new share link (shown once)</h3>
          <input readOnly value={linkUrl} onClick={(e) => e.target.select()} />
          <p className="muted small">Copy it now — only its hash is stored, so the full link can't be shown again.</p>
        </Glass>
      )}
      <div className="two">
        <Glass style={{ padding: '1rem' }}>
          <h3>Create a share link</h3>
          <LinkForm products={data.products} documents={data.documents} onCreated={(url) => { setLinkUrl(url); refresh() }} />
        </Glass>
        <Glass style={{ padding: '1rem' }}>
          <h3>Share with a Sealit user</h3>
          <UserForm products={data.products} onCreated={refresh} />
        </Glass>
      </div>

      <h2>Your share links</h2>
      {data.links.length === 0 && <p className="muted">No links yet.</p>}
      <div className="stack">
        {data.links.map((l) => (
          <Glass key={l.id} variants={item}>
            <div className="row simple">
              <div><b>{l.product}</b><small>{l.accessible ? 'Active' : l.status}{l.expires_at ? ` · expires ${l.expires_at}` : ''} · {l.view_count}{l.max_views ? ` / ${l.max_views}` : ''} views{l.has_password ? ' · password' : ''}</small></div>
              {l.accessible && <Button variant="ghost" onClick={async () => { await api(`sharing/links/${l.id}/revoke/`, {}); refresh() }}>Revoke</Button>}
            </div>
          </Glass>
        ))}
      </div>

      <h2>Shared with people</h2>
      {data.shares.length === 0 && <p className="muted">Nothing shared with registered users yet.</p>}
      <div className="stack">
        {data.shares.map((s) => (
          <Glass key={s.id} variants={item}>
            <div className="row simple">
              <div><b>{s.product}</b><small>→ {s.recipient_email} · {s.status}</small></div>
              {s.status === 'ACTIVE' && <Button variant="ghost" onClick={async () => { await api(`sharing/shares/${s.id}/revoke/`, {}); refresh() }}>Revoke</Button>}
            </div>
          </Glass>
        ))}
      </div>

      <h2>Shared with you</h2>
      {data.received.length === 0 && <p className="muted">Nobody has shared a passport with you yet.</p>}
      <div className="stack">
        {data.received.map((s) => (
          <Glass key={s.id} variants={item} className="card-link">
            <Link to={`/shared/${s.id}`} className="row simple">
              <div><b>{s.product}</b><small>from {s.from_email}</small></div>
            </Link>
          </Glass>
        ))}
      </div>
    </>
  )
}

function LinkForm({ products, documents, onCreated }) {
  const [f, setF] = useState({ product_id: '', password: '', expires_in_days: '', max_views: '' })
  const [sections, setSections] = useState(allOn())
  const [docs, setDocs] = useState({})
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try {
      const created = await api('sharing/links/', { ...f, product_id: Number(f.product_id), sections: chosen(sections),
        document_ids: Object.keys(docs).filter((k) => docs[k]).map(Number),
        expires_in_days: f.expires_in_days ? Number(f.expires_in_days) : null,
        max_views: f.max_views ? Number(f.max_views) : null })
      onCreated(created.url)
    } catch (x) { setErr(x.message) }
  }
  const visibleDocs = documents.filter((d) => !f.product_id || d.product_ids.includes(Number(f.product_id)))
  return (
    <form onSubmit={submit}>
      <label>Product<select required value={f.product_id} onChange={set('product_id')}>
        <option value="">Choose a product…</option>
        {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      {checks(sections, setSections)}
      {visibleDocs.length > 0 && <><h3>Documents (opt-in, per file)</h3>
        {visibleDocs.map((d) => (
          <label key={d.id} className="check"><input type="checkbox" checked={!!docs[d.id]} onChange={(e) => setDocs({ ...docs, [d.id]: e.target.checked })} /> {d.name}</label>
        ))}</>}
      <label>Link password (optional)<input type="password" value={f.password} onChange={set('password')} /></label>
      <div className="two">
        <label>Expires after (days)<input type="number" min="1" value={f.expires_in_days} onChange={set('expires_in_days')} /></label>
        <label>Max views<input type="number" min="1" value={f.max_views} onChange={set('max_views')} /></label>
      </div>
      {err && <p className="err">{err}</p>}
      <Button type="submit">Create link</Button>
    </form>
  )
}

function UserForm({ products, onCreated }) {
  const [f, setF] = useState({ product_id: '', recipient_email: '' })
  const [sections, setSections] = useState(allOn())
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try { await api('sharing/shares/', { ...f, product_id: Number(f.product_id), sections: chosen(sections) }); onCreated() }
    catch (x) { setErr(x.message) }
  }
  return (
    <form onSubmit={submit}>
      <label>Product<select required value={f.product_id} onChange={set('product_id')}>
        <option value="">Choose a product…</option>
        {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      <label>Recipient's Sealit email<input type="email" required value={f.recipient_email} onChange={set('recipient_email')} /></label>
      {checks(sections, setSections)}
      {err && <p className="err">{err}</p>}
      <Button type="submit">Share passport</Button>
    </form>
  )
}
