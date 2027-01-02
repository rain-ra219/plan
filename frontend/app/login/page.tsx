"use client";

import "./login.css";
import { ArrowRight, Eye, EyeOff, Loader2, LockKeyhole, Sparkles } from "lucide-react";
import { FormEvent, useEffect, useState } from "react";

import { api } from "../lib/api";


type AuthUser = { department?: string; authenticated: boolean; role: "admin" | "user" };
type LoginResponse = { ok: boolean; next: string; user: AuthUser };


function requestedNext(): string {
  if (typeof window === "undefined") return "/admin";
  const value = new URLSearchParams(window.location.search).get("next") || "/admin";
  return /^\/(chat|admin)(\?|$)/.test(value) ? value : "/admin";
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
      .then(() => {
        const next = requestedNext();
        window.location.replace(next);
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
      window.location.assign(result.next || "/admin");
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
          <h1>把工作交给小秘</h1>
          <p>安排任务，跟进进度，随时查看团队成果。</p>
        </div>
        <div className="plan-art" aria-hidden="true"></div>
      </section>

      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <div className="login-card-icon"><LockKeyhole size={21} /></div>
          <div className="login-card-heading">
            <h2>欢迎登录</h2>
            <p>使用你的 Plan AI 账号进入工作台</p>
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
            {checking ? "正在检查登录状态" : loading ? "正在登录" : "进入工作台"}
            {!checking && !loading ? <ArrowRight size={17} /> : null}
          </button>
          <p className="login-help">账号由管理员创建。如无法登录，请联系管理员重置密码。</p>
        </form>
      </section>
    </main>
  );
}
