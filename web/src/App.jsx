import { useEffect, useState } from 'react'
import { NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import { api } from './api.js'
import { Background, Button } from './ui.jsx'
import Login from './pages/Login.jsx'
import Today from './pages/Today.jsx'
import { Products, ProductDetail } from './pages/Products.jsx'
import Warranties from './pages/Warranties.jsx'
import { Evidence, Scan, Review } from './pages/Evidence.jsx'

const NAV = [['/', 'Today', 'M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z'],
  ['/products', 'Products', 'M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10'],
  ['/warranties', 'Warranties', 'M12 2l8 3v6c0 5-3.4 8.6-8 10-4.6-1.4-8-5-8-10V5zM8.5 12l2.5 2.5 4.5-5'],
  ['/evidence', 'Receipts', 'M6 2h12v20l-3-2-3 2-3-2-3 2zM9 7h6M9 11h6M9 15h4']]

const Icon = ({ d }) => (
  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
)

export default function App() {
  const [user, setUser] = useState(undefined) // undefined = loading
  const loc = useLocation()
  useEffect(() => { api('session/').then((d) => setUser(d.user), () => setUser(null)) }, [])

  if (user === undefined) return <><Background /><div className="boot"><i className="spin big" /></div></>
  if (!user) return <><Background /><Login onLogin={setUser} /></>

  const out = async () => { await api('logout/', {}); setUser(null) }
  return (
    <>
      <Background />
      <div className="shell">
        <aside className="side">
          <div className="brand"><Icon d="M12 2l8 3v6c0 5-3.4 8.6-8 10-4.6-1.4-8-5-8-10V5zM8.5 12l2.5 2.5 4.5-5" /> Sealit</div>
          <nav>
            {NAV.map(([to, label, d]) => (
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
            <a className="classic" href="/">Classic view →</a></div>
        </aside>
        <main className="main">
          <AnimatePresence mode="wait">
            <motion.div key={loc.pathname} initial={{ opacity: 0, y: 12, filter: 'blur(6px)' }}
              animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }} exit={{ opacity: 0, y: -8, filter: 'blur(4px)' }}
              transition={{ duration: 0.28, ease: [0.22, 1, 0.36, 1] }}>
              <Routes location={loc}>
                <Route path="/" element={<Today user={user} />} />
                <Route path="/products" element={<Products />} />
                <Route path="/products/:id" element={<ProductDetail />} />
                <Route path="/warranties" element={<Warranties />} />
                <Route path="/evidence" element={<Evidence />} />
                <Route path="/evidence/new" element={<Scan />} />
                <Route path="/evidence/:id" element={<Review />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </motion.div>
          </AnimatePresence>
        </main>
        <nav className="tabs">
          {NAV.map(([to, label, d]) => (
            <NavLink key={to} to={to} end={to === '/'} className="tab"><Icon d={d} /><span>{label}</span></NavLink>
          ))}
        </nav>
      </div>
    </>
  )
}
