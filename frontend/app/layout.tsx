import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Plan AI · 企业知识助手",
  description: "面向企业知识资料的 RAG 问答与自动化管理平台"
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
