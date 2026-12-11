import { useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { animate, motion, useInView, useMotionValue, useSpring } from 'motion/react'

/* Aurora + grid backdrop (CSS only; pauses under reduced motion). */
export function Background() {
  return (
    <div className="bg" aria-hidden="true">
      <i className="blob b1" /><i className="blob b2" /><i className="blob b3" />
      <div className="grid" /><div className="grain" />
    </div>
  )
}

/* Liquid-glass surface with a cursor-following spotlight. */
const tags = {}
const tag = (t) => (tags[t] ||= motion.create(t))

export function Glass({ as: Tag = 'div', className = '', children, ...p }) {
  const ref = useRef(null)
  const move = (e) => {
    const r = ref.current.getBoundingClientRect()
    ref.current.style.setProperty('--mx', `${e.clientX - r.left}px`)
    ref.current.style.setProperty('--my', `${e.clientY - r.top}px`)
  }
  const M = tag(Tag)
  return <M ref={ref} onPointerMove={move} className={`glass ${className}`} {...p}>{children}</M>
}

/* Shimmer button with press feedback. variant: primary | ghost */
export function Button({ variant = 'primary', loading, children, className = '', ...p }) {
  return (
    <motion.button
      whileHover={{ y: -1 }} whileTap={{ scale: 0.97 }}
      transition={{ type: 'spring', stiffness: 500, damping: 30 }}
      className={`btn ${variant} ${className}`} disabled={loading || p.disabled} {...p}
    >
      <span className="btn-in">{loading ? <i className="spin" /> : children}</span>
      {variant === 'primary' && <i className="shimmer" />}
    </motion.button>
  )
}

/* Number that ticks up when scrolled into view. */
export function Counter({ value }) {
  const ref = useRef(null)
  const inView = useInView(ref, { once: true })
  const mv = useMotionValue(0)
  const sp = useSpring(mv, { stiffness: 90, damping: 20 })
  const [n, setN] = useState(0)
  useEffect(() => { if (inView) mv.set(value) }, [inView, value, mv])
  useEffect(() => sp.on('change', (v) => setN(Math.round(v))), [sp])
  return <span ref={ref}>{n}</span>
}

const SHAPE = { ok: '●', warn: '◆', bad: '▲', info: '○', off: '–', unknown: '?' }

/* Coverage meter: animated fill + text, never colour alone. */
export function Meter({ meter }) {
  return (
    <div className="meter">
      <div className="track">
        <motion.i
          className={`fill ${meter.state}`} initial={{ width: 0 }}
          animate={{ width: `${meter.percent}%` }} transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1] }}
        />
      </div>
      <span className={`m-label ${meter.state}`}>{meter.label}</span>
    </div>
  )
}

export function Pill({ w }) {
  const s = { EXPIRED: 'bad', EXPIRING_SOON: 'warn', ACTIVE: 'ok' }[w.status] || 'info'
  return <span className={`pill ${s}`}>{SHAPE[s]} {w.status_label}</span>
}

export const list = { show: { transition: { staggerChildren: 0.06 } } }
export const item = {
  hidden: { opacity: 0, y: 14 },
  show: { opacity: 1, y: 0, transition: { type: 'spring', stiffness: 260, damping: 26 } },
}

export function useFetch(path) {
  const [state, set] = useState({ data: null, error: null })
  useEffect(() => {
    let live = true
    api(path).then((data) => live && set({ data, error: null }), (error) => live && set({ data: null, error }))
    return () => { live = false }
  }, [path])
  return state
}

export { animate }
