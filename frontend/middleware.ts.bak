import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { jwtVerify } from 'jose';

const JWT_SECRET = new TextEncoder().encode(process.env.JWT_SECRET || "super-secret-enterprise-jwt-key");

export async function middleware(request: NextRequest) {
  // Intercept all /admin routes
  if (request.nextUrl.pathname.startsWith('/admin')) {
    
    // Look for the HttpOnly Cookie we set during login
    const token = request.cookies.get('admin_token')?.value;

    if (!token) {
      return NextResponse.redirect(new URL('/login', request.url));
    }

    try {
      // Verify JWT Signature
      const { payload } = await jwtVerify(token, JWT_SECRET);
      
      // Verify Role
      if (payload.role !== "superadmin") {
        return NextResponse.redirect(new URL('/login', request.url));
      }
      
    } catch (error) {
      // Invalid or expired token
      return NextResponse.redirect(new URL('/login', request.url));
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: ['/admin/:path*'],
};
