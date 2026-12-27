import { Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { isPublicChromePath } from '../utils/navigation'
import { CartDrawer } from './CartDrawer'
import { Navbar } from './Navbar'
import { ReplaceCartModal } from './ReplaceCartModal'

export function Layout() {
  const { user } = useAuth()
  const location = useLocation()
  const showCartDrawer = Boolean(user && !isPublicChromePath(location.pathname))

  return (
    <div className="flex min-h-screen flex-col bg-[var(--tg-bg)] text-[var(--tg-text)] transition-colors duration-200">
      <Navbar />
      <main className="flex-1">
        <Outlet />
      </main>
      <footer className="border-t border-[var(--tg-border)] bg-[var(--tg-surface)]/80 py-6 text-center text-xs text-[var(--tg-text-muted)]">
        <div className="mx-auto max-w-7xl px-4">
          Twiggy Genie — Agentic AI Food Ordering Platform • Powered by LangGraph, Gemini, FastAPI
          &amp; Official MCP Streamable HTTP
        </div>
      </footer>
      {showCartDrawer && <CartDrawer />}
      <ReplaceCartModal />
    </div>
  )
}
