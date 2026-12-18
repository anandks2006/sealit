import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Glass } from '../ui.jsx'

export default function Search() {
  const [q, setQ] = useState('')
  const [rows, setRows] = useState(null)
  useEffect(() => {
    if (q.trim().length < 2) { setRows(null); return }
    const t = setTimeout(() => api(`search/?q=${encodeURIComponent(q.trim())}`).then((d) => setRows(d.results)).catch(() => setRows([])), 200)
    return () => clearTimeout(t)
  }, [q])
  return (
    <>
      <div className="head"><h1>Search</h1></div>
      <input className="search" type="search" autoFocus placeholder="Product, serial, retailer, invoice, warranty reference, repair…" value={q} onChange={(e) => setQ(e.target.value)} />
      {rows && rows.length === 0 && <p className="muted">No matches.</p>}
      <div className="stack">
        {(rows || []).map((r) => (
          <Glass key={r.kind + r.id} className="card-link">
            <Link to={r.to} className="row simple"><div><b>{r.title}</b><small>{r.sub}</small></div><span className="muted">{r.kind}</span></Link>
          </Glass>
        ))}
      </div>
    </>
  )
}
