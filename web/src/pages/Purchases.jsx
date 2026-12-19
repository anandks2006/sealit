import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, item, list, useFetch } from '../ui.jsx'

export function Purchases() {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`purchases/?q=${encodeURIComponent(q)}&r=${rev}`)
  return (
    <>
      <div className="head row-between">
        <h1>Purchases</h1>
        <span>
          <Link className="btn ghost" to="/statements"><span className="btn-in">Import statement</span></Link>{' '}
          <Button onClick={() => setOpen((o) => !o)}>{open ? 'Close' : 'Add purchase'}</Button>
        </span>
      </div>
      {open && <PurchaseForm onDone={() => { setOpen(false); setRev((r) => r + 1) }} />}
      <input className="search" type="search" placeholder="Retailer, invoice or order number" value={q} onChange={(e) => setQ(e.target.value)} />
      {error && <p className="err">{error.message}</p>}
      {!data && !error && <div className="skeleton" />}
      {data && data.results.length === 0 && (q ? <p className="muted">No matches.</p> : (
        <div><p className="muted">No purchases yet — record one and link its items to products.</p>
          <Button onClick={() => setOpen(true)}>Add your first purchase</Button></div>
      ))}
      {data && (
        <motion.div key={q + rev} variants={list} initial="hidden" animate="show" className="stack">
          {data.results.map((p) => (
            <Glass key={p.id} variants={item} className="card-link">
              <Link to={`/purchases/${p.id}`} className="row simple">
                <div><b>{p.retailer || 'Purchase'}</b>
                  <small>{[p.invoice && `Invoice ${p.invoice}`, p.order && `Order ${p.order}`, p.date].filter(Boolean).join(' · ') || 'No date recorded'}</small></div>
                <span className="muted">{p.total ? `${p.currency} ${p.total}` : ''}</span>
              </Link>
            </Glass>
          ))}
        </motion.div>
      )}
    </>
  )
}

function PurchaseForm({ onDone }) {
  const nav = useNavigate()
  const { data: productsData } = useFetch('products/')
  const [f, setF] = useState({ retailer_name: '', invoice_number: '', order_number: '', purchase_date: '', currency: 'USD', total: '', payment_method: '', return_days: '' })
  const [items, setItems] = useState([{ description: '', quantity: 1, unit_price: '', product_id: '' }])
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const setItem = (i, k) => (e) => setItems(items.map((it, j) => (j === i ? { ...it, [k]: e.target.value } : it)))
  const submit = async (e) => {
    e.preventDefault()
    try {
      const created = await api('purchases/', { ...f, items: items.filter((i) => i.description.trim()).map((i) => ({ ...i, quantity: Number(i.quantity) || 1, product_id: i.product_id || null })) })
      nav(`/purchases/${created.id}`)
      onDone && onDone()
    } catch (x) { setErr(x.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <form onSubmit={submit}>
        <div className="two">
          <label>Retailer<input value={f.retailer_name} onChange={set('retailer_name')} /></label>
          <label>Purchase date<input type="date" value={f.purchase_date} onChange={set('purchase_date')} /></label>
        </div>
        <div className="two">
          <label>Invoice number<input value={f.invoice_number} onChange={set('invoice_number')} /></label>
          <label>Order number<input value={f.order_number} onChange={set('order_number')} /></label>
        </div>
        <div className="two">
          <label>Total paid<input inputMode="decimal" value={f.total} onChange={set('total')} placeholder="0.00" /></label>
          <label>Currency<input value={f.currency} maxLength={3} onChange={set('currency')} /></label>
        </div>
        <label>Return window (days)<input type="number" min="1" max="365" value={f.return_days} onChange={set('return_days')} placeholder="e.g. 30" /></label>
        <h3>Items</h3>
        {items.map((it, i) => (
          <div key={i} className="two">
            <label>Description<input value={it.description} onChange={setItem(i, 'description')} required={i === 0} /></label>
            <label>Linked product (optional)
              <select value={it.product_id} onChange={setItem(i, 'product_id')}>
                <option value="">Not registered yet</option>
                {(productsData?.results || []).map((p) => <option key={p.id} value={p.id}>{p.brand ? `${p.brand} ` : ''}{p.name}</option>)}
              </select>
            </label>
          </div>
        ))}
        <button type="button" className="classic" onClick={() => setItems([...items, { description: '', quantity: 1, unit_price: '', product_id: '' }])}>+ Add another item</button>
        {err && <p className="err">{err}</p>}
        <div style={{ marginTop: '.8rem' }}><Button type="submit">Save purchase</Button></div>
      </form>
    </Glass>
  )
}

export function PurchaseDetail() {
  const { id } = useParams()
  const { data, error } = useFetch(`purchases/${id}/`)
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <Link className="back" to="/purchases">← Purchases</Link>
      <h1>{data.retailer || 'Purchase'}</h1>
      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <dl className="kv">
          <dt>Invoice</dt><dd>{data.invoice || '—'}</dd>
          <dt>Order</dt><dd>{data.order || '—'}</dd>
          <dt>Date</dt><dd>{data.date || 'Not recorded'}</dd>
          <dt>Total</dt><dd>{data.total ? `${data.currency} ${data.total}` : 'Not recorded'}</dd>
          {data.return_by && <><dt>Return by</dt><dd>{data.return_by}</dd></>}
          {data.payment_method && <><dt>Payment</dt><dd>{data.payment_method}</dd></>}
        </dl>
        {data.notes && <p className="muted">{data.notes}</p>}
      </Glass>
      <h2>Items</h2>
      <div className="stack">
        {data.items.map((i) => (
          <Glass key={i.id}>
            <div className="row simple">
              <div><b>{i.description}</b><small>×{i.quantity}{i.unit_price ? ` · ${i.unit_price} each` : ''}</small></div>
              {i.product_id ? <Link to={`/products/${i.product_id}`}>{i.product_name}</Link> : <span className="muted small">not yet a product</span>}
            </div>
          </Glass>
        ))}
      </div>
    </>
  )
}
