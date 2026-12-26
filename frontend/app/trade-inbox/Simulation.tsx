"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Check, Copy, Inbox as InboxIcon, Loader2, MessagesSquare, Send, Sparkles, UserPlus } from "lucide-react";
import { api } from "../lib/api";
import { copyReply } from "./copyReply";
import { root, useSubmission, useSync, type Contact, type History, type Inbox, type Post } from "./simulationApi";
import SalesFlow, { type SalesDraft } from "./SalesFlow";
import SimulationMessages, { messageTime } from "./SimulationMessages";
import CustomerMemory from "./CustomerMemory";
import "./simulation.css";

function ReplyEditor({ url, latest, draft, disabled, refresh, changed }: {
  url: string; latest: Post; draft?: SalesDraft | null; disabled: boolean; refresh: () => void; changed: (copied: boolean) => void;
}) {
  const [manual, setManual] = useState<string>();
  const [note, setNote] = useState("");
  const editor = useRef<HTMLTextAreaElement>(null);
  const { busy, error, submit } = useSubmission();
  const reply = manual ?? draft?.text ?? "";
  async function copy() {
    if (!editor.current) return;
    const current = await api<History>(url, { cache: "no-store" });
    if (current.items.at(-1)?.id !== latest.id || !editor.current) {
      refresh(); setNote("买家更新了需求，请核对新消息。"); return;
    }
    const ok = await copyReply(editor.current);
    setNote(ok ? "已复制" : "已选中，请手动复制"); changed(ok);
  }
  function send() {
    void submit(reply.trim(), async id => {
      await api(url + "/reply", { method: "POST", body: JSON.stringify({ id, content: reply.trim(), expected: latest.id }) });
      setNote("已发送"); refresh();
    });
  }
  return <div className="sim-editor">
    <label className="sales-reply-label" htmlFor="simulation-reply">{draft ? "建议回复 · 可编辑" : "人工回复"}</label>
    <textarea ref={editor} id="simulation-reply" rows={6} value={reply} maxLength={2000} disabled={busy || note === "已发送"} placeholder="可先输入人工回复，AI 不会覆盖已编辑的内容。" onChange={e => { setManual(e.target.value); setNote(""); changed(false); }} />
    {draft && manual !== undefined && <button className="sales-text-button" disabled={busy} onClick={() => { setManual(undefined); setNote(""); changed(false); }}>恢复 AI 建议</button>}
    <div className="sales-reply-actions">
      <button className="sales-secondary" disabled={disabled || busy || !reply.trim()} onClick={() => void copy().catch(() => setNote("暂时无法核对消息，请稍后重试。"))}><Copy size={14} />复制回复</button>
      <button className="sales-primary" disabled={disabled || busy || !reply.trim() || reply.length > 2000 || note === "已发送"} onClick={send}><Send size={14} />确认发送</button>
    </div>
    {error && <p className="sim-error" role="alert">{error}</p>}
    {note && <small role="status">{note}</small>}
  </div>;
}

function WaitForBatch({ delay, count }: { delay: number; count: number }) {
  const [seconds, setSeconds] = useState(Math.ceil(delay / 1000));
  useEffect(() => {
    const deadline = Date.now() + delay;
    const tick = () => setSeconds(Math.max(0, Math.ceil((deadline - Date.now()) / 1000)));
    tick();
    const timer = window.setInterval(tick, 250);
    return () => window.clearInterval(timer);
  }, [delay]);
  return <div className="sim-batch" role="status"><strong>已收到 {count} 条消息</strong>
    <span>{seconds ? `等待买家补充，约 ${seconds} 秒后合并处理` : "已结束等待，正在排队"}</span></div>;
}

