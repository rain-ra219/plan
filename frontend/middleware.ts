import { NextResponse, type NextRequest } from "next/server";

const ADMIN_HOST_PREFIX = "console.";

export function middleware(request: NextRequest) {
  const host = (request.headers.get("host") || "").split(":")[0].toLowerCase();
  // Only a navigation hint. API authentication and authorization stay on the server.
  if (host === "console.rainsolo.cn" && request.method === "GET" &&
      !request.cookies.has("plan_session") && !request.headers.has("rsc") &&
      !process.env.NEXT_PUBLIC_API_BASE && process.env.PLAN_GUEST_PAGE) {
    return new NextResponse(process.env.PLAN_GUEST_PAGE, {headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "private, no-store",
      "X-Plan-Entry": "guest-v1",
      "Vary": "Cookie, RSC",
    }});
  }
  if (request.nextUrl.pathname !== "/" || !host.startsWith(ADMIN_HOST_PREFIX)) {
    return NextResponse.next();
  }
  const url = request.nextUrl.clone();
  if (host === "console.rainsolo.cn" && request.cookies.has("plan_session") && !process.env.NEXT_PUBLIC_API_BASE) {
    url.pathname = "/admin";
    url.search = "";
    return NextResponse.redirect(url);
  }
  url.pathname = "/login";
  url.search = "?next=%2Fadmin";
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/", "/chat", "/admin", "/login"]
};
