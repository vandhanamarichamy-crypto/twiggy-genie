import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import {
  BotMessageSquare,
  ClipboardList,
  Home,
  LogOut,
  Menu,
  Moon,
  Search,
  ShoppingBag,
  Sparkles,
  Sun,
  User,
  X,
} from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useCart } from '../context/CartContext'
import { useTheme } from '../context/ThemeContext'
import {
  getLogoDestination,
  getUserDietBadgeLabel,
  isPublicChromePath,
} from '../utils/navigation'

export function Navbar() {
  const { user, logout } = useAuth()
  const { cart, openDrawer } = useCart()
  const { theme, toggleTheme } = useTheme()
  const location = useLocation()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)

  const itemCount = cart?.item_count || 0
  const publicChrome = isPublicChromePath(location.pathname)
  const logoTo = getLogoDestination(location.pathname, Boolean(user))

  const handleLogout = async () => {
    await logout()
    setMobileOpen(false)
    navigate('/')
  }

  // Public landing (/), Login (/login), and Sign Up (/signup) ALWAYS show ONLY:
  // Twiggy Genie logo (linking to /), Login, and Sign Up — even if logged in.
  if (publicChrome) {
    return (
      <header className="sticky top-0 z-40 border-b border-[var(--tg-border)] bg-[var(--tg-bg)]/95 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
          <Link
            to={logoTo}
            className="flex shrink-0 items-center gap-2 font-display text-lg font-extrabold tracking-tight text-stone-900 dark:text-[#F4F4F5]"
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-[#C8102E] to-[#C8102E] text-white shadow-sm">
              <Sparkles className="h-5 w-5" />
            </span>
            <span>
              Twiggy <span className="text-[#C8102E] dark:text-[#F0F0F3]">Genie</span>
            </span>
          </Link>

          <nav className="flex items-center gap-2" aria-label="Public navigation">
            <Link
              to="/login"
              className={`rounded-lg px-3 py-2 text-sm font-semibold transition sm:px-3.5 ${
                location.pathname === '/login'
                  ? 'bg-[#FFF1F3] text-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3]'
                  : 'text-stone-700 hover:bg-[#F5F5F5] dark:text-[#F0F0F3] dark:hover:bg-[#28282F]'
              }`}
            >
              Login
            </Link>
            <Link
              to="/signup"
              className="rounded-xl bg-[#C8102E] px-3.5 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-[#A30D26] sm:px-4 dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
            >
              Sign Up
            </Link>
          </nav>
        </div>
      </header>
    )
  }

  const navItems = user
    ? [
        { to: '/discover', label: 'Discover', icon: Home },
        { to: '/search', label: 'Search', icon: Search },
        { to: '/chat', label: 'Genie AI', icon: BotMessageSquare },
        { to: '/orders', label: 'Orders', icon: ClipboardList },
        { to: '/profile', label: 'Profile', icon: User },
      ]
    : [
        { to: '/search', label: 'Explore', icon: Search },
        { to: '/project-walkthrough', label: 'How It Works', icon: Sparkles },
      ]

  const dietBadge = user ? getUserDietBadgeLabel(user.diet, user.is_vegan) : null

  return (
    <header className="sticky top-0 z-40 border-b border-[var(--tg-border)] bg-[var(--tg-bg)]/95 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4 sm:px-6 lg:px-8">
        <Link
          to={logoTo}
          className="flex shrink-0 items-center gap-2 font-display text-lg font-extrabold tracking-tight text-stone-900 dark:text-[#F4F4F5]"
        >
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-[#C8102E] to-[#C8102E] text-white shadow-sm">
            <Sparkles className="h-5 w-5" />
          </span>
          <span>
            Twiggy <span className="text-[#C8102E] dark:text-[#F0F0F3]">Genie</span>
          </span>
        </Link>

        {/* Desktop navigation */}
        <nav className="hidden items-center gap-0.5 md:flex lg:gap-1" aria-label="Main navigation">
          {navItems.map(({ to, label, icon: Icon }) => {
            const active = location.pathname === to || location.pathname.startsWith(`${to}/`)
            return (
              <Link
                key={to}
                to={to}
                className={`flex shrink-0 items-center gap-1 whitespace-nowrap rounded-lg px-2 py-2 text-xs font-medium transition lg:gap-1.5 lg:px-3 lg:text-sm ${
                  active
                    ? 'bg-[#FFF1F3] text-[#C8102E] dark:bg-[#2C171C] dark:text-[#F0F0F3]'
                    : 'text-stone-600 hover:bg-[#F5F5F5] hover:text-stone-900 dark:hover:bg-[#28282F]'
                }`}
              >
                <Icon className="h-3.5 w-3.5 lg:h-4 lg:w-4" />
                {label}
              </Link>
            )
          })}
        </nav>

        {/* Right actions */}
        <div className="flex shrink-0 items-center gap-1.5 lg:gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            className="flex h-9 w-9 items-center justify-center rounded-xl border border-[var(--tg-border)] bg-[var(--tg-surface)] text-[#C8102E] transition hover:bg-[#F5F5F5] dark:text-[#F0F0F3] dark:hover:bg-[#2E2E36]"
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {theme === 'dark' ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>

          {user && (
            <>
              <span
                className="hidden rounded-full bg-[#FFF1F3] px-2.5 py-1 text-xs font-semibold text-[#C8102E] ring-1 ring-[#C8102E]/30 lg:inline-flex dark:bg-[#2C171C] dark:text-[#FF9AAB]"
                data-testid="nav-diet-badge"
              >
                {dietBadge}
              </span>
              <span
                className="hidden rounded-full bg-[#F5F5F5] px-2.5 py-1 text-xs font-semibold text-[#24171B] ring-1 ring-[var(--tg-border)] lg:inline-flex dark:bg-[#242429] dark:text-[#F0F0F3]"
                data-testid="nav-city-badge"
              >
                {user.city}
              </span>
              <button
                type="button"
                onClick={openDrawer}
                className="relative flex shrink-0 items-center gap-1 rounded-xl bg-[#24171B] px-2.5 py-2 text-xs font-semibold text-white transition hover:bg-[#3A2329] lg:gap-1.5 lg:px-3 lg:text-sm dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
                aria-label="Open cart"
              >
                <ShoppingBag className="h-4 w-4" />
                <span className="hidden lg:inline">Cart</span>
                {itemCount > 0 && (
                  <span className="flex h-5 min-w-5 items-center justify-center rounded-full bg-[#C8102E] px-1 text-xs font-bold text-white">
                    {itemCount}
                  </span>
                )}
              </button>
              <button
                type="button"
                onClick={handleLogout}
                className="hidden items-center gap-1.5 rounded-lg px-2.5 py-2 text-sm font-medium text-stone-600 hover:bg-[#F5F5F5] hover:text-stone-900 md:inline-flex dark:text-[#D4D4DC] dark:hover:bg-[#28282F]"
                aria-label="Logout"
                title="Logout"
              >
                <LogOut className="h-4 w-4" />
                <span className="hidden xl:inline">Logout</span>
              </button>
            </>
          )}

          {!user && (
            <div className="hidden items-center gap-2 md:flex">
              <Link
                to="/login"
                className="rounded-lg px-3.5 py-2 text-sm font-semibold text-stone-700 hover:bg-[#F5F5F5] dark:text-[#F0F0F3] dark:hover:bg-[#28282F]"
              >
                Login
              </Link>
              <Link
                to="/signup"
                className="rounded-xl bg-[#C8102E] px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-[#A30D26] dark:bg-[#C8102E] dark:hover:bg-[#A30D26]"
              >
                Sign Up
              </Link>
            </div>
          )}

          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            className="rounded-lg p-2 text-stone-700 hover:bg-[#F5F5F5] md:hidden dark:text-[#F0F0F3] dark:hover:bg-[#28282F]"
            aria-label="Toggle menu"
          >
            {mobileOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>
      </div>

      {/* Mobile menu */}
      {mobileOpen && (
        <div className="border-t border-[var(--tg-border)] bg-[var(--tg-surface)] px-4 py-3 md:hidden">
          <div className="flex flex-col gap-1">
            {user && (
              <div className="mb-2 flex flex-wrap gap-2 px-1">
                <span className="rounded-full bg-[#FFF1F3] px-2.5 py-1 text-xs font-semibold text-[#C8102E] ring-1 ring-[#C8102E]/30 dark:bg-[#2C171C] dark:text-[#FF9AAB]">
                  {dietBadge}
                </span>
                <span className="rounded-full bg-[#F5F5F5] px-2.5 py-1 text-xs font-semibold text-[#24171B] ring-1 ring-[var(--tg-border)] dark:bg-[#242429] dark:text-[#F0F0F3]">
                  {user.city}
                </span>
              </div>
            )}
            {navItems.map(({ to, label, icon: Icon }) => (
              <Link
                key={to}
                to={to}
                onClick={() => setMobileOpen(false)}
                className="flex items-center gap-2 rounded-lg px-3 py-2.5 text-sm font-medium text-stone-700 hover:bg-[#FFF1F3]/60 hover:text-[#C8102E] dark:text-[#F0F0F3] dark:hover:bg-[#2E2E36]"
              >
                <Icon className="h-4 w-4" />
                {label}
              </Link>
            ))}
            {user ? (
              <button
                type="button"
                onClick={handleLogout}
                className="flex items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm font-medium text-rose-600 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/40"
              >
                <LogOut className="h-4 w-4" />
                Logout ({user.name})
              </button>
            ) : (
              <div className="mt-2 flex gap-2">
                <Link
                  to="/login"
                  onClick={() => setMobileOpen(false)}
                  className="flex-1 rounded-lg border border-[var(--tg-border-strong)] py-2 text-center text-sm font-semibold text-stone-800 dark:text-[#F0F0F3]"
                >
                  Login
                </Link>
                <Link
                  to="/signup"
                  onClick={() => setMobileOpen(false)}
                  className="flex-1 rounded-lg bg-[#C8102E] py-2 text-center text-sm font-semibold text-white dark:bg-[#C8102E]"
                >
                  Sign Up
                </Link>
              </div>
            )}
          </div>
        </div>
      )}
    </header>
  )
}
