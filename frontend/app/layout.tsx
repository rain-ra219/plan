import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Plan AI · 企业工作台",
  description: "AI 小秘、任务协作与企业业务工具"
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
