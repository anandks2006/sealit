import { useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, item, list, useFetch } from '../ui.jsx'

const TYPES = ['INITIAL_ACQUISITION', 'PURCHASE', 'GIFT', 'INHERITANCE', 'TRANSFER', 'RESALE', 'DONATION', 'DISPOSAL', 'OTHER']

export default function Ownership() {
  const [rev, setRev] = useState(0)
  const [open, setOpen] = useState(false)
  const { data, error } = useFetch(`ownership/?r=${rev}`)
  const respond = async (id, action) => {
    try { await api(`ownership/transfers/${id}/${action}/`, {}); setRev((r) => r + 1) } catch (e) { alert(e.message) }
  }
  if (error) return <p className="err">{error.message}</p>
  return (
    <>
      <div className="head row-between">
        <h1>Ownership history</h1>
        <Button onClick={() => setOpen((o) => !o)}>{open ? 'Close' : 'Record event'}</Button>
      </div>
      <p className="muted">Gifts, inheritance and transfers — appended chronologically, never overwritten. Previous owners don't need a Sealit account.</p>
      {!data && <div className="skeleton" />}
      {data && data.pending_received.length > 0 && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
          <h3>Transfers waiting for you</h3>
          {data.pending_received.map((e) => (
            <div key={e.id} className="row simple">
              <div><b>{e.product}</b><small>{e.date} · {e.type_label} · from {e.previous}</small></div>
              <span>
                <Button onClick={() => respond(e.id, 'accept')}>Accept</Button>{' '}
                <Button variant="ghost" onClick={() => respond(e.id, 'reject')}>Reject</Button>
              </span>
            </div>
          ))}
          <p className="muted small">Accepting makes you the owner of that product record, with its full history.</p>
        </Glass>
      )}
      {data && data.pending_sent.length > 0 && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
          <h3>Transfers you sent</h3>
          {data.pending_sent.map((e) => (
            <div key={e.id} className="row simple">
              <div><b>{e.product}</b><small>to {e.new_owner} · still yours until accepted</small></div>
              <Button variant="ghost" onClick={() => respond(e.id, 'cancel')}>Cancel</Button>
            </div>
          ))}
        </Glass>
      )}
      {open && data && <OwnershipForm products={data.products} onDone={() => { setOpen(false); setRev((r) => r + 1) }} />}
      {data && data.events.length === 0 && <p className="muted">No ownership events recorded yet.</p>}
      {data && (
        <motion.div key={rev} variants={list} initial="hidden" animate="show" className="stack">
          {data.events.map((e) => (
            <Glass key={e.id} variants={item}>
              <div className="row simple">
                <div><b>{e.type_label}</b> · <Link to={`/products/${e.product_id}`}>{e.product}</Link>
                  <small>{e.date} · {e.previous || '—'} → {e.new_owner || '—'} · {e.confirmation}</small></div>
                {e.transfer_status !== 'NONE' && <span className="pill info">{e.transfer_status}</span>}
              </div>
            </Glass>
          ))}
        </motion.div>
      )}
    </>
  )
}

function OwnershipForm({ products, onDone }) {
  const [f, setF] = useState({ product_id: '', event_type: 'GIFT', event_date: new Date().toISOString().slice(0, 10), previous_owner_description: '', new_owner_description: '', description: '', transfer_product: false, transfer_recipient_email: '' })
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try { await api('ownership/', f); onDone() } catch (x) { setErr(x.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <form onSubmit={submit}>
        <label>Product
          <select required value={f.product_id} onChange={set('product_id')}>
            <option value="">Choose a product…</option>
            {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <div className="two">
          <label>Event type<select value={f.event_type} onChange={set('event_type')}>{TYPES.map((t) => <option key={t} value={t}>{t.replace('_', ' ').toLowerCase()}</option>)}</select></label>
          <label>Event date<input type="date" required value={f.event_date} onChange={set('event_date')} /></label>
        </div>
        <div className="two">
          <label>Previous owner (as recorded)<input value={f.previous_owner_description} onChange={set('previous_owner_description')} /></label>
          <label>New owner (as recorded)<input value={f.new_owner_description} onChange={set('new_owner_description')} /></label>
        </div>
        <label>Description<textarea className="paste" value={f.description} onChange={set('description')} /></label>
        <label className="check"><input type="checkbox" checked={f.transfer_product} onChange={set('transfer_product')} /> Also transfer this product in Sealit to another registered user (they must accept)</label>
        {f.transfer_product && (
          <label>Recipient's Sealit email<input type="email" value={f.transfer_recipient_email} onChange={set('transfer_recipient_email')} required /></label>
        )}
        {err && <p className="err">{err}</p>}
        <Button type="submit">Record event</Button>
      </form>
    </Glass>
  )
}
