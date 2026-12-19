import { useEffect, useState } from 'react'
import { NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { api } from './api.js'
import { Background, Button } from './ui.jsx'
import Login, { ResetPassword } from './pages/Login.jsx'
import Today from './pages/Today.jsx'
import { Products, ProductDetail } from './pages/Products.jsx'
import Warranties from './pages/Warranties.jsx'
import { Evidence, Scan, Review } from './pages/Evidence.jsx'
import { Purchases, PurchaseDetail } from './pages/Purchases.jsx'
import Statements from './pages/Statements.jsx'
import Service from './pages/Service.jsx'
import Ownership from './pages/Ownership.jsx'
import PassportPage, { PublicPassport, ReceivedPassport } from './pages/Passport.jsx'
import Sharing from './pages/Sharing.jsx'
import Gmail from './pages/Gmail.jsx'
import Notifications from './pages/Notifications.jsx'
import Settings from './pages/Settings.jsx'
import { ClaimPage } from './pages/Claims.jsx'
import Search from './pages/Search.jsx'
import Report from './pages/Report.jsx'

const NAV = [['/', 'Today', 'M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z'],
  ['/search', 'Search', 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5'],
  ['/products', 'Products', 'M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10'],
  ['/warranties', 'Warranties', 'M12 2l8 3v6c0 5-3.4 8.6-8 10-4.6-1.4-8-5-8-10V5zM8.5 12l2.5 2.5 4.5-5'],
  ['/evidence', 'Receipts', 'M6 2h12v20l-3-2-3 2-3-2-3 2zM9 7h6M9 11h6M9 15h4'],
  ['/purchases', 'Purchases', 'M6 3h12v18l-2-1.5L14 21l-2-1.5L10 21l-2-1.5L6 21zM9 8h6M9 12h6'],
  ['/statements', 'Statements', 'M3 21h18M5 21v-10M9.67 21v-10M14.33 21v-10M19 21v-10M2.5 8l9.5-5 9.5 5z'],
  ['/service', 'Service', 'M14.7 6.3a4.5 4.5 0 0 0-5.9 5.4L3 17.5V21h3.5l5.8-5.8A4.5 4.5 0 0 0 17.7 9.3l-2.6 2.6-2.6-.6-.6-2.6z'],
  ['/report', 'Report', 'M4 20V10M10 20V4M16 20v-7M22 20H2'],
  ['/ownership', 'Ownership', 'M16 4h5v5M21 4l-9 9M10 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5'],
  ['/sharing', 'Sharing', 'M8.6 12.6a3.5 3.5 0 0 1 0-1.2l8-4.6a3.5 3.5 0 1 1 .9 1.6l-8 4.6a3.5 3.5 0 0 1-.9-.4zm0 0a3.5 3.5 0 1 0 0 6.8 3.5 3.5 0 0 0 0-6.8z'],
  ['/gmail', 'Gmail', 'M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zm0 0l8 6 8-6'],
  ['/notifications', 'Alerts', 'M18 9a6 6 0 1 0-12 0c0 6-2.5 7-2.5 7h17S18 15 18 9zM10 20a2.2 2.2 0 0 0 4 0'],
  ['/settings', 'Settings', 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7-3a7 7 0 0 0-.1-1.2l2-1.5-2-3.4-2.3 1a7 7 0 0 0-2-1.2L14.2 3h-4L9.8 5.7a7 7 0 0 0-2 1.2l-2.3-1-2 3.4 2 1.5A7 7 0 0 0 5.4 12c0 .4 0 .8.1 1.2l-2 1.5 2 3.4 2.3-1a7 7 0 0 0 2 1.2l.4 2.7h4l.4-2.7a7 7 0 0 0 2-1.2l2.3 1 2-3.4-2-1.5c.1-.4.1-.8.1-1.2z'],
]
const TABS = NAV.filter(([to]) => ['/', '/products', '/evidence', '/warranties', '/settings'].includes(to))

const Icon = ({ d }) => (
  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
)

export default function App() {
  const [user, setUser] = useState(undefined) // undefined = loading
  const [acting, setActing] = useState(null) // owner whose registry we are viewing as a household member
  const loc = useLocation()
  const nav = useNavigate()
  const [installEvt, setInstallEvt] = useState(null)
  useEffect(() => { api('session/').then((d) => { setUser(d.user); setActing(d.acting_as) }, () => setUser(null)) }, [])
  useEffect(() => {
    const onInstall = (e) => { e.preventDefault(); setInstallEvt(e) }
    window.addEventListener('beforeinstallprompt', onInstall)
    return () => window.removeEventListener('beforeinstallprompt', onInstall)
  }, [])
  useEffect(() => {
    if (!user) return
    const onKey = (e) => {
      const t = e.target
      if (t && t.closest && t.closest('input,textarea,select,[contenteditable]')) return
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); nav('/search'); return }
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const k = e.key.toLowerCase()
      if (k === 'n') nav('/evidence/new')
      else if (k === 'p') nav('/products')
      else if (k === 't') nav('/')
      else if (k === 'w') nav('/warranties')
      else if (k === '/') { e.preventDefault(); nav('/search') }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [user, nav])
  useEffect(() => {
    if (!user) return
    const onPaste = async (e) => {
      const files = [...(e.clipboardData?.files || [])]
      if (!files.length) return
      const t = e.target
      const inEditable = t && t.closest && t.closest('input,textarea,select,[contenteditable]')
      if (inEditable && e.clipboardData.getData('text')) return  // normal text paste
      if (!window.confirm(`Add ${files.length} pasted file(s) as receipt evidence?`)) return
      e.preventDefault()
      const fd = new FormData()
      files.forEach((f) => fd.append('files', f))
      fd.append('title', 'Pasted screenshot')
      try {
        const ev = await api('evidence/', fd)
        nav(`/evidence/${ev.id}`)
      } catch (x) { alert(x.message) }
    }
    document.addEventListener('paste', onPaste)
    return () => document.removeEventListener('paste', onPaste)
  }, [user, nav])
  const doInstall = async () => {
    if (!installEvt) return
    installEvt.prompt()
    await installEvt.userChoice
    setInstallEvt(null)
  }

  const isPublic = loc.pathname.startsWith('/s/') || loc.pathname === '/reset-password'
  if (isPublic) {
    return (
      <>
        <Background />
        <Routes>
          <Route path="/s/:token" element={<PublicPassport />} />
          <Route path="/reset-password" element={<ResetPassword />} />
        </Routes>
      </>
    )
  }

  if (user === undefined) return <><Background /><div className="boot"><i className="spin big" /></div></>
  if (!user) return <><Background /><Login onLogin={setUser} /></>

  const leave = async () => { await api('household/switch/', { owner_id: null }); window.location.assign('/') }
  const ACTING_OK = new Set(['/', '/search', '/report', '/products', '/warranties', '/evidence', '/purchases', '/service'])
  const out = async () => { await api('logout/', {}); setUser(null) }
  return (
    <>
      <Background />
      <div className="shell">
        <aside className="side">
          <div className="brand"><Icon d="M12 2l8 3v6c0 5-3.4 8.6-8 10-4.6-1.4-8-5-8-10V5zM8.5 12l2.5 2.5 4.5-5" /> Sealit</div>
          <nav>
            {NAV.filter(([to]) => !acting || ACTING_OK.has(to)).map(([to, label, d]) => (
              <NavLink key={to} to={to} end={to === '/'} className="nav">
                {({ isActive }) => (<>
                  {isActive && <motion.i layoutId="pill" className="nav-pill" transition={{ type: 'spring', stiffness: 400, damping: 34 }} />}
                  <span className="nav-in"><Icon d={d} />{label}</span>
                </>)}
              </NavLink>
            ))}
          </nav>
          <div className="who"><b>{user.name}</b><span>{user.email}</span>
            <Button variant="ghost" onClick={out}>Log out</Button>
            {installEvt && <Button variant="ghost" onClick={doInstall}>Install app</Button>}
          </div>
        </aside>
        <main className="main">
          {acting && <p className="hint" role="status">Viewing {acting.name}&apos;s registry as a household member. <button className="classic" onClick={leave}>Switch back</button></p>}
          <AnimatePresence mode="wait">
            <motion.div key={loc.pathname} initial={{ opacity: 0, y: 12, filter: 'blur(6px)' }}
              animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
              transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}>
              <Routes location={loc}>
                <Route path="/" element={<Today user={user} />} />
                <Route path="/search" element={<Search />} />
                <Route path="/report" element={<Report />} />
                <Route path="/products" element={<Products />} />
                <Route path="/products/:id" element={<ProductDetail />} />
                <Route path="/products/:id/passport" element={<PassportPage />} />
                <Route path="/warranties" element={<Warranties />} />
                <Route path="/claims/:id" element={<ClaimPage />} />
                <Route path="/evidence" element={<Evidence />} />
                <Route path="/evidence/new" element={<Scan />} />
                <Route path="/evidence/:id" element={<Review />} />
                <Route path="/purchases" element={<Purchases />} />
                <Route path="/purchases/:id" element={<PurchaseDetail />} />
                <Route path="/statements" element={<Statements />} />
                <Route path="/service" element={<Service />} />
                <Route path="/ownership" element={<Ownership />} />
                <Route path="/sharing" element={<Sharing />} />
                <Route path="/shared/:id" element={<ReceivedPassport />} />
                <Route path="/gmail" element={<Gmail />} />
                <Route path="/notifications" element={<Notifications />} />
                <Route path="/settings" element={<Settings user={user} onDeleted={() => setUser(null)} />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </motion.div>
          </AnimatePresence>
        </main>
        {loc.pathname !== '/evidence/new' && (
          <NavLink className="fab" to="/evidence/new" aria-label="Scan a receipt" title="Scan a receipt (N)">+</NavLink>
        )}
        <nav className="tabs">
          {TABS.filter(([to]) => !acting || ACTING_OK.has(to)).map(([to, label, d]) => (
            <NavLink key={to} to={to} end={to === '/'} className="tab"><Icon d={d} /><span>{label}</span></NavLink>
          ))}
        </nav>
      </div>
    </>
  )
}
