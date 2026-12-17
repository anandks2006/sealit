import { useState } from 'react'
import { motion } from 'motion/react'
import { api } from '../api.js'
import { Button, Glass, item, list, useFetch } from '../ui.jsx'

export default function Notifications() {
  const [rev, setRev] = useState(0)
  const [open, setOpen] = useState(false)
  const { data, error } = useFetch(`notifications/?r=${rev}`)
  const refresh = () => setRev((r) => r + 1)
  if (error) return <p className="err">{error.message}</p>
  if (!data) return <div className="skeleton" />
  return (
    <>
      <div className="head row-between">
        <h1>Notifications{data.unread ? ` (${data.unread} new)` : ''}</h1>
        <span>
          <Button variant="ghost" onClick={async () => { await api('notifications/read-all/', {}); refresh() }}>Mark all read</Button>{' '}
          <Button onClick={() => setOpen((o) => !o)}>{open ? 'Close' : 'New reminder'}</Button>
        </span>
      </div>
      {open && <ReminderForm onDone={() => { setOpen(false); refresh() }} />}
      {data.results.length === 0 && <p className="muted">All clear — warranty and review reminders will appear here.</p>}
      <motion.div key={rev} variants={list} initial="hidden" animate="show" className="stack">
        {data.results.map((n) => (
          <Glass key={n.id} variants={item}>
            <div className="row simple">
              <div>
                <b>{n.title}</b> {!n.read && <span className="pill warn">new</span>}
                <small>{n.type_label}{n.due_date ? ` · due ${n.due_date}` : ''} · {new Date(n.created_at).toLocaleDateString()}{n.message ? ` — ${n.message}` : ''}</small>
              </div>
              {!n.read && <Button variant="ghost" onClick={async () => { await api(`notifications/${n.id}/read/`, {}); refresh() }}>Mark read</Button>}
            </div>
          </Glass>
        ))}
      </motion.div>
    </>
  )
}

function ReminderForm({ onDone }) {
  const [f, setF] = useState({ title: '', message: '', due_date: '', notification_type: 'CUSTOM' })
  const [err, setErr] = useState('')
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    try { await api('notifications/', f); onDone() } catch (x) { setErr(x.message) }
  }
  return (
    <Glass style={{ padding: '1rem', marginBottom: '1rem' }}>
      <form onSubmit={submit}>
        <label>Title<input required value={f.title} onChange={set('title')} /></label>
        <label>Details (optional)<textarea className="paste" value={f.message} onChange={set('message')} /></label>
        <div className="two">
          <label>Due date<input type="date" value={f.due_date} onChange={set('due_date')} /></label>
          <label>Kind<select value={f.notification_type} onChange={set('notification_type')}>
            <option value="CUSTOM">Reminder</option><option value="MAINTENANCE">Maintenance</option>
          </select></label>
        </div>
        {err && <p className="err">{err}</p>}
        <Button type="submit">Save reminder</Button>
      </form>
    </Glass>
  )
}
