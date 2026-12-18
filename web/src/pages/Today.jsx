import { Link } from 'react-router-dom'
import { Button } from '../ui.jsx'
import { motion } from 'motion/react'
import { Counter, Glass, Meter, Pill, item, list, useFetch } from '../ui.jsx'

export default function Today({ user }) {
  const { data, error } = useFetch('today/')
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  const c = data.counts
  const stats = [['Products', c.products], ['Under warranty', c.covered], ['Ending soon', c.expiring], ['To review', c.review]]
  return (
    <motion.div variants={list} initial="hidden" animate="show">
      <motion.header variants={item} className="head">
        <h1>Hello, <span className="grad">{user.name}</span></h1>
        <div><Link to="/evidence/new"><Button>Scan a receipt</Button></Link></div>
        <p className="muted">{new Date(data.date).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })}</p>
      </motion.header>
      <motion.div variants={list} className="stats">
        {stats.map(([l, v]) => (
          <Glass key={l} variants={item} className="stat"><b><Counter value={v} /></b><span>{l}</span></Glass>
        ))}
      </motion.div>
      <div className="two">
        <Glass variants={item}>
          <h2>Coverage ending soonest</h2>
          {data.soonest.length === 0 && <p className="muted">No live warranties yet.</p>}
          {data.soonest.map((w) => (
            <Link key={w.id} to={`/products/${w.product_id}`} className="row">
              <div><b>{w.product}</b><small>{w.provider}</small></div><Meter meter={w.meter} />
            </Link>
          ))}
        </Glass>
        {data.claims?.length > 0 && (
          <Glass variants={item}>
            <h2>Open claims</h2>
            {data.claims.map((c) => (
              <Link key={c.id} to={`/claims/${c.id}`} className="row simple">
                <div><b>{c.product}</b><small>{c.status} · open {c.days_open} days{c.follow_up_on ? ` · chase ${c.follow_up_on}` : ''}</small></div>
              </Link>
            ))}
          </Glass>
        )}
        {data.maintenance?.length > 0 && (
          <Glass variants={item}>
            <h2>Maintenance due</h2>
            {data.maintenance.map((m) => (
              <Link key={m.id} to={`/products/${m.product_id}`} className="row simple">
                <div><b>{m.title}</b><small>{m.product}</small></div>
                <span className="pill">{m.days < 0 ? 'overdue' : m.days === 0 ? 'today' : `${m.days}d`}</span>
              </Link>
            ))}
          </Glass>
        )}
        {data.returns?.length > 0 && (
          <Glass variants={item}>
            <h2>Return windows closing</h2>
            {data.returns.map((r) => (
              <Link key={r.id} to={`/purchases/${r.id}`} className="row simple">
                <div><b>{r.retailer || 'Purchase'}</b><small>Return by {r.return_by}</small></div>
                <span className="pill">{r.days === 0 ? 'today' : `${r.days}d left`}</span>
              </Link>
            ))}
          </Glass>
        )}
        <Glass variants={item}>
          <h2>Recently added</h2>
          {data.recent.length === 0 && <p className="muted">Nothing here yet. Add a product to begin.</p>}
          {data.recent.map((p) => (
            <Link key={p.id} to={`/products/${p.id}`} className="row simple">
              <span className="avatar">{p.name[0]}</span><div><b>{p.name}</b><small>{p.brand || p.category || 'Product'}</small></div>
              {p.warranty && <Pill w={p.warranty} />}
            </Link>
          ))}
        </Glass>
      </div>
    </motion.div>
  )
}
