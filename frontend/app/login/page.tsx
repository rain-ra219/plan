"use client";

import { ArrowRight, Eye, EyeOff, Loader2, LockKeyhole, Sparkles } from "lucide-react";
import { FormEvent, useEffect, useState } from "react";

import { api } from "../lib/api";


type AuthUser = { department?: string; authenticated: boolean; role: "admin" | "user" };
type LoginResponse = { ok: boolean; next: string; user: AuthUser };


function requestedNext(): string {
  if (typeof window === "undefined") return "/chat";
  const value = new URLSearchParams(window.location.search).get("next") || "/chat";
  return value.startsWith("/") && !value.startsWith("//") ? value : "/chat";
}


export default function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    api<AuthUser>("/api/auth/me")
      .then((user) => {
        const next = requestedNext();
        window.location.replace(next === "/trade-inbox" && (user.role === "admin" || user.department === "commerce")
          ? next : user.department ? (next === "/admin?view=account" ? next : "/admin") : user.role === "admin" && next.startsWith("/admin") ? next : "/chat");
      })
      .catch(() => setChecking(false));
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim() || !password || loading) return;
    setLoading(true);
    setError("");
    try {
      const result = await api<LoginResponse>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password, next: requestedNext() })
      });
      window.location.assign(result.next || "/chat");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "登录失败，请稍后再试");
      setLoading(false);
    }
  };

  return (
    <main className="login-shell">
      <section className="login-story">
        <div className="login-brand"><span><Sparkles size={18} /></span>Plan AI</div>
        <div className="login-story-copy">
          <p className="eyebrow">RAG KNOWLEDGE WORKSPACE</p>
          <h1>让知识成为<br />可直接调用的答案。</h1>
          <p>基于企业资料进行检索、引用与回答。每一次对话都有来源，每一份知识都可被管理。</p>
        </div>
        <div className="login-proof">
          <span>01</span><p><strong>资料可追溯</strong>回答同步展示引用文档与原文片段</p>
          <span>02</span><p><strong>权限可管理</strong>普通用户专注问答，管理员维护知识资产</p>
        </div>
      </section>

      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <div className="login-card-icon"><LockKeyhole size={21} /></div>
          <div className="login-card-heading">
            <h2>登录工作台</h2>
            <p>使用管理员分配的账号继续</p>
          </div>
          <label>
            <span>用户名</span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              placeholder="请输入用户名"
              disabled={checking || loading}
              autoFocus
            />
          </label>
          <label>
            <span>密码</span>
            <div className="password-field">
              <input
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                placeholder="请输入密码"
                disabled={checking || loading}
              />
              <button type="button" onClick={() => setShowPassword((value) => !value)} aria-label={showPassword ? "隐藏密码" : "显示密码"}>
                {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </div>
          </label>
          <div className="login-error" role="alert">{error}</div>
          <button className="login-submit" type="submit" disabled={checking || loading || !username.trim() || !password}>
            {checking || loading ? <Loader2 className="spin" size={17} /> : null}
            {checking ? "正在检查登录状态" : loading ? "正在登录" : "进入知识问答"}
            {!checking && !loading ? <ArrowRight size={17} /> : null}
          </button>
          <p className="login-help">账号由管理员创建。如无法登录，请联系管理员重置密码。</p>
        </form>
      </section>
    </main>
  );
}
