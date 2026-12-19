import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, item, list, useFetch } from '../ui.jsx'

const STATUS = { NEEDS_REVIEW: 'warn', ACCEPTED: 'ok', FAILED: 'bad', REJECTED: 'off', DUPLICATE: 'info', RECEIVED: 'info', PROCESSING: 'info' }
const Chip = ({ s, children }) => <span className={`pill ${STATUS[s] || 'info'}`}>{children}</span>

export function Evidence() {
  const [status, setStatus] = useState('')
  const [rev, setRev] = useState(0)
  const [processing, setProcessing] = useState(false)
  const { data, error } = useFetch(`evidence/?status=${status}&r=${rev}`)
  const processAll = async () => {
    setProcessing(true)
    try { await api('evidence/process-all/', {}); setRev((r) => r + 1) }
    catch (e) { alert(e.message) }
    setProcessing(false)
  }
  const tabs = [['', 'All'], ['NEEDS_REVIEW', 'To review'], ['ACCEPTED', 'Accepted'], ['FAILED', 'Failed']]
  return (
    <>
      <div className="head row-between">
        <h1>Receipts</h1>
        <span>
          {data?.counts?.RECEIVED > 0 && (
            <Button variant="ghost" loading={processing} onClick={processAll}>Process all waiting ({data.counts.RECEIVED})</Button>
          )}{' '}
          <Link to="/evidence/new"><Button>Scan or upload</Button></Link>
        </span>
      </div>
      <div className="chips" role="tablist">
        {tabs.map(([v, l]) => (
          <button key={v} role="tab" aria-selected={status === v} className={`chip ${status === v ? 'on' : ''}`} onClick={() => setStatus(v)}>
            {l}{data && v && data.counts[v] ? <b>{data.counts[v]}</b> : null}
          </button>
        ))}
      </div>
      {error && <p className="err">{error.message}</p>}
      {!data && !error && <div className="skeleton" />}
      {data && data.results.length === 0 && (<><p className="muted">Nothing here yet. Scan a receipt to begin.</p>
        <Link to="/evidence/new"><Button>Scan or upload a receipt</Button></Link></>)}
      {data && (
        <motion.div key={status} variants={list} initial="hidden" animate="show" className="stack">
          {data.results.map((e) => (
            <Glass key={e.id} variants={item} className="card-link">
              <Link to={`/evidence/${e.id}`} className="row has-pill">
                <div><b>{e.title}</b><small>{new Date(e.received).toLocaleDateString()} · {e.files} file{e.files === 1 ? '' : 's'}</small></div>
                <Chip s={e.status}>{e.status_label}</Chip><span />
              </Link>
            </Glass>
          ))}
        </motion.div>
      )}
    </>
  )
}

/* ---------------------------------------------------------------- scan */
const STEPS = ['Uploading', 'Reading the receipt', 'Ready to review']

