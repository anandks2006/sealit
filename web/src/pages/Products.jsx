import { useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, Meter, Pill, item, list, useFetch } from '../ui.jsx'

export function Products() {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [rev, setRev] = useState(0)
  const [importOpen, setImportOpen] = useState(false)
  const [importMsg, setImportMsg] = useState('')
  const importRef = useRef(null)
  const { data, error } = useFetch(`products/?q=${encodeURIComponent(q)}&r=${rev}`)
  const doImport = async (dry) => {
    const file = importRef.current?.files?.[0]
    if (!file) { setImportMsg('Choose a CSV file first.'); return }
    const fd = new FormData()
    fd.append('file', file)
    if (dry) fd.append('dry_run', '1')
    try {
      const r = await api('products/import-csv/', fd)
      setImportMsg(dry
        ? `Preview: ${r.created_count} would be created, ${r.skipped.length} skipped.`
        : `Imported ${r.created_count} product(s), skipped ${r.skipped.length}.`)
      if (!dry) setRev((x) => x + 1)
    } catch (e) { setImportMsg(e.message) }
  }
  const { data: dupData } = useFetch(`products/duplicates/?r=${rev}`)
  const mergeInto = async (sourceId, targetId) => {
    try { await api('products/merge/', { source_id: sourceId, target_id: targetId }); setRev((r) => r + 1) }
    catch (e) { alert(e.message) }
  }
  return (
    <>
      <div className="head row-between">
        <h1>Products</h1>
        <span>
          <a className="btn ghost" href="/api/labels.pdf"><span className="btn-in">Print labels</span></a>{' '}
          <Button variant="ghost" onClick={() => setImportOpen((o) => !o)}>Import CSV</Button>{' '}
          <Button onClick={() => setOpen((o) => !o)}>{open ? 'Close' : 'Add product'}</Button>
        </span>
      </div>
      <AnimatePresence initial={false}>
        {open && <AddForm onDone={() => { setOpen(false); setRev((r) => r + 1) }} />}
      </AnimatePresence>
      {importOpen && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
          <h3>Import products from CSV</h3>
          <p className="muted small">Columns: <code>name*</code> brand, model, category, location, serial, imei, barcode. Rows with a
            duplicate identifier or no name are skipped and reported. Preview first if unsure.</p>
          <input ref={importRef} type="file" accept=".csv,text/csv" />
          <div style={{ marginTop: '.6rem' }}>
            <Button variant="ghost" onClick={() => doImport(true)}>Preview</Button>{' '}
            <Button onClick={() => doImport(false)}>Import</Button>
          </div>
          {importMsg && <p className="muted small" style={{ marginTop: '.5rem' }}>{importMsg}</p>}
        </Glass>
      )}
      {dupData && dupData.groups.length > 0 && (
        <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
          <h3>Possible duplicates</h3>
          <p className="muted small">These products share an identifier — likely the same item registered twice. Merging keeps the first and moves everything (warranties, services, documents) onto it.</p>
          {dupData.groups.map((g) => (
            <div key={g.identifier_type + g.value} className="row simple">
              <div><b>{g.identifier_type_label} {g.value}</b><small>{g.products.map((p) => p.name).join(' · ')}</small></div>
              {g.products.slice(1).map((p) => (
                <Button key={p.id} variant="ghost" onClick={() => mergeInto(p.id, g.products[0].id)}>Merge “{p.name}” into first</Button>
              ))}
            </div>
          ))}
        </Glass>
      )}
      <input className="search" type="search" placeholder="Search name, brand or model" value={q} onChange={(e) => setQ(e.target.value)} />
      {error && <p className="err">{error.message}</p>}
      {!data && !error && <div className="skeleton" />}
      {data && data.results.length === 0 && (q ? <p className="muted">No matches.</p> : (
        <div><p className="muted">No products yet — your registry starts here.</p>
          <Button onClick={() => setOpen(true)}>Add your first product</Button>{' '}
          <Button variant="ghost" onClick={async () => { try { await api('demo-seed/', {}); setRev((r) => r + 1) } catch (e) { alert(e.message) } }}>Load demo data</Button>
        </div>
      ))}
      {data && (
        <motion.div key={q + rev} variants={list} initial="hidden" animate="show" className="stack">
          {data.results.map((p) => (
            <Glass key={p.id} variants={item} className="card-link">
              <Link to={`/products/${p.id}`} className="row simple">
                <span className="avatar">{p.name[0]}</span>
                <div><b>{p.name}</b><small>{[p.brand, p.model].filter(Boolean).join(' · ') || p.category || 'Product'}{p.health != null ? ` · Health ${p.health}` : ''}{p.is_lent ? ` · Lent to ${p.lent_to}` : ''}</small></div>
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
  const { data: cats } = useFetch('categories/')
  const [f, setF] = useState({ name: '', brand: '', model: '', location: '', category_id: '' })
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
        <label>Where is it? (room / box / shelf)<input value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} placeholder="e.g. Study shelf, Box 3" /></label>
        <label>Category<select value={f.category_id || ''} onChange={(e) => setF({ ...f, category_id: e.target.value })}>
          <option value="">— None —</option>
          {(cats?.results || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select></label>
      </div>
      {err && <p className="err" role="alert">{err}</p>}
      <Button type="submit" loading={busy}>Save product</Button>
    </motion.form>
  )
}

function EditDetails({ data, onSaved }) {
  const { data: cats } = useFetch('categories/')
  const [open, setOpen] = useState(false)
  const [f, setF] = useState(null)
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const start = () => { setF({ name: data.name, brand: data.brand || '', model: data.model || '', location: data.location || '', category_id: data.category_id ?? '', manual_url: data.manual_url || '', support_url: data.support_url || '' }); setOpen(true) }
  const save = async (e) => { e.preventDefault(); setErr(''); try { await api(`products/${data.id}/`, f); setOpen(false); onSaved() } catch (x) { setErr(x.message) } }
  if (!open) return <Button variant="ghost" onClick={start}>Edit details and links</Button>
  return (
    <form onSubmit={save}>
      <label>Name<input required value={f.name} onChange={set('name')} /></label>
      <label>Brand<input value={f.brand} onChange={set('brand')} /></label>
      <label>Model<input value={f.model} onChange={set('model')} /></label>
      <label>Where is it? (room / box / shelf)<input value={f.location} onChange={set('location')} placeholder="e.g. Study shelf, Box 3" /></label>
      <label>Category<select value={f.category_id ?? ''} onChange={set('category_id')}>
        <option value="">— None —</option>
        {(cats?.results || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select></label>
      <label>Manual link<input type="url" value={f.manual_url} onChange={set('manual_url')} placeholder="https://…" /></label>
      <label>Support link<input type="url" value={f.support_url} onChange={set('support_url')} placeholder="https://…" /></label>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row-actions"><Button type="submit">Save</Button><Button type="button" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button></div>
    </form>
  )
}

function SpecsCard({ data, onChanged }) {
  const { data: fieldsData } = useFetch(data.category_id ? `categories/${data.category_id}/fields/` : 'categories/')
  const [vals, setVals] = useState(() => Object.fromEntries((data.attributes || []).map((a) => [a.field_id, a.value])))
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  if (!data.category_id) return null
  const fields = fieldsData?.results || []
  if (!fields.length) return null
  const save = async (e) => {
    e.preventDefault(); setErr(''); setMsg('')
    try {
      await api(`products/${data.id}/`, { attributes: fields.map((fl) => ({ field_id: fl.id, value: vals[fl.id] ?? '' })) })
      setMsg('Specs saved.')
      onChanged()
    } catch (x) { setErr(x.message) }
  }
  return (
    <Glass variants={item} style={{ marginTop: '1rem' }}>
      <h2>Specs</h2>
      <form onSubmit={save}>
        {fields.map((fl) => (
          <label key={fl.id}>{fl.name}{fl.required ? ' *' : ''}
            {fl.field_type === 'SELECT' ? (
              <select value={vals[fl.id] || ''} onChange={(e) => setVals({ ...vals, [fl.id]: e.target.value })}>
                <option value="">—</option>
                {(fl.options || []).map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            ) : fl.field_type === 'DATE' ? (
              <input type="date" value={vals[fl.id] || ''} onChange={(e) => setVals({ ...vals, [fl.id]: e.target.value })} />
            ) : fl.field_type === 'NUMBER' ? (
              <input type="number" step="any" value={vals[fl.id] ?? ''} onChange={(e) => setVals({ ...vals, [fl.id]: e.target.value })} />
            ) : (
              <input value={vals[fl.id] || ''} onChange={(e) => setVals({ ...vals, [fl.id]: e.target.value })} />
            )}
          </label>
        ))}
        {err && <p className="err">{err}</p>}
        {msg && <p className="muted small">{msg}</p>}
        <Button type="submit" variant="ghost">Save specs</Button>
      </form>
    </Glass>
  )
}

function PhotoGallery({ data, onChanged }) {
  const pickRef = useRef(null)
  const [caption, setCaption] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const upload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    setBusy(true); setErr('')
    try {
      const fd = new FormData()
      fd.append('photo', file)
      fd.append('caption', caption)
      await api(`products/${data.id}/photos/`, fd)
      setCaption('')
      onChanged()
    } catch (x) { setErr(x.message) }
    setBusy(false)
  }
  const act = async (url) => { try { await api(url, {}); onChanged() } catch (e) { setErr(e.message) } }
  return (
    <Glass variants={item} style={{ marginTop: '1rem' }}>
      <h2>Photos</h2>
      <div className="thumbs">
        {data.photo_url && (
          <figure style={{ margin: 0 }}><img src={data.photo_url} alt="Cover" /><figcaption className="muted small">Cover</figcaption></figure>
        )}
        {(data.photos || []).map((ph) => (
          <figure key={ph.id} style={{ margin: 0 }}>
            <a href={ph.url} target="_blank" rel="noreferrer"><img src={ph.url} alt={ph.caption || 'Product photo'} /></a>
            <figcaption className="muted small">{ph.caption}</figcaption>
            <div>
              <button className="classic" onClick={() => act(`products/${data.id}/photos/${ph.id}/main/`)}>Make cover</button>{' '}
              <button className="classic" onClick={() => act(`products/${data.id}/photos/${ph.id}/delete/`)}>Delete</button>
            </div>
          </figure>
        ))}
      </div>
      {!data.photo_url && !data.photos?.length && <p className="muted small">No photos yet — add the serial plate and overall shots for claims and resale.</p>}
      <input ref={pickRef} hidden type="file" accept="image/*" onChange={upload} />
      <div className="row-actions">
        <input value={caption} onChange={(e) => setCaption(e.target.value)} placeholder="Caption (optional), e.g. Serial plate" style={{ flex: 1 }} />
        <Button variant="ghost" loading={busy} onClick={() => pickRef.current.click()}>Add photo</Button>
      </div>
      {err && <p className="err">{err}</p>}
    </Glass>
  )
}

function ManualPlan({ id, onCreated }) {
  const fileRef = useRef(null)
  const [cands, setCands] = useState(null)
  const [sel, setSel] = useState({})
  const [titles, setTitles] = useState({})
  const [intervals, setIntervals] = useState({})
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const extract = async () => {
    const file = fileRef.current?.files?.[0]
    if (!file) { setErr('Choose a manual PDF or text file first.'); return }
    setBusy(true); setErr(''); setMsg('')
    try {
      const fd = new FormData(); fd.append('manual', file)
      const r = await api(`products/${id}/manual/extract/`, fd)
      setCands(r.candidates)
      setSel(Object.fromEntries(r.candidates.map((c, i) => [i, true])))
      setTitles(Object.fromEntries(r.candidates.map((c, i) => [i, c.title])))
      setIntervals(Object.fromEntries(r.candidates.map((c, i) => [i, c.interval_days])))
      if (!r.candidates.length) setMsg('No repeating maintenance intervals found in that manual.')
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  const create = async () => {
    const tasks = (cands || [])
      .map((c, i) => ({ title: (titles[i] || '').trim(), interval_days: Number(intervals[i]) }))
      .filter((t, i) => sel[i] && t.title && t.interval_days > 0)
    if (!tasks.length) { setErr('Select at least one task to create.'); return }
    setBusy(true); setErr('')
    try {
      const r = await api(`products/${id}/manual/tasks/`, { tasks })
      setMsg(`Created ${r.created.length} task(s)${r.skipped ? `, skipped ${r.skipped} (already scheduled or invalid)` : ''}.`)
      setCands(null)
      onCreated?.()
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  return (
    <Glass variants={item} style={{ marginTop: '1rem' }}>
      <h2>Maintenance plan from manual</h2>
      <p className="muted small">Upload this product&apos;s manual (PDF or text). Sealit finds “replace the filter every 6 months”-style instructions and turns the ones you approve into scheduled tasks with reminders.</p>
      <input ref={fileRef} type="file" accept=".pdf,.txt,.md" aria-label="Manual file" />
      <div style={{ marginTop: '.6rem' }}>
        <Button variant="ghost" loading={busy} onClick={extract}>Extract maintenance tasks</Button>
      </div>
      {cands && cands.map((c, i) => (
        <div key={i} className="row simple" style={{ alignItems: 'flex-start' }}>
          <label className="check" style={{ margin: 0, paddingTop: '.4rem' }}>
            <input type="checkbox" checked={!!sel[i]} onChange={(e) => setSel({ ...sel, [i]: e.target.checked })} />
          </label>
          <div style={{ flex: 1 }}>
            <input value={titles[i] || ''} onChange={(e) => setTitles({ ...titles, [i]: e.target.value })} aria-label="Task title" />
            <small style={{ display: 'block' }}>{c.kind === 'consumable' ? 'Consumable — reorder reminder via due date · ' : ''}{c.snippet}</small>
          </div>
          <label style={{ margin: 0 }}>every <input type="number" min="1" max="3650" style={{ width: '5.5rem' }} value={intervals[i] ?? ''} onChange={(e) => setIntervals({ ...intervals, [i]: e.target.value })} aria-label="Interval days" /> days</label>
        </div>
      ))}
      {cands && cands.length > 0 && (
        <div style={{ marginTop: '.6rem' }}><Button loading={busy} onClick={create}>Create selected tasks</Button></div>
      )}
      {msg && <p className="muted small">{msg}</p>}
      {err && <p className="err">{err}</p>}
    </Glass>
  )
}

function Maintenance({ id }) {
  const [rev, setRev] = useState(0)
  const { data } = useFetch(`products/${id}/maintenance/?r=${rev}`)
  const [f, setF] = useState({ title: '', interval_days: '' })
  const [err, setErr] = useState('')
  const act = (fn) => async () => { setErr(''); try { await fn(); setRev((r) => r + 1) } catch (e) { setErr(e.message) } }
  const add = (e) => { e.preventDefault(); act(async () => { await api(`products/${id}/maintenance/`, f); setF({ title: '', interval_days: '' }) })() }
  return (
    <Glass variants={item} style={{ marginTop: '1rem' }}>
      <h2>Maintenance</h2>
      {data?.results.length === 0 && <p className="muted small">Nothing scheduled. Add a repeating chore and Sealit will remind you.</p>}
      {data?.results.map((t) => (
        <div key={t.id} className="row simple">
          <div><b>{t.title}</b><small>{t.days < 0 ? `overdue by ${-t.days} days` : t.days === 0 ? 'due today' : `due in ${t.days} days`} · every {t.interval_days} days</small></div>
          <Button onClick={act(() => api(`maintenance/${t.id}/done/`, {}))}>Done</Button>
          <Button variant="ghost" onClick={act(() => api(`maintenance/${t.id}/delete/`, {}))} aria-label={`Remove ${t.title}`}>✕</Button>
        </div>
      ))}
      <form onSubmit={add} className="two">
        <label>Task<input required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder="e.g. Descale" /></label>
        <label>Repeat every (days)<input required type="number" min="1" max="3650" value={f.interval_days} onChange={(e) => setF({ ...f, interval_days: e.target.value })} placeholder="90" /></label>
        <Button type="submit">Add task</Button>
      </form>
      {err && <p className="err" role="alert">{err}</p>}
    </Glass>
  )
}

function ResalePack({ id }) {
  const [pack, setPack] = useState(null)
  const [err, setErr] = useState('')
  const [copied, setCopied] = useState(false)
  const make = async () => { setErr(''); try { setPack(await api(`products/${id}/resale-pack/`, {})) } catch (e) { setErr(e.message) } }
  const copy = async () => { await navigator.clipboard?.writeText(pack.listing_text); setCopied(true) }
  return (
    <Glass variants={item} style={{ marginTop: '1rem' }}>
      <h2>Selling this?</h2>
      <p className="muted small">Creates a 30-day link to this product&apos;s passport (identity, photo, warranty, service and ownership history) and a ready listing text. Price, invoices and serial numbers are not shared.</p>
      {!pack && <Button onClick={make}>Create resale pack</Button>}
      {pack && (
        <>
          <label>Listing text<textarea readOnly rows={8} value={pack.listing_text} /></label>
          <div className="row-actions"><Button onClick={copy}>{copied ? 'Copied' : 'Copy text'}</Button><Link to="/ownership"><Button variant="ghost">Start ownership transfer</Button></Link></div>
        </>
      )}
      {err && <p className="err" role="alert">{err}</p>}
    </Glass>
  )
}

export function HealthRing({ score }) {
  const r = 26
  const c = 2 * Math.PI * r
  const color = score >= 80 ? '#4ade80' : score >= 50 ? '#fbbf24' : '#fb7185'
  return (
    <span title={`Record health ${score}/100`} style={{ position: 'relative', display: 'inline-flex', width: 64, height: 64, flex: 'none' }}>
      <svg width="64" height="64" viewBox="0 0 64 64">
        <circle cx="32" cy="32" r={r} fill="none" strokeWidth="5" opacity="0.25" stroke="currentColor" />
        <circle cx="32" cy="32" r={r} fill="none" strokeWidth="5" stroke={color} strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - score / 100)} transform="rotate(-90 32 32)" />
      </svg>
      <span style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700 }}>{score}</span>
    </span>
  )
}

function LendingCard({ data, onDone }) {
  const [to, setTo] = useState('')
  const [due, setDue] = useState('')
  const [err, setErr] = useState('')
  const lend = async (e) => {
    e.preventDefault(); setErr('')
    try { await api(`products/${data.id}/lend/`, { to, return_due: due || null }); onDone() }
    catch (x) { setErr(x.message) }
  }
  return (
    <Glass variants={item} style={{ marginTop: '1rem' }}>
      <h2>Lending</h2>
      {data.is_lent ? (
        <>
          <p>Lent to <b>{data.lent_to}</b>{data.lent_at ? ` since ${data.lent_at}` : ''}
            {data.lent_return_due && <> · due back {data.lent_return_due} {data.loan_overdue && <span className="pill bad">overdue</span>}</>}
          </p>
          <Button onClick={async () => { await api(`products/${data.id}/return/`, {}); onDone() }}>Mark returned</Button>
        </>
      ) : (
        <form onSubmit={lend}>
          <div className="two">
            <label>Lent to<input required value={to} onChange={(e) => setTo(e.target.value)} placeholder="e.g. Rahul" /></label>
            <label>Return due (optional)<input type="date" value={due} onChange={(e) => setDue(e.target.value)} /></label>
          </div>
          {err && <p className="err">{err}</p>}
          <Button type="submit">Lend it</Button>
        </form>
      )}
    </Glass>
  )
}

export function ProductDetail() {
  const { id } = useParams()
  const nav = useNavigate()
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`products/${id}/?r=${rev}`)
  const [kitWarranty, setKitWarranty] = useState('')
  const [kitIssue, setKitIssue] = useState('')
  if (error) return <p className="err">{error.message} <Link to="/products">Back</Link></p>
  if (!data) return <div className="skeleton" />
  return (
    <motion.div variants={list} initial="hidden" animate="show">
      <motion.button variants={item} className="back" onClick={() => nav(-1)}>← Back</motion.button>
      <motion.header variants={item} className="head hero">
        <span className="avatar xl">{data.name[0]}</span>
        <div><h1>{data.name}</h1><p className="muted">{[data.brand, data.model, data.category].filter(Boolean).join(' · ')}</p></div>
        {data.health_detail && <HealthRing score={data.health_detail.score} />}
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
          {data.location && <div className="kv"><span>Location</span><b>{data.location}</b></div>}
          {data.missing.map((m) => <p key={m} className="hint">△ {m}</p>)}
          {data.health_detail?.missing.map((m) => <p key={m.key} className="hint">+{m.points} health · {m.label}</p>)}
          {data.manual_url && <a className="classic" href={data.manual_url} target="_blank" rel="noopener noreferrer">Manual →</a>}
          {data.support_url && <a className="classic" href={data.support_url} target="_blank" rel="noopener noreferrer">Support →</a>}
          {!data.manual_url && <a className="classic" href={`https://www.google.com/search?q=${encodeURIComponent(`${data.brand || ''} ${data.model || data.name} manual pdf`.trim())}`} target="_blank" rel="noopener noreferrer">Find the manual online →</a>}
          <Link className="classic" to={`/products/${data.id}/passport`}>Open digital passport →</Link>{' '}
          <a className="classic" href={`/api/labels.pdf?ids=${data.id}`}>Print QR label →</a>{' '}
          <a className="classic" href={`/api/products/${data.id}/wallet-card.pdf`}>Wallet card (print) →</a>
          <EditDetails data={data} onSaved={() => setRev((r) => r + 1)} />
        </Glass>
      </div>
      {data.cost?.total && (
        <Glass variants={item} style={{ marginTop: '1rem' }}>
          <h2>Cost of ownership</h2>
          {data.cost.price && <div className="kv"><span>Price paid</span><b>{data.cost.currency} {data.cost.price}</b></div>}
          <div className="kv"><span>Paid repairs</span><b>{data.cost.currency} {data.cost.service_costs}</b></div>
          <div className="kv"><span>Total</span><b>{data.cost.currency} {data.cost.total}</b></div>
          {data.cost.per_year && <div className="kv"><span>Per year over {data.cost.years} yrs</span><b>{data.cost.currency} {data.cost.per_year}</b></div>}
          {data.cost.advice && <p className="hint">△ {data.cost.advice}</p>}
          {data.cost.other_currency_entries > 0 && <p className="muted small">{data.cost.other_currency_entries} repair cost(s) in another currency are not included.</p>}
        </Glass>
      )}
      <SpecsCard data={data} onChanged={() => setRev((r) => r + 1)} />
      <PhotoGallery data={data} onChanged={() => setRev((r) => r + 1)} />
      <Maintenance key={rev} id={data.id} />
      <ManualPlan id={data.id} onCreated={() => setRev((r) => r + 1)} />
      <ResalePack id={data.id} />
      <LendingCard data={data} onDone={() => setRev((r) => r + 1)} />
      <Glass variants={item} style={{ marginTop: '1rem' }}>
        <h2>Warranty claim kit</h2>
        <p className="muted small">One-tap packet for the provider: claim letter + invoice + warranty + service history + supporting documents.</p>
        <label>Warranty
          <select value={kitWarranty} onChange={(e) => setKitWarranty(e.target.value)}>
            <option value="">Latest active coverage</option>
            {data.warranties.map((w) => <option key={w.id} value={w.id}>{w.provider} — until {w.end_date || 'unknown'}</option>)}
          </select>
        </label>
        <label>What's wrong? (goes in the letter)<input value={kitIssue} onChange={(e) => setKitIssue(e.target.value)} placeholder="e.g. Screen flickers, battery swells" /></label>
        <div style={{ marginTop: '.6rem' }}>
          <a className="btn primary" href={`/api/products/${data.id}/claim-kit.pdf?${new URLSearchParams({ warranty_id: kitWarranty, issue: kitIssue })}`}>
            <span className="btn-in">Download claim kit (PDF)</span>
          </a>
        </div>
      </Glass>
    </motion.div>
  )
}
