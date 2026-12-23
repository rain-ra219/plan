"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Bot, Headphones, MessageSquarePlus, Send, BookOpen, ShieldCheck } from "lucide-react";
import { api } from "../lib/api";

type Article = { id: string; title: string; answer: string; version: number };
type Session = { id: string; customer: string; status: string; reason: string; owner: string; revision: number; processing?: boolean; messages?: Message[] };
type Message = { id: string; role: string; content: string; created_at: string; evidence: { articles?: Article[]; score?: number; model?: string; policy_version?: string } };
type Overview = { shop: string; model: string; model_ready: boolean; rules: string[]; articles: Article[]; sessions: Session[]; waiting_count: number; viewer_id: string; sessions_total: number; status_filter: string; offset: number; page_size: number; has_more: boolean };
const labels: Record<string, string> = { bot: "AI 接待中", waiting: "等待人工", human: "人工接待中", closed: "已结束" };
const roles: Record<string, string> = { customer: "模拟顾客", ai: "AI 自动回复", human: "人工客服", system: "系统记录" };
const samples = ["一般多久发货？", "晴空随行杯的容量和材质是什么？", "如何申请退换货？", "我要找人工客服", "我的订单怎么还没发货？", "这个杯子有检测认证吗？"];

export function SupportView({ initialFilter = "all", visible=true }: { initialFilter?: "all" | "waiting"; visible?:boolean }) {
  const [data, setData] = useState<Overview | null>(null);
  const [selected, setSelected] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [customer, setCustomer] = useState("");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<string>(initialFilter);
  const [offset, setOffset] = useState(0);
  const selectedRef = useRef(selected);
  const filterRef = useRef(filter);
  const offsetRef = useRef(offset);
  const refreshVersion = useRef(0);
  const retry = useRef<{ sid: string; content: string; id: string } | null>(null);
  const transcript = useRef<HTMLDivElement>(null);
  selectedRef.current = selected;
  filterRef.current = filter;
  offsetRef.current = offset;

  const refresh = useCallback(async () => {
    const status = filterRef.current, start = offsetRef.current, version = ++refreshVersion.current;
    const overview = await api<Overview>(`/api/support/overview?status=${encodeURIComponent(status)}&offset=${start}`);
    if (version !== refreshVersion.current || status !== filterRef.current || start !== offsetRef.current) return;
    setData(overview);
    const sid = selectedRef.current;
    if (sid) {
      const detail = await api<Session>(`/api/support/sessions/${sid}`);
      if (selectedRef.current === sid) setSession(previous => previous?.id === sid && previous.revision > detail.revision ? previous : detail);
    }
  }, []);

  useEffect(() => {
    if (!visible) return;
    let alive = true;
    const tick = () => { if (alive) void refresh().catch(e => { if (alive) setError(String(e.message || e)); }); };
    const timer = window.setInterval(tick, 5000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [visible,refresh]);
  useEffect(() => {setFilter(initialFilter);setOffset(0);},[initialFilter]);
  useEffect(() => { setSession(null); setCustomer(""); setReply(""); }, [selected]);
  useEffect(() => { if(visible) void refresh().catch(e => setError(e.message)); }, [visible,selected, filter, offset, refresh]);
  useEffect(() => { const el = transcript.current; if (el) el.scrollTop = el.scrollHeight; }, [session?.messages?.length]);

  function showQueue(status: string, start = 0) {
    filterRef.current = status; offsetRef.current = start;
    setFilter(status); setOffset(start);
  }

  async function create() {
    setBusy(true); setError("");
    try {
      const result = await api<Session>("/api/support/sessions", { method: "POST", body: JSON.stringify({ customer: `模拟顾客 ${new Date().toLocaleTimeString("zh-CN")}` }) });
      selectedRef.current = result.id; setSelected(result.id); setSession(result); showQueue("all");
      await refresh();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function sendCustomer() {
    const content = customer.trim(), sid = selected;
    if (!content || !sid) return;
    setBusy(true); setError("");
    if (!retry.current || retry.current.sid !== sid || retry.current.content !== content) retry.current = { sid, content, id: crypto.randomUUID() };
    try {
      const result = await api<Session>(`/api/support/sessions/${sid}/messages`, { method: "POST", body: JSON.stringify({ content, request_id: retry.current.id }) });
      if (selectedRef.current === sid) { setSession(result); setCustomer(""); }
      retry.current = null;
      await refresh();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }

  async function act(action: string) {
    if (!session) return;
    const sid = session.id;
    setBusy(true); setError("");
    try {
      const result = await api<Session>(`/api/support/sessions/${sid}/actions`, { method: "POST", body: JSON.stringify({ action, revision: session.revision, content: action === "reply" ? reply.trim() : "" }) });
      if (selectedRef.current === sid) { setSession(result); if (action === "reply") setReply(""); }
      await refresh();
    } catch (e) { setError((e as Error).message); await refresh().catch(() => {}); } finally { setBusy(false); }
  }

  const owned = session?.status === "human" && session.owner === data?.viewer_id;
  const queue = data?.status_filter === filter && data.offset === offset ? data : null;
  const sessions = queue?.sessions || [];
  return <div className="support-workbench">
    <div className="support-title"><div><h2><Headphones size={24} /> 模拟店铺接待</h2><p>AI 解答日常咨询，人工接续复杂问题</p></div><a className="secondary-button" href="/trade-inbox">打开 AI 智能客服</a></div>
    <div className="support-banner"><strong>{data?.shop || "青禾生活 · 虚拟演示店"}</strong><span>店铺、商品和规则均为虚构。本页模拟收发消息，未连接淘宝、天猫或小红书；“呼叫人工”会加入本页待接待队列，不拨打电话。</span></div>
    {error && <div className="support-error" role="alert">{error}<button onClick={() => setError("")}>关闭</button></div>}
    {data && !data.model_ready && <div className="support-error">文本模型尚未配置，咨询将转人工。请在配置中心设置文本模型后新建会话。</div>}
    <div className="support-grid">
      <aside className="support-panel support-inbox">
        <div className="support-panel-heading"><strong>接待队列</strong><span className="support-waiting" role="status">待人工 {data?.waiting_count || 0}</span></div>
        <button className="primary-button" disabled={busy} onClick={create}><MessageSquarePlus size={16} /> 新建模拟咨询</button>
        <select aria-label="筛选接待状态" value={filter} onChange={e => showQueue(e.target.value)}><option value="all">全部会话</option>{Object.entries(labels).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select>
        <div className="support-session-list">{sessions.map(s => <button key={s.id} disabled={busy} className={`support-session ${selected === s.id ? "selected" : ""}`} onClick={() => setSelected(s.id)}><strong>{s.customer}</strong><span className={`support-status ${s.status}`}>{labels[s.status]}</span>{s.reason && <small>{s.reason}</small>}</button>)}{!sessions.length && <p className="support-muted">{queue ? "当前筛选下暂无会话。" : "正在加载接待队列…"}</p>}</div>
        <div className="support-actions" aria-label="接待队列分页"><button className="secondary-button" disabled={busy || !queue || offset === 0} onClick={() => showQueue(filter, Math.max(0, offset - (queue?.page_size || 100)))}>上一页</button><span className="support-muted">第 {Math.floor(offset / (queue?.page_size || 100)) + 1} 页 · 共 {queue?.sessions_total ?? "…"} 条</span><button className="secondary-button" disabled={busy || !queue?.has_more} onClick={() => showQueue(filter, offset + (queue?.page_size || 100))}>下一页</button></div>
      </aside>
      <section className="support-panel support-conversation">
        <div className="support-panel-heading"><strong>{session?.customer || "顾客对话"}</strong>{session && <span className={`support-status ${session.status}`}>{labels[session.status]}</span>}</div>
        {session ? <>
          {session.reason && session.status !== "bot" && <div className="support-reason"><ShieldCheck size={16} /><span>转人工原因：{session.reason}</span></div>}
          <div className="support-transcript" aria-live="polite" ref={transcript}>{session.messages?.map(m => <div className={`support-message ${m.role}`} key={m.id}><div className="support-message-meta">{roles[m.role]} · {new Date(m.created_at).toLocaleTimeString("zh-CN")}</div><p>{m.content}</p>{m.evidence.articles && <details><summary>回复依据 · {m.evidence.articles.length} 条知识 · 匹配自评分 {m.evidence.score?.toFixed(2)}</summary><small>模型：{m.evidence.model} · 规则：{m.evidence.policy_version}。自评分不是准确率；回复采用以下已审核原文。</small>{m.evidence.articles.map(a => <div key={a.id}><strong>{a.title} · v{a.version}</strong><p>{a.answer}</p></div>)}</details>}</div>)}{session.processing && <p className="support-muted"><Bot size={16} /> AI 正在判断知识覆盖情况…</p>}</div>
          <div className="support-human-controls">
            {(session.status === "waiting" || session.status === "bot") && <button className="secondary-button" disabled={busy} onClick={() => act("claim")}><Headphones size={16} /> 人工接待</button>}
            {owned && <><label htmlFor="support-human">人工回复（发送到当前模拟会话）</label><textarea id="support-human" value={reply} onChange={e => setReply(e.target.value)} maxLength={2000} placeholder="核实情况后，在这里回复顾客…" /><div className="support-actions"><button className="primary-button" disabled={busy || !reply.trim()} onClick={() => act("reply")}>发送人工回复</button><button className="secondary-button" disabled={busy} onClick={() => act("resume")}>交回 AI</button><button className="secondary-button" disabled={busy} onClick={() => act("close")}>结束会话</button></div></>}
            {session.status === "human" && !owned && <p className="support-muted">其他客服正在接待，AI 已暂停。</p>}
          </div>
          {session.status !== "closed" && <div className="support-customer-input"><label htmlFor="support-customer">模拟顾客发消息</label><div className="support-samples">{samples.map(text => <button key={text} disabled={busy} onClick={() => setCustomer(text)}>{text}</button>)}</div><textarea id="support-customer" value={customer} onChange={e => setCustomer(e.target.value)} maxLength={2000} placeholder="输入顾客的问题，观察 AI 回复或转人工…" /><button className="primary-button" disabled={busy || session.processing || !customer.trim()} onClick={sendCustomer}><Send size={15} />{busy ? "处理中…" : "发送顾客消息"}</button><small>进入人工队列后，后续顾客消息不会再触发 AI；可新建会话对比不同规则。</small></div>}
        </> : <div className="support-empty"><Bot size={40} /><h3>从一次模拟咨询开始</h3><p>新建咨询 → 发送顾客问题 → 查看 AI 回复依据或转人工原因 → 人工接待。</p></div>}
      </section>
      <aside className="support-panel support-knowledge"><div className="support-panel-heading"><strong><ShieldCheck size={16} /> 转人工标准</strong></div><ol>{data?.rules.map(rule => <li key={rule}>{rule}</li>)}</ol><p className="support-muted">当前模型：{data?.model || "未配置"}。AI 选择知识条目，平台发送已审核原文，不自由编造店铺政策。</p><div className="support-panel-heading"><strong><BookOpen size={16} /> 虚拟客服知识库 · {data?.articles.length || 0} 条</strong></div><p className="support-muted">独立的客服演示知识，不会混入企业原有知识库。</p>{data?.articles.map(a => <details key={a.id}><summary>{a.title}</summary><p>{a.answer}</p><small>演示审核版本 v{a.version} · {a.id}</small></details>)}</aside>
    </div>
  </div>;
}