function ShelfieSection() {
  const [cands, setCands] = useState(null)
  const [picked, setPicked] = useState({})
  const [names, setNames] = useState({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState('')
  const camRef = useRef(null)
  const pickRef = useRef(null)
  const scan = async (fileList) => {
    const file = fileList?.[0]
    if (!file) return
    setBusy(true); setErr(''); setDone('')
    try {
      const fd = new FormData()
      fd.append('files', file)
      const r = await api('shelfie/', fd)
      setCands(r.candidates)
      setPicked(Object.fromEntries(r.candidates.map((c, i) => [i, true])))
      setNames(Object.fromEntries(r.candidates.map((c, i) => [i, c.label_line?.slice(0, 60) || `Item ${c.value}`])))
      if (r.errors?.length) setErr(r.errors.join(' '))
    } catch (e) { setErr(e.message) }
    setBusy(false)
  }
  const create = async () => {
    const items = (cands || []).map((c, i) => ({ name: names[i] || c.value, identifier_type: c.type, identifier_value: c.value }))
      .filter((_, i) => picked[i])
    try {
      const r = await api('products/bulk/', { items })
      setDone(`Created ${r.created.length} product(s)${r.skipped ? `, skipped ${r.skipped} already registered` : ''}.`)
      setCands(null)
    } catch (e) { setErr(e.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginTop: '1rem' }}>
      <h3>Shelfie — many items, one photo</h3>
      <p className="muted small">Photograph a shelf, drawer or box of devices. We read every serial/barcode we can find; you tick and name the ones to register.</p>
      <input ref={camRef} hidden type="file" accept="image/*" capture="environment" onChange={(e) => { scan(e.target.files); e.target.value = '' }} />
      <input ref={pickRef} hidden type="file" accept="image/*" onChange={(e) => { scan(e.target.files); e.target.value = '' }} />
      <div className="drop-actions">
        <Button variant="ghost" disabled={busy} onClick={() => camRef.current.click()}>📷 Photograph a shelf</Button>
        <Button variant="ghost" disabled={busy} onClick={() => pickRef.current.click()}>Choose photo</Button>
      </div>
      {busy && <p className="muted small">Scanning…</p>}
      {err && <p className="err">{err}</p>}
      {done && <p className="ok-msg">{done} <Link to="/products">View products →</Link></p>}
      {cands && cands.length === 0 && <p className="muted small">No serials or barcodes found in that photo. Try closer, flatter light.</p>}
      {cands && cands.map((c, i) => (
        <label key={i} className="check" style={{ alignItems: 'center' }}>
          <input type="checkbox" checked={!!picked[i]} onChange={(e) => setPicked({ ...picked, [i]: e.target.checked })} />
          <span className="pill info">{c.type}</span><span>{c.value}</span>
          <input value={names[i] || ''} onChange={(e) => setNames({ ...names, [i]: e.target.value })} placeholder="Product name" style={{ flex: 1 }} />
        </label>
      ))}
      {cands && cands.length > 0 && <div style={{ marginTop: '.6rem' }}><Button onClick={create}>Create ticked products</Button></div>}
    </Glass>
  )
}

export function Scan() {
  const nav = useNavigate()
  const [files, setFiles] = useState([])
  const [text, setText] = useState('')
  const [paste, setPaste] = useState(false)
  const [step, setStep] = useState(-1)
  const [err, setErr] = useState('')
  const [drag, setDrag] = useState(false)
  const cam = useRef(null)
  const pick = useRef(null)
  const previews = files.map((f) => (f.type.startsWith('image/') ? URL.createObjectURL(f) : null))
  useEffect(() => () => previews.forEach((u) => u && URL.revokeObjectURL(u)))
  // Shared text arriving via ?text= (share targets / links): drop it into the paste box ready to submit.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const shared = params.get('text') || params.get('url')
    if (shared) { setText(shared); setPaste(true) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const add = (fl) => setFiles((cur) => [...cur, ...Array.from(fl)])
  const submit = async () => {
    setErr(''); setStep(0)
    try {
      const fd = new FormData()
      files.forEach((f) => fd.append('files', f))
      if (text.trim()) fd.append('raw_text', text)
      let ev = await api('evidence/', fd)
      if (ev.status === 'DUPLICATE') return nav(`/evidence/${ev.id}`)
      if (ev.status === 'RECEIVED') {
        setStep(1)
        const r = await api(`evidence/${ev.id}/process/`, {})
        ev = r
        for (let i = 0; r.queued && i < 40 && ev.status !== 'NEEDS_REVIEW' && ev.status !== 'FAILED'; i++) {
          await new Promise((res) => setTimeout(res, 1500)); ev = await api(`evidence/${ev.id}/`)
        }
      }
      setStep(2); setTimeout(() => nav(`/evidence/${ev.id}`), 500)
    } catch (x) { setErr(x.message); setStep(-1) }
  }

  const busy = step >= 0
  return (
    <>
      <div className="head"><h1>Scan a receipt</h1><p className="muted">Photograph or upload it. Text is read on this server and nothing is saved until you confirm.</p></div>
      <Glass className={`drop ${drag ? 'over' : ''}`} onDragOver={(e) => { e.preventDefault(); setDrag(true) }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files) }}>
        <div className="drop-actions">
          <Button onClick={() => cam.current.click()} disabled={busy}>Take a photo</Button>
          <Button variant="ghost" onClick={() => pick.current.click()} disabled={busy}>Choose files</Button>
          <Button variant="ghost" onClick={() => setPaste((p) => !p)} disabled={busy}>{paste ? 'Hide text' : 'Paste text'}</Button>
        </div>
        <p className="muted small">or drop images, PDFs or text files here</p>
        <input ref={cam} hidden type="file" accept="image/*" capture="environment" onChange={(e) => { add(e.target.files); e.target.value = '' }} />
        <input ref={pick} hidden type="file" multiple accept="image/*,.pdf,.txt" onChange={(e) => { add(e.target.files); e.target.value = '' }} />
      </Glass>
      <ShelfieSection />
      <AnimatePresence initial={false}>
        {paste && (
          <motion.textarea key="t" className="paste" rows={6} placeholder="Paste an SMS, WhatsApp message or email text" value={text} onChange={(e) => setText(e.target.value)}
            initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} />
        )}
      </AnimatePresence>
      <div className="thumbs">
        <AnimatePresence>
          {files.map((f, i) => (
            <motion.div key={f.name + i} layout className="thumb" initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.9 }}>
              {previews[i] ? <img src={previews[i]} alt="" /> : <span>{f.name.split('.').pop().toUpperCase()}</span>}
              <button aria-label={`Remove ${f.name}`} disabled={busy} onClick={() => setFiles(files.filter((_, j) => j !== i))}>×</button>
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
      {err && <p className="err" role="alert">{err}</p>}
      {busy ? (
        <Glass className="steps" aria-live="polite">
          {STEPS.map((s, i) => (
            <div key={s} className={`step ${i < step ? 'done' : i === step ? 'now' : ''}`}>
              <i>{i < step ? '✓' : i === step ? <span className="spin" /> : ''}</i>{s}
            </div>
          ))}
        </Glass>
      ) : (
        <Button onClick={submit} disabled={!files.length && !text.trim()}>Read receipt</Button>
      )}
    </>
  )
}

/* -------------------------------------------------------------- review */
const FIELDS = [['retailer', 'Retailer'], ['invoice_number', 'Invoice number'], ['order_number', 'Order number'], ['purchase_date', 'Purchase date', 'date'],
  ['currency', 'Currency'], ['subtotal', 'Subtotal'], ['tax', 'Tax'], ['discount', 'Discount'], ['delivery_charge', 'Delivery'], ['total', 'Total'], ['serial_number', 'Serial number']]
const MORE = new Set(['order_number', 'subtotal', 'tax', 'discount', 'delivery_charge', 'currency'])

export function Review() {
  const { id } = useParams()
  const [rev, setRev] = useState(0)
  const { data, error } = useFetch(`evidence/${id}/?r=${rev}`)
  const [f, setF] = useState(null)
  const [errs, setErr] = useState({})
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState('')
  const [done, setDone] = useState(null)

  useEffect(() => {
    if (!data) return
    const x = data.extracted || {}
    setF({ evidence_type: data.type, ...Object.fromEntries(FIELDS.map(([k]) => [k, x[k] ?? ''])), purchase_date: x.purchase_date || '',
      warranty_months: x.warranty_months || '', return_days: '', create_purchase: true, new_product_name: data.suggested_product ? '' : data.first_line || '', product: data.suggested_product?.id || '', purchase: data.suggested_purchase?.id || '' })
  }, [data])

  if (error) return <p className="err">{error.message} <Link to="/evidence">Back</Link></p>
  if (!data || !f) return <div className="skeleton" />

  const set = (k, v) => setF((o) => ({ ...o, [k]: v }))
  const waiting = ['RECEIVED', 'PROCESSING'].includes(data.status)
  const open = ['NEEDS_REVIEW', 'FAILED'].includes(data.status)
  const act = async (name, fn) => { setBusy(name); setMsg(''); setErr({}); try { await fn() } catch (x) { setMsg(x.message); setErr(x.fields || {}) } setBusy('') }
  const accept = (e) => { e.preventDefault(); act('accept', async () => setDone(await api(`evidence/${id}/review/`, { ...f, warranty_months: f.warranty_months || null, return_days: f.return_days || null, product: f.product || null, purchase: f.purchase || null }))) }
  const reject = () => act('reject', async () => { await api(`evidence/${id}/review/`, { action: 'reject' }); setRev((r) => r + 1) })
  const retry = () => act('retry', async () => { await api(`evidence/${id}/process/`, {}); setRev((r) => r + 1) })
  const img = data.attachments.find((a) => a.image)
  const lowConf = (k) => typeof data.confidence?.[k] === 'number' && data.confidence[k] < 0.7

  if (done) return (
    <motion.div initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }} className="glass done">
      <motion.span className="tick" initial={{ scale: 0 }} animate={{ scale: 1 }} transition={{ type: 'spring', stiffness: 300, damping: 15, delay: 0.1 }}>✓</motion.span>
      <h2>Saved</h2>
      <p className="muted">{done.warranty ? (done.warranty_end ? `Warranty until ${done.warranty_end}. We'll remind you before it ends.` : 'Warranty created. Add a purchase date to calculate its end.') : 'Your confirmed details were saved.'}</p>
      {done.serial_duplicate && <p className="hint">△ Another of your products already has this serial number.</p>}
      <div className="row-actions">{done.product_id && <Link to={`/products/${done.product_id}`}><Button>Open product</Button></Link>}<Link to="/evidence/new"><Button variant="ghost">Scan another</Button></Link></div>
    </motion.div>
  )

  return (
    <>
      <Link to="/evidence" className="back">← Receipts</Link>
      <div className="head row-between"><h1>{data.title}</h1><Chip s={data.status}>{data.status_label}</Chip></div>
      {waiting && <Glass><p>Still reading this receipt…</p><Button variant="ghost" onClick={() => setRev((r) => r + 1)}>Refresh</Button> <Button onClick={retry} loading={busy === 'retry'}>Read now</Button></Glass>}
      {data.status === 'FAILED' && <p className="err" role="alert">Reading failed{data.error ? `: ${data.error}` : ''}. The original is kept: retry, or enter the details yourself.</p>}
      {data.status === 'DUPLICATE' && <p className="muted">This looks like a duplicate import, so it was set aside.{data.duplicate_of && <> <Link className="classic" to={`/evidence/${data.duplicate_of}`}>Open the original →</Link></>}</p>}
      <div className="review">
        <Glass className="doc">
          {img ? <a href={img.url} target="_blank" rel="noreferrer"><img src={img.url} alt="Original receipt" /></a>
            : data.attachments.length ? data.attachments.map((a) => <a key={a.id} className="classic" href={a.url} target="_blank" rel="noreferrer">{a.name}</a>)
            : <pre className="raw">{data.raw_text}</pre>}
          {img && data.raw_text && <details className="raw-fold"><summary>Text read from the image</summary><pre className="raw">{data.raw_text}</pre></details>}
        </Glass>
        {open ? (
          <Glass as="form" className="rform" onSubmit={accept}>
            <p className="muted small">Left is your original. Correct anything wrong; nothing is saved until you accept.</p>
            <label>Type<select value={f.evidence_type} onChange={(e) => set('evidence_type', e.target.value)}>{data.types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</select></label>
            {FIELDS.filter(([k]) => !MORE.has(k)).map(([k, l, t]) => <Field key={k} k={k} l={l} t={t} f={f} set={set} errs={errs} low={lowConf(k)} />)}
            <details className="more"><summary>More amounts and order details</summary>
              <div className="fields">{FIELDS.filter(([k]) => MORE.has(k)).map(([k, l, t]) => <Field key={k} k={k} l={l} t={t} f={f} set={set} errs={errs} low={lowConf(k)} />)}</div></details>
            <h2>Save it as</h2>
            {data.suggested_product && <p className="hint">Matched your product “{data.suggested_product.name}” by {({ barcode: 'barcode', qr_code: 'QR code', imei: 'IMEI' })[data.suggested_product.matched_by] || 'serial number'}, so this will link to it instead of creating a new one.</p>}
            {data.suggested_purchase && <p className="hint">Matched purchase “{data.suggested_purchase.name}” by {data.suggested_purchase.matched_by === 'invoice_number' ? 'invoice number' : 'order number'} — preselected below.</p>}
            <label className="check"><input type="checkbox" checked={f.create_purchase} onChange={(e) => set('create_purchase', e.target.checked)} /> Create a purchase from these details</label>
            <label>New product name<input value={f.new_product_name} onChange={(e) => set('new_product_name', e.target.value)} /></label>
            <label>Warranty length (months)<input type="number" min="1" max="120" value={f.warranty_months} onChange={(e) => set('warranty_months', e.target.value)} /></label>
            <label>Return window (days)<input type="number" min="1" max="365" value={f.return_days} onChange={(e) => set('return_days', e.target.value)} placeholder="e.g. 30" /></label>
            <details className="more" open={!!(data.suggested_product || data.suggested_purchase)}><summary>Link to an existing product or purchase</summary>
              <div className="fields">
                <label>Product<select value={f.product} onChange={(e) => set('product', e.target.value)}><option value="">None</option>{data.products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
                <label>Purchase<select value={f.purchase} onChange={(e) => set('purchase', e.target.value)}><option value="">None</option>{data.purchases.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
              </div></details>
            {msg && <p className="err" role="alert">{msg}</p>}
            <div className="sticky-actions">
              <Button type="submit" loading={busy === 'accept'}>Accept and save</Button>
              <Button type="button" variant="ghost" onClick={reject} loading={busy === 'reject'}>Reject</Button>
              {data.status === 'FAILED' && <Button type="button" variant="ghost" onClick={retry} loading={busy === 'retry'}>Retry reading</Button>}
            </div>
          </Glass>
        ) : !waiting && FIELDS.some(([k]) => data.extracted[k]) && (
          <Glass>
            <h2>Details</h2>
            {FIELDS.map(([k, l]) => data.extracted[k] ? <div className="kv" key={k}><span>{l}</span><b>{String(data.extracted[k])}</b></div> : null)}
            {data.status === 'REJECTED' && <Button variant="ghost" onClick={retry} loading={busy === 'retry'}>Read again</Button>}
          </Glass>
        )}
      </div>
    </>
  )
}

function Field({ k, l, t = 'text', f, set, errs, low }) {
  return (
    <label>
      <span>{l}{low && <em className="low"> · check this</em>}</span>
      <input type={t} value={f[k]} onChange={(e) => set(k, e.target.value)} aria-invalid={!!errs[k]} />
      {errs[k] && <span className="err small">{errs[k]}</span>}
    </label>
  )
}
