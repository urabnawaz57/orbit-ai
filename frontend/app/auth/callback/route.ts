import { createServerClient } from '@supabase/ssr'
import { cookies } from 'next/headers'
import { NextResponse } from 'next/server'

export async function GET(request: Request) {
  const { searchParams, origin } = new URL(request.url)
  const code = searchParams.get('code')
  let next = searchParams.get('next') ?? '/dashboard'
  if (next.startsWith('http') || next.startsWith('//')) next = '/dashboard'
  if (code) {
    const cookieStore = await cookies()
    const supabase = createServerClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!, {
        cookies: {
          getAll() { return cookieStore.getAll() },
          setAll(cookiesToSet) {
            try { cookiesToSet.forEach(({ name, value, options }) => cookieStore.set(name, value, options)) } 
            catch (error) { console.error("Failed to set cookies:", error) }
          },
        },
    })
    const { error } = await supabase.auth.exchangeCodeForSession(code)
    if (!error) {
      const { data: { user } } = await supabase.auth.getUser()
      if (user?.email_confirmed_at) return NextResponse.redirect(`${origin}${next}`)
      const email = encodeURIComponent(user?.email || "")
      return NextResponse.redirect(`${origin}/login?verify=1&email=${email}`)
    }
  }
  return NextResponse.redirect(`${origin}/login?error=auth_failed`)
}
