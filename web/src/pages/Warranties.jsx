import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { Glass, Meter, Pill, item, list, useFetch } from '../ui.jsx'

export default function Warranties() {
  const { data, error } = useFetch('warranties/')
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <div className="head"><h1>Warranties</h1>
        <p className="muted">Status is worked out from the dates and claims you record. Unknown dates are shown as unknown, never as expired.</p></div>
      {data.results.length === 0 && <p className="muted">No warranties yet.</p>}
      <motion.div variants={list} initial="hidden" animate="show" className="stack">
        {data.results.map((w) => (
          <Glass key={w.id} variants={item} className="card-link">
            <Link to={`/products/${w.product_id}`} className="row has-pill">
              <div><b>{w.product}</b><small>{w.provider}</small></div><Pill w={w} /><Meter meter={w.meter} />
            </Link>
          </Glass>
        ))}
      </motion.div>
    </>
  )
}
