import { useState } from 'react'
import { Glass, useFetch } from '../ui.jsx'

const MONTHS = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D']

export default function Report() {
  const [year, setYear] = useState('')
  const { data, error } = useFetch(`reports/?year=${year}`)
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <div className="head row-between">
        <h1>Year in review</h1>
        {data.years.length > 0 && (
          <select aria-label="Year" value={data.year} onChange={(e) => setYear(e.target.value)}>
            {data.years.map((y) => <option key={y}>{y}</option>)}
          </select>
        )}
      </div>
      {data.currencies.length === 0 && <p className="muted">Nothing recorded for {data.year}.</p>}
      {data.currencies.map((c) => {
        const max = Math.max(...c.months.map(Number), 1)
        return (
          <Glass key={c.currency} style={{ padding: '1rem', marginBottom: '1rem' }}>
            <h3>{c.currency}</h3>
            <p><b>{c.spent}</b> spent across {c.purchases} purchase{c.purchases === 1 ? '' : 's'}
              {Number(c.repairs) > 0 && <> · <b>{c.repairs}</b> on repairs and servicing</>}</p>
            <div style={{ display: 'flex', alignItems: 'flex-end', gap: 4, height: 64 }} role="img" aria-label="Spend by month">
              {c.months.map((m, i) => (
                <div key={i} style={{ flex: 1, textAlign: 'center' }} title={`${MONTHS[i]}: ${m}`}>
                  <div style={{ height: Math.max(2, (Number(m) / max) * 52), background: 'var(--accent, #f5c518)', borderRadius: 3 }} />
                  <small>{MONTHS[i]}</small>
                </div>
              ))}
            </div>
            {c.top_retailers.map((r) => <div key={r.name} className="row simple"><b>{r.name}</b><span className="muted">{r.total}</span></div>)}
          </Glass>
        )
      })}
      <p className="muted small">{data.claims.opened} warranty claim{data.claims.opened === 1 ? '' : 's'} opened, {data.claims.resolved} resolved in {data.year}. Totals are per currency; nothing is converted.</p>
    </>
  )
}
