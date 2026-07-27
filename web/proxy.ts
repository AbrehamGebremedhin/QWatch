import { NextResponse, type NextRequest } from "next/server";

// §7 route-level guard: cookie PRESENCE only. Removes the "download the bundle, then 401" flash.
// The cookie is httpOnly, so validity is still confirmed server-side on the first data call —
// ponytail: this is a ~10-line UX guard, not the security boundary.
export default function proxy(req: NextRequest) {
  if (req.cookies.has("qw_session")) return NextResponse.next();
  const login = new URL("/login", req.url);
  login.searchParams.set("next", req.nextUrl.pathname + req.nextUrl.search);
  return NextResponse.redirect(login);
}

export const config = { matcher: "/app/:path*" };
