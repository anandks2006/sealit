import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Button, Glass, useFetch } from '../ui.jsx'

const fmt = (amount) => {
  const n = Number(amount)
  if (Number.isNaN(n)) return amount
  const sign = n < 0 ? '−' : '+'
  return `${sign}${Math.abs(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function LineCard({ line, purchases, onDone }) {
  const suggested = line.suggested
  const [pick, setPick] = useState(suggested?.id || '')
  const [retailer, setRetailer] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const act = async (path, payload) => {
    setBusy(true); setErr('')
    try { await api(path, payload || {}); onDone() }
    catch (e) { setErr(e.message); setBusy(false) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '.7rem' }}>
      <div className="row-between" style={{ alignItems: 'flex-start' }}>
        <div>
          <b>{line.description}</b>
          <small style={{ display: 'block' }}>{line.date} · {fmt(line.amount)}</small>
        </div>
        {line.status === 'SUGGESTED' && <span className="pill warn">Possible match · {line.match_score}%</span>}
        {line.status === 'PENDING' && line.match_score >= 35 && <span className="pill info">Weak match · {line.match_score}%</span>}
      </div>
      {suggested && (
        <p className="muted small" style={{ marginTop: '.4rem' }}>
          Looks like <b>{suggested.retailer || 'a purchase'}</b>
          {suggested.date ? ` · ${suggested.date}` : ''}{suggested.total ? ` · ${suggested.currency || ''} ${suggested.total}` : ''}
        </p>
      )}
      <div style={{ display: 'flex', gap: '.5rem', flexWrap: 'wrap', marginTop: '.6rem', alignItems: 'center' }}>
        <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label="Link to purchase" style={{ flex: '1 1 180px' }}>
          <option value="">Link to a purchase…</option>
          {purchases.map((p) => <option key={p.id} value={p.id}>{p.retailer || 'Purchase'}{p.date ? ` · ${p.date}` : ''}{p.total ? ` · ${p.total}` : ''}</option>)}
        </select>
        <Button variant="ghost" loading={busy} disabled={!pick} onClick={() => act(`statements/lines/${line.id}/match/`, { purchase_id: Number(pick) })}>Link</Button>
      </div>
      <div style={{ display: 'flex', gap: '.5rem', flexWrap: 'wrap', marginTop: '.5rem', alignItems: 'center' }}>
        <input value={retailer} onChange={(e) => setRetailer(e.target.value)} placeholder="Retailer name (blank = auto-cleaned)" aria-label="Retailer name" style={{ flex: '1 1 180px' }} />
        <Button loading={busy} onClick={() => act(`statements/lines/${line.id}/promote/`, retailer.trim() ? { retailer_name: retailer.trim() } : {})}>Create purchase</Button>
        <Button variant="ghost" loading={busy} onClick={() => act(`statements/lines/${line.id}/dismiss/`)}>Dismiss</Button>
      </div>
      {err && <p className="err">{err}</p>}
    </Glass>
  )
}

export default function Statements() {
  const [rev, setRev] = useState(0)
  const [sel, setSel] = useState(null)
  const [showAll, setShowAll] = useState(false)
  const [msg, setMsg] = useState('')
  const fileRef = useRef(null)
  const { data: importsData, error } = useFetch(`statements/?r=${rev}`)
  const { data: purchasesData } = useFetch('purchases/')
  const imports = importsData?.results || []
  const currentId = sel || imports[0]?.id
  const { data: linesData } = useFetch(currentId ? `statements/${currentId}/lines/?status=${showAll ? 'all' : 'review'}&r=${rev}` : null)

  const doImport = async () => {
    const file = fileRef.current?.files?.[0]
    if (!file) { setMsg('Choose a statement CSV first (bank app → export/download statement).'); return }
    const fd = new FormData()
    fd.append('file', file)
    try {
      const r = await api('statements/import/', fd)
      setSel(r.id)
      setMsg(`Imported ${r.lines} lines from ${r.source_name}: ${r.suggested} likely purchase match(es), ${r.skipped} row(s) skipped${r.duplicates ? `, ${r.duplicates} duplicate(s) from earlier imports` : ''}. Review each outflow below.`)
      setRev((x) => x + 1)
    } catch (e) { setMsg(e.message) }
  }

  const lines = linesData?.results || []
  return (
    <>
      <div className="head row-between">
        <h1>Statements</h1>
        <Link className="btn ghost" to="/purchases"><span className="btn-in">All purchases</span></Link>
      </div>
      <p className="muted">Bank and card spending, matched against your purchases. Sealit only ever <i>suggests</i> — you link, create, or dismiss each line.</p>
      <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
        <h3>Import a statement</h3>
        <p className="muted small">CSV/TSV export from your bank or card app. Columns Date, Description and Debit/Credit (or Amount + Balance) work best. Re-importing the same statement is safe — duplicates are flagged, not re-added.</p>
        <input ref={fileRef} type="file" accept=".csv,.tsv,.txt,text/csv" />
        <div style={{ marginTop: '.6rem' }}><Button onClick={doImport}>Import statement</Button></div>
        {msg && <p className="muted small" style={{ marginTop: '.5rem' }}>{msg}</p>}
      </Glass>
      {error && <p className="err">{error.message}</p>}
      {importsData && imports.length === 0 && <p className="muted">No statements imported yet.</p>}
      {imports.map((st) => (
        <Glass key={st.id} style={{ padding: '.8rem 1rem', marginBottom: '.5rem', outline: st.id === currentId ? '1px solid var(--accent, #888)' : undefined }}>
          <button className="classic" onClick={() => setSel(st.id)} style={{ textAlign: 'left' }}>
            <b>{st.source_name || 'Statement'}</b>
            <small style={{ display: 'block' }}>
              {st.lines} lines · {st.pending} to review · {st.suggested} likely match(es) · {st.matched + st.promoted} linked · {st.dismissed} dismissed · {st.duplicates} duplicates · {st.inflow} money-in
            </small>
          </button>
        </Glass>
      ))}
      {currentId && (
        <>
          <div className="row-between" style={{ margin: '1rem 0 .5rem' }}>
            <h2>Lines to review</h2>
            <label className="check" style={{ margin: 0 }}>
              <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show all lines
            </label>
          </div>
          {lines.length === 0 && <p className="muted">Nothing waiting here — every outflow is dealt with.</p>}
          {lines.map((line) => (
            <LineCard key={line.id} line={line} purchases={purchasesData?.results || []} onDone={() => setRev((x) => x + 1)} />
          ))}
        </>
      )}
    </>
  )
}
