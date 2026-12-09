import { NextResponse, type NextRequest } from 'next/server'
import { updateSession } from './utils/supabase/middleware'

export async function middleware(request: NextRequest) {
  // 1. Supabase session update karein (Hamesha chalega)
  const { supabaseResponse, user } = await updateSession(request)

  const path = request.nextUrl.pathname
  const hostname = request.nextUrl.hostname

  // 2. LOCAL BYPASS LOGIC: Agar localhost ya 127.0.0.1 par hain, to auth check skip karein
  const isLocalhost = hostname === 'localhost' || hostname === '127.0.0.1'
  if (isLocalhost) {
    console.log('[LOCAL DEV] Bypassing authentication checks for easy testing.');
    return supabaseResponse; // Yahan se wapas chale jayenge, login nahi mangega
  }

  // 3. PRODUCTION SECURITY: Agar live hain (Render/Vercel), to yeh neeche ka code chalega
  const protectedRoutes = ['/dashboard', '/ai-docs', '/compliance', '/profile', '/settings', '/billing']
  const authRoutes = ['/login', '/']
  const adminRoutes = ['/admin']

  const isProtectedRoute = protectedRoutes.some(route => path.startsWith(route))
  const isAuthRoute = authRoutes.includes(path)
  const isAdminRoute = adminRoutes.some(route => path.startsWith(route))

  // 4. Admin Email Check (Sirf specific email ko admin panel ki ijazat hogi)
  if (isAdminRoute) {
    if (user?.email !== process.env.NEXT_PUBLIC_ADMIN_EMAIL) {
      const url = request.nextUrl.clone()
      url.pathname = '/dashboard'
      return NextResponse.redirect(url)
    }
  }

  // 5. If not logged in and trying to access a protected route -> /login
  if ((isProtectedRoute || isAdminRoute) && !user) {
    const url = request.nextUrl.clone()
    url.pathname = '/login'
    return NextResponse.redirect(url)
  }

  // 6. If logged in and trying to access login or landing page -> /dashboard
  if (isAuthRoute && user) {
    const url = request.nextUrl.clone()
    url.pathname = '/dashboard'
    return NextResponse.redirect(url)
  }

  return supabaseResponse
}

export const config = {
  matcher: ['/((?!api|_next/static|_next/image|favicon.ico).*)']
}
