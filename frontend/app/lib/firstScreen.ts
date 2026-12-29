import "server-only";
import { cookies, headers } from "next/headers";

// Only fixed, same-application reads are permitted here. API handlers always
// validate the session and department. Never share private data across requests.
export async function firstScreen(area: "chat" | "admin", products = false) {
  if (process.env.NEXT_PUBLIC_API_BASE || (await headers()).get("host")?.split(":")[0] !== "console.rainsolo.cn") return;
  const session = (await cookies()).get("plan_session");
  if (!session?.value) return;
  const origin = process.env.BACKEND_INTERNAL_URL || "http://backend:8000";
  const read = async (path: string) => {
    try {
      const response = await fetch(origin + path, {
        cache: "no-store", redirect: "error", signal: AbortSignal.timeout(3000),
        headers: {cookie: "plan_session=" + encodeURIComponent(session.value)}
      });
      if (response.ok) return await response.json();
    } catch { /* The browser can still load the original endpoint. */ }
    return undefined;
  };
  const [identity, data] = await Promise.all([
    read(area === "chat" ? "/api/chat/access?initial=true" : "/api/auth/capabilities?initial=true"),
    area === "chat" ? read("/api/chat/sessions?page=true")
      : products ? read("/api/products?internal=true&previews=true") : undefined
  ]);
  if (!identity?.user?.authenticated || !identity.access) return;
  return { user: identity.user, access: identity.access, data, at: Date.now() };
}
