import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, Meter, Pill, item, list, useFetch } from '../ui.jsx'

export function Products() {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`products/?q=${encodeURIComponent(q)}&r=${rev}`)
  return (
    <>
      <div className="head row-between">
        <h1>Products</h1>
        <Button onClick={() => setOpen((o) => !o)}>{open ? 'Close' : 'Add product'}</Button>
      </div>
      <AnimatePresence initial={false}>
        {open && <AddForm onDone={() => { setOpen(false); setRev((r) => r + 1) }} />}
      </AnimatePresence>
      <input className="search" type="search" placeholder="Search name, brand or model" value={q} onChange={(e) => setQ(e.target.value)} />
      {error && <p className="err">{error.message}</p>}
      {!data && !error && <div className="skeleton" />}
      {data && data.results.length === 0 && <p className="muted">{q ? 'No matches.' : 'No products yet.'}</p>}
      {data && (
        <motion.div key={q + rev} variants={list} initial="hidden" animate="show" className="stack">
          {data.results.map((p) => (
            <Glass key={p.id} variants={item} className="card-link">
              <Link to={`/products/${p.id}`} className="row simple">
                <span className="avatar">{p.name[0]}</span>
                <div><b>{p.name}</b><small>{[p.brand, p.model].filter(Boolean).join(' · ') || p.category || 'Product'}</small></div>
                {p.warranty ? <Meter meter={p.warranty.meter} /> : <span className="muted small">No warranty recorded</span>}
              </Link>
            </Glass>
          ))}
        </motion.div>
      )}
    </>
  )
}

function AddForm({ onDone }) {
  const [f, setF] = useState({ name: '', brand: '', model: '' })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const go = async (e) => {
    e.preventDefault(); setBusy(true); setErr('')
    try { await api('products/', f); onDone() } catch (x) { setErr(x.message); setBusy(false) }
  }
  return (
    <motion.form onSubmit={go} className="addform glass" initial={{ height: 0, opacity: 0 }} animate={{ height: 'auto', opacity: 1 }}
      exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }} style={{ overflow: 'hidden' }}>
      <div className="fields">
        <label>Name<input required autoFocus value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label>Brand<input value={f.brand} onChange={(e) => setF({ ...f, brand: e.target.value })} /></label>
        <label>Model<input value={f.model} onChange={(e) => setF({ ...f, model: e.target.value })} /></label>
      </div>
      {err && <p className="err" role="alert">{err}</p>}
      <Button type="submit" loading={busy}>Save product</Button>
    </motion.form>
  )
}

export function ProductDetail() {
  const { id } = useParams()
  const nav = useNavigate()
  const { data, error } = useFetch(`products/${id}/`)
  if (error) return <p className="err">{error.message} <Link to="/products">Back</Link></p>
  if (!data) return <div className="skeleton" />
  return (
    <motion.div variants={list} initial="hidden" animate="show">
      <motion.button variants={item} className="back" onClick={() => nav(-1)}>← Back</motion.button>
      <motion.header variants={item} className="head hero">
        <span className="avatar xl">{data.name[0]}</span>
        <div><h1>{data.name}</h1><p className="muted">{[data.brand, data.model, data.category].filter(Boolean).join(' · ')}</p></div>
      </motion.header>
      <div className="two">
        <Glass variants={item}>
          <h2>Coverage</h2>
          {data.warranties.length === 0 && <p className="muted">No warranty recorded.</p>}
          {data.warranties.map((w) => (
            <div key={w.id} className="row has-pill"><div><b>{w.provider}</b><small>{w.end_date ? `until ${w.end_date}` : 'End date unknown'}</small></div><Pill w={w} /><Meter meter={w.meter} /></div>
          ))}
        </Glass>
        <Glass variants={item}>
          <h2>Details</h2>
          {data.identifiers.map((i) => <div key={i.value} className="kv"><span>{i.type}</span><b>{i.value}</b></div>)}
          {data.acquired && <div className="kv"><span>Acquired</span><b>{data.acquired}</b></div>}
          {data.missing.map((m) => <p key={m} className="hint">△ {m}</p>)}
          <a className="classic" href={`/products/${data.id}/`}>Edit in classic view →</a>
        </Glass>
      </div>
    </motion.div>
  )
}
