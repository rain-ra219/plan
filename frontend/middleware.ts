import { NextResponse, type NextRequest } from "next/server";

/**
 * 域名分流：同一个 Next.js 应用（同一个容器端口）承担两种入口。
 *
 *   console.rainsolo.cn  -> 管理台入口，根路径落到 /login?next=/admin
 *   tool.rainsolo.cn     -> 用户问答入口，根路径落到 /chat
 *
 * 只在根路径 "/" 上生效，其余路径（/chat、/admin、/api/*、/_next/*）不受影响，
 * 因此不会出现静态资源被路径前缀拦掉的问题。
 * 非管理员访问 /admin 时，由 AdminConsole 内部按角色回退到 /chat。
 *
 * 去掉这个文件即可恢复"所有域名一律进 /chat"的原始行为。
 */
const ADMIN_HOST_PREFIX = "console.";

export function middleware(request: NextRequest) {
  const host = (request.headers.get("host") || "").split(":")[0].toLowerCase();
  if (!host.startsWith(ADMIN_HOST_PREFIX)) {
    return NextResponse.next();
  }
  const url = request.nextUrl.clone();
  url.pathname = "/login";
  url.search = "?next=%2Fadmin";
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/"]
};