function SellerChat({ contact, openBuyer, refreshInbox, offline }: { contact: Contact; openBuyer: (thread?: string) => void; refreshInbox: () => void; offline: boolean }) {
  const url = `${root}/threads/${contact.thread}`;
  const feed = useSync<History>(url);
  const retry = useSubmission();
  const [copied, setCopied] = useState(false);
  const latest = feed.data?.items.at(-1);
  const customer = feed.data?.items.findLast(item => item.role === "customer");
  const draft = feed.data?.draft;
  const answered = latest?.role === "salesperson";
  const processing = !answered && ["pending", "running"].includes(feed.data?.status ?? "");
  const collecting = processing && !!feed.data?.wait_ms;
  const delayed = !!latest && contact.last_seq > latest.seq;
  const refresh = () => { feed.refresh(); refreshInbox(); };
  useEffect(() => { setCopied(false); }, [latest?.id]);
  useEffect(() => { if (delayed) feed.refresh(); }, [delayed, contact.last_seq]);
  return <>
    <section className="sales-chat">
      <header className="sales-chat-header">
        <span className="sales-avatar">{contact.name.slice(0, 2).toUpperCase()}</span>
        <div className="sales-contact"><h2>{contact.name}</h2><p>{[contact.company, contact.country].filter(Boolean).join(" · ") || "模拟客户"}</p></div>
        <button className="sales-secondary" onClick={() => openBuyer(contact.thread)}>打开买家端 <ArrowUpRight size={14} /></button>
      </header>
      <SimulationMessages page={feed.data} url={url} />
      <div className="sim-record"><Check size={15} />已自动建档 · {new Date(contact.created_at).toLocaleDateString("zh-CN")} · {contact.thread.slice(0, 8)}</div>
    </section>
    <aside className="sales-assistant">
      <header className="sales-assistant-header"><span className="sales-ai-icon"><Sparkles size={19} /></span><h2>AI 回复助手</h2></header>
      <div className="sales-assistant-content">
        {feed.error && <p role="alert" className="sim-error">{feed.error}</p>}
        {delayed && <p role="status">买家有新消息，正在同步…</p>}
        {!delayed && latest && !answered && <>
          {collecting ? <WaitForBatch delay={feed.data?.wait_ms ?? 0} count={feed.data?.batch_count ?? 1} /> : processing && <p className="sim-progress" role="status"><Loader2 className="sales-spinner" size={16} />{feed.data?.status === "pending" ? "已合并，正在排队…" : "正在查资料并拟稿…"}</p>}
          {feed.data?.status === "failed" && <div className="sim-failure"><p role="alert">{feed.data.error}</p><button className="sales-secondary" disabled={retry.busy} onClick={() => void retry.submit(latest.id, async () => { await api(`${url}/retry/${latest.id}`, { method: "POST" }); refresh(); })}>重新拟稿</button>{retry.error && <p>{retry.error}</p>}</div>}
          {draft && <div className="sales-assistant-status"><span className="sales-status done">拟稿完成</span><small>本组 {draft.batch_count ?? 1} 条 · 读取 {draft.context_count} 条消息</small></div>}
          {draft?.summary && <p className="sim-summary"><strong>客户需求</strong>{draft.summary}</p>}
          {!!draft?.sources.length && <a className="sales-source-link" href="#sales-evidence">核对 {draft.sources.length} 项查询依据 <ArrowUpRight size={14} /></a>}
          <ReplyEditor key={latest.id} url={url} latest={latest} draft={draft} disabled={offline || !!feed.error} refresh={refresh} changed={setCopied} />
          <small className="sim-hint">只有确认发送后的正文会出现在买家窗口。</small>
        </>}
        {answered && <p className="sim-progress"><Check size={16} />已回复模拟买家</p>}
        {feed.data?.memory && <CustomerMemory key={`${latest?.id}/${feed.data.memory_revision}`} memory={feed.data.memory} revision={feed.data.memory_revision ?? 0} editable={answered && !delayed && !offline} url={url} refresh={feed.refresh} />}
      </div>
    </aside>
    <div className="sim-flow"><SalesFlow dual batchCount={feed.data?.batch_count} collecting={collecting} customer={customer ? { ...customer, draft } : undefined} phase={processing ? "processing" : null} copied={copied} responded={answered} /></div>
  </>;
}

export default function Simulation() {
  const feed = useSync<Inbox>(`${root}/inbox`);
  const [selection, select] = useState("");
  const [error, setError] = useState("");
  const [link, setLink] = useState("");
  const contacts = feed.data?.customers || [];
  const current = contacts.find(row => row.thread === selection) || contacts[0];
  const waiting = contacts.filter(row => row.waiting).length;
  useEffect(() => {
    if (current && selection !== current.thread) select(current.thread);
  }, [current, selection]);

  async function openBuyer(thread?: string) {
    const popup = window.open("about:blank", "_blank", "popup,width=620,height=820");
    if (popup) popup.opener = null;
    setError(""); setLink("");
    try {
      const grant = await api<{ticket: string}>(root + "/invites", { method: "POST", body: JSON.stringify({ thread }) });
      const href = `/trade-inbox/buyer#${grant.ticket}`;
      if (popup && !popup.closed) popup.location.replace(href);
      else setLink(href);
    } catch (reason) { popup?.close(); setError((reason as Error).message); }
  }

  return <div className="sim-seller">
    <div className="sim-bar"><div><span className="sim-dot" /><strong>{feed.data?.seller ?? "业务员"}</strong><span>我的模拟客户 {contacts.length} · 待回复 {waiting}</span></div>
      <button className="sales-primary" disabled={!feed.data} onClick={() => void openBuyer()}><UserPlus size={16} />打开新买家窗口</button>
    </div>
    {link && <p className="sim-link">浏览器拦截了弹窗。<a href={link} target="_blank" rel="noopener noreferrer">点这里打开买家端 ↗</a></p>}
    {(error || feed.error) && <p className="sim-error" role="alert">{error || feed.error}</p>}
    <div className="sales-workspace" id="sales-workspace">
      <aside className="sales-inbox"><header className="sales-inbox-header"><div className="sales-inbox-title"><InboxIcon size={17} /><h2>我的询盘</h2></div></header>
        <ul className="sales-buyer-list">{contacts.map(row => <li key={row.thread}>
          <button className="sales-buyer" aria-pressed={row.thread === current?.thread} onClick={() => select(row.thread)}>
            <span className="sales-avatar">{row.name.slice(0, 2).toUpperCase()}</span>
            <span><strong>{row.name}</strong><small>{row.preview}</small><small>{messageTime(row.updated_at)} · {row.waiting ? "待回复" : "已回复"}</small></span>
            {row.waiting ? <span className="sim-wait" aria-label="待回复" /> : <Check size={14} />}
          </button></li>)}</ul>
        {!contacts.length && <p className="sim-muted">{feed.data ? "等待首条买家消息" : "同步中…"}</p>}
      </aside>
      {current ? <SellerChat key={current.thread} contact={current} openBuyer={openBuyer} refreshInbox={feed.refresh} offline={!!feed.error} /> : <>
        <div className="sim-start"><MessagesSquare size={38} /><h2>从一条新询盘开始</h2><p>打开买家窗口，选择「适配与库存」并发送。<br />这里会出现客户档案、聊天记录和 AI 建议。</p><button className="sales-secondary" disabled={!feed.data} onClick={() => void openBuyer()}>打开买家窗口 <ArrowUpRight size={15} /></button></div>
        <div className="sim-flow"><SalesFlow dual phase={null} responded={false} copied={false} /></div>
      </>}
    </div>
  </div>;
}
