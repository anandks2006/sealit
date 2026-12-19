import { useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, Meter, Pill, item, list, useFetch } from '../ui.jsx'
import { ClaimsList, StartClaim } from './Claims.jsx'

function AddWarranty({ onDone }) {
  const { data: products } = useFetch('products/')
  const [f, setF] = useState({ product_id: '', provider: '', start_date: '', end_date: '', claim_contact: '', registration_deadline: '', registration_url: '' })
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => { e.preventDefault(); setErr(''); try { await api('warranties/', f); onDone() } catch (x) { setErr(x.message) } }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <form onSubmit={submit}>
        <label>Product<select required value={f.product_id} onChange={set('product_id')}><option value="">Choose…</option>{products?.results.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <label>Provider<input value={f.provider} onChange={set('provider')} placeholder="e.g. Maker or store" /></label>
        <div className="two"><label>Starts<input type="date" value={f.start_date} onChange={set('start_date')} /></label><label>Ends<input type="date" value={f.end_date} onChange={set('end_date')} /></label></div>
        <label>Claim contact<input value={f.claim_contact} onChange={set('claim_contact')} placeholder="email or phone" /></label>
        <div className="two">
          <label>Register warranty by (optional)<input type="date" value={f.registration_deadline} onChange={set('registration_deadline')} /></label>
          <label>Registration link<input type="url" value={f.registration_url} onChange={set('registration_url')} placeholder="https://…" /></label>
        </div>
        {err && <p className="err" role="alert">{err}</p>}
        <Button type="submit">Save warranty</Button>
      </form>
    </Glass>
  )
}

export default function Warranties() {
  const [rev, setRev] = useState(0)
  const [adding, setAdding] = useState(false)
  const [claimFor, setClaimFor] = useState(null)
  const { data, error } = useFetch(`warranties/?r=${rev}`)
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <div className="head"><h1>Warranties</h1>
        <p className="muted">Status is worked out from the dates and claims you record. Unknown dates are shown as unknown, never as expired.</p></div>
      <div style={{ marginBottom: '1rem' }}><Button onClick={() => setAdding((a) => !a)}>{adding ? 'Close' : 'Add warranty'}</Button></div>
      {adding && <AddWarranty onDone={() => { setAdding(false); setRev((r) => r + 1) }} />}
      <ClaimsList rev={rev} />
      {data.results.length === 0 && (<div><p className="muted">No warranties yet — add coverage so expiry reminders can watch the dates for you.</p>
        <Button onClick={() => setAdding(true)}>Add your first warranty</Button></div>)}
      <motion.div variants={list} initial="hidden" animate="show" className="stack">
        {data.results.map((w) => (
          <Glass key={w.id} variants={item} className="card-link">
            <Link to={`/products/${w.product_id}`} className="row has-pill">
              <div><b>{w.product}</b><small>{w.provider}</small></div><Pill w={w} /><Meter meter={w.meter} />
            </Link>
            {w.registration_deadline && !w.registered_at && (
              <p className="hint">Register by {w.registration_deadline}
                {w.registration_url && <> · <a href={w.registration_url} target="_blank" rel="noreferrer">Register now →</a></>}
                {' '}<Button variant="ghost" onClick={async () => { await api(`warranties/${w.id}/registered/`, {}); setRev((r) => r + 1) }}>Mark registered</Button>
              </p>
            )}
            {w.registered_at && <p className="hint">✓ Registered {w.registered_at}</p>}
            {w.status !== 'EXPIRED' && <Button variant="ghost" onClick={() => setClaimFor(claimFor === w.id ? null : w.id)}>{claimFor === w.id ? 'Cancel' : 'Start a claim'}</Button>}
            {claimFor === w.id && <StartClaim warranty={w} onDone={() => setRev((r) => r + 1)} />}
          </Glass>
        ))}
      </motion.div>
    </>
  )
}
