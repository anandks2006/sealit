import { useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, item, list, useFetch } from '../ui.jsx'

const TYPES = ['REPAIR', 'MAINTENANCE', 'INSPECTION', 'REPLACEMENT', 'CLEANING', 'SOFTWARE', 'WARRANTY_REPAIR', 'OTHER']

export default function Service() {
  const [open, setOpen] = useState(false)
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`service/?r=${rev}`)
  return (
    <>
      <div className="head row-between">
        <h1>Service history</h1>
        <Button onClick={() => setOpen((o) => !o)}>{open ? 'Close' : 'Add record'}</Button>
      </div>
      {open && <ServiceForm onDone={() => { setOpen(false); setRev((r) => r + 1) }} />}
      {error && <p className="err">{error.message}</p>}
      {!data && !error && <div className="skeleton" />}
      {data && data.results.length === 0 && <p className="muted">No repairs or maintenance recorded yet.</p>}
      {data && (
        <motion.div key={rev} variants={list} initial="hidden" animate="show" className="stack">
          {data.results.map((s) => (
            <Glass key={s.id} variants={item}>
              <div className="row simple">
                <div><b>{s.type_label}</b> · <Link to={`/products/${s.product_id}`}>{s.product}</Link>
                  <small>{s.date}{s.provider ? ` · ${s.provider}` : ''}{s.work ? ` — ${s.work}` : ''}</small></div>
                {s.cost && <span className="muted">{s.currency} {s.cost}</span>}
              </div>
            </Glass>
          ))}
        </motion.div>
      )}
    </>
  )
}

function ServiceForm({ onDone }) {
  const { data: productsData } = useFetch('products/')
  const [f, setF] = useState({ product_id: '', service_type: 'REPAIR', service_date: new Date().toISOString().slice(0, 10), provider: '', work_performed: '', cost: '', currency: 'USD' })
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try { await api('service/', f); onDone() } catch (x) { setErr(x.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <form onSubmit={submit}>
        <label>Product
          <select required value={f.product_id} onChange={set('product_id')}>
            <option value="">Choose a product…</option>
            {(productsData?.results || []).map((p) => <option key={p.id} value={p.id}>{p.brand ? `${p.brand} ` : ''}{p.name}</option>)}
          </select>
        </label>
        <div className="two">
          <label>Service type<select value={f.service_type} onChange={set('service_type')}>{TYPES.map((t) => <option key={t} value={t}>{t.replace('_', ' ').toLowerCase()}</option>)}</select></label>
          <label>Service date<input type="date" required value={f.service_date} onChange={set('service_date')} /></label>
        </div>
        <label>Provider<input value={f.provider} onChange={set('provider')} placeholder="Workshop / centre name" /></label>
        <label>Work performed<textarea className="paste" value={f.work_performed} onChange={set('work_performed')} /></label>
        <div className="two">
          <label>Cost<input inputMode="decimal" value={f.cost} onChange={set('cost')} /></label>
          <label>Currency<input value={f.currency} maxLength={3} onChange={set('currency')} /></label>
        </div>
        {err && <p className="err">{err}</p>}
        <Button type="submit">Save service record</Button>
      </form>
    </Glass>
  )
}
