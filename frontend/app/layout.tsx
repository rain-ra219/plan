import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Plan AI · 企业知识助手",
  description: "面向企业知识资料的 RAG 问答与自动化管理平台"
};

// Start the two existing reads while the framework downloads. Keep responses
// on this document only, consume each once and never reuse them on rechecks.
const startAccess = `(() => {
  if (location.hostname !== "console.rainsolo.cn" || !AbortSignal.timeout || window.planReadsStarted) return;
  const access = location.pathname === "/chat" ? "/api/chat/access"
    : location.pathname === "/admin" ? "/api/auth/capabilities" : "";
  if (!access) return;
  const reads = new Map();
  window.planInitialReads = reads;
  for (const path of ["/api/auth/me", access]) {
    reads.set(path, fetch(path, {
      credentials: "include", cache: "no-store", headers: {"Content-Type":"application/json"},
      signal: AbortSignal.timeout(15000)
    }).catch(() => null));
  }
  setTimeout(() => reads.clear(), 15000);
})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      {!process.env.NEXT_PUBLIC_API_BASE && <head><script type="module" async dangerouslySetInnerHTML={{__html:startAccess}} /></head>}
      <body>{children}</body>
    </html>
  );
}
