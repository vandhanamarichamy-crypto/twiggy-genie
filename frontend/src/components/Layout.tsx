import { Outlet } from 'react-router-dom'
import { CartDrawer } from './CartDrawer'
import { Navbar } from './Navbar'

export function Layout() {
  return (
    <div className="flex min-h-screen flex-col bg-[#FFFBF5]">
      <Navbar />
      <main className="flex-1">
        <Outlet />
      </main>
      <footer className="border-t border-stone-200/80 bg-white/80 py-6 text-center text-xs text-stone-500">
        <div className="mx-auto max-w-7xl px-4">
          Twiggy Genie — Agentic AI Food Ordering Platform (India AI Open Round 2) •
          Powered by LangGraph, FastAPI &amp; Official MCP Streamable HTTP
        </div>
      </footer>
      <CartDrawer />
    </div>
  )
}
