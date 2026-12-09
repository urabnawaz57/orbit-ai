import { NextResponse, type NextRequest } from "next/server";
const PUBLIC = ["/login", "/terms", "/privacy", "/disclaimer", "/verify"];
function hasSession(req: NextRequest): boolean {
  return req.cookies.getAll().some((c) => c.name.includes("auth-token") && !!c.value && c.value.length > 20);
}
export function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  const isPublic = PUBLIC.some((p) => pathname === p || pathname.startsWith(p + "/"));
  const logged = hasSession(req);
  if (isPublic) {
    if (pathname === "/login" && logged) return NextResponse.redirect(new URL("/dashboard", req.url));
    return NextResponse.next();
  }
  if (!logged) {
    const url = req.nextUrl.clone();
    url.pathname = "/login";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}
export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
