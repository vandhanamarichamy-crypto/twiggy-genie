export const PUBLIC_CHROME_PATHS = new Set(['/', '/login', '/signup'])

export function isPublicChromePath(pathname: string): boolean {
  const normalized = pathname.length > 1 ? pathname.replace(/\/+$/, '') : pathname
  return PUBLIC_CHROME_PATHS.has(normalized || '/')
}

export function getLogoDestination(pathname: string, isAuthenticated: boolean): string {
  if (isPublicChromePath(pathname)) {
    return '/'
  }
  return isAuthenticated ? '/discover' : '/'
}

export function getUserDietBadgeLabel(diet?: string | null, isVegan?: boolean): string {
  if (isVegan) return 'VEGAN'
  return (diet || 'veg').toUpperCase()
}
