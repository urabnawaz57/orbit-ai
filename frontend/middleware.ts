import { NextResponse, type NextRequest } from 'next/server'
import { updateSession } from './utils/supabase/middleware'

export async function middleware(request: NextRequest) {
  const { supabaseResponse, user } = await updateSession(request)
  const isDev = process.env.NODE_ENV === 'development'
  if (isDev) console.log('[DEV MODE] Bypassing auth')

  const path = request.nextUrl.pathname
  if (path.startsWith('/admin')) {
    if (user?.email !== process.env.NEXT_PUBLIC_ADMIN_EMAIL) {
      const url = request.nextUrl.clone(); url.pathname = '/dashboard'; return NextResponse.redirect(url)
    }
  }
  const protectedRoutes = ['/dashboard', '/ai-docs', '/compliance', '/profile', '/settings']
  const authRoutes = ['/login', '/']
  const isProtectedRoute = protectedRoutes.some(route => path.startsWith(route))
  const isAuthRoute = authRoutes.includes(path)

  if (isProtectedRoute && !user && !isDev) {
    const url = request.nextUrl.clone(); url.pathname = '/login'; return NextResponse.redirect(url)
  }
  if (isAuthRoute && user) {
    const url = request.nextUrl.clone(); url.pathname = '/dashboard'; return NextResponse.redirect(url)
  }
  return supabaseResponse
}
export const config = { matcher: ['/((?!api|_next/static|_next/image|favicon.ico).*)'] }
