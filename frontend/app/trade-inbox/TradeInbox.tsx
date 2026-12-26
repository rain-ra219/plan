"use client";

import { ArrowLeft, Globe2, MessageSquareText, PanelsTopLeft, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import SalesExample from "./SalesExample";
import Simulation from "./Simulation";
import "./style.css";

type Conversation = { id: string; time: number; ticket: string };
type Message = { id: string; time: number; own: boolean; text: string | null };
type Page<T> = { items: T[]; next_cursor: number | null };
type Draft = { text: string; sources: { filename: string; text: string }[] };
const root = "/api/chat/trade-inbox";
function when(time: number) { return new Date(time).toLocaleString("zh-CN", { hour12: false }); }

function usePage<T>(path: string, body: string | undefined, poll: boolean) {
  const [page, setPage] = useState<Page<T>>();
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const result = await api<Page<T>>(path, { method: body ? "POST" : "GET", body, signal: controller.signal, cache: "no-store" });
        if (!controller.signal.aborted) { setPage(result); setError(""); }
      } catch (e) {
        if (!controller.signal.aborted) { setPage(undefined); setError((e as Error).message); }
        return;
      }
      if (poll && !controller.signal.aborted) timer = window.setTimeout(load, 30000);
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [path, body, poll, version]);
  return { page, error, refresh: () => setVersion(previous => previous + 1) };
}

function Pager({ older, latest }: { older?: () => void; latest?: () => void }) {
  return <div className="ti-actions">{latest && <button onClick={latest}>返回最新</button>}{older && <button onClick={older}>查看更早记录</button>}</div>;
}

function Suggestion({ thread, latest }: { thread: Conversation; latest: Message }) {
  const [draft, setDraft] = useState<Draft>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  async function generate() {
    setBusy(true); setError("");
    try {
      setDraft(await api<Draft>(`${root}/draft`, { method: "POST", body: JSON.stringify({ conversation: thread.id, ticket: thread.ticket, message_id: latest.id }) }));
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }
  return <section className="ti-draft"><h3>给业务员的回复建议</h3>{draft ? <>
    <textarea aria-label="可编辑的回复草稿" rows={4} value={draft.text} onChange={e => { setDraft({ ...draft, text: e.target.value }); setCopied(false); }} />
    <div className="ti-actions"><button disabled={!draft.text.trim()} onClick={async () => { try { await navigator.clipboard.writeText(draft.text); setCopied(true); } catch { setError("请选中草稿手动复制。"); } }}>{copied ? "已复制" : "复制草稿"}</button></div>
    <details><summary>查看参考资料（{draft.sources.length}）</summary>{draft.sources.map((source, index) => <p key={index}><strong>{source.filename}</strong><br />{source.text}</p>)}</details>
  </> : <button className="ti-primary" onClick={generate} disabled={busy}>{busy ? "正在检索并拟稿…" : "查资料并拟稿"}</button>}{error && <p role="alert">{error}</p>}</section>;
}

function Transcript({ thread, cursor, setCursor }: { thread: Conversation; cursor: number; setCursor: (n: number) => void }) {
  const body = JSON.stringify({ conversation: thread.id, ticket: thread.ticket });
  const { page, error, refresh } = usePage<Message>(`${root}/messages${cursor ? `?cursor=${cursor}` : ""}`, body, !cursor);
  const visible = page?.items;
  const last = visible?.at(-1);
  return <section className="ti-panel"><header><h2>{thread.id}</h2><button onClick={refresh}>刷新消息</button></header>
    {error && <p role="alert">{error}</p>}
    <Pager older={page?.next_cursor ? () => setCursor(page.next_cursor!) : undefined} latest={cursor ? () => setCursor(0) : undefined} />
    <div aria-live="polite">{visible?.map(message => <article className={message.own ? "ti-out" : "ti-in"} key={message.id}><small>{message.own ? "业务员" : "客户"} · {when(message.time)}</small><p>{message.text ?? "卡片或附件，请在国际站查看"}</p></article>)}
    </div>
    {!error && !last && <p>{page ? "此页没有属于当前业务员的消息。" : "正在读取消息…"}</p>}
    {!cursor && last && !last.own && last.text && <Suggestion key={last.id} thread={thread} latest={last} />}
  </section>;
}

function Inbox({ cursor, setCursor }: { cursor: number; setCursor: (n: number) => void }) {
  const { page, error, refresh } = usePage<Conversation>(`${root}/conversations${cursor ? `?cursor=${cursor}` : ""}`, undefined, !cursor);
  const [selection, select] = useState("");
  const [messageCursor, setMessageCursor] = useState(0);
  const thread = page?.items.find(item => item.id === selection) ?? page?.items[0];
  return <div className="ti-columns"><aside className="ti-panel"><header><h2>我的会话</h2><button onClick={refresh}>刷新</button></header>
    {error && <p role="alert">{error}</p>}{!error && !page?.items.length && <p>{page ? "当前没有会话。" : "正在读取会话…"}</p>}
    {page?.items.map(item => <button aria-pressed={thread?.id === item.id} className="ti-thread" key={item.id} onClick={() => { select(item.id); setMessageCursor(0); }}>{item.id}<small>{when(item.time)}</small></button>)}
    <Pager older={page?.next_cursor ? () => setCursor(page.next_cursor!) : undefined} latest={cursor ? () => setCursor(0) : undefined} />
  </aside>{thread && <Transcript key={`${thread.ticket}/${messageCursor}`} thread={thread} cursor={messageCursor} setCursor={setMessageCursor} />}</div>;
}

export default function TradeInbox({ embedded = false }: { embedded?: boolean }) {
  const [mode, setMode] = useState<"dual" | "solo" | "live">("dual");
  const [cursor, setCursor] = useState(0);
  const Container = embedded ? "section" : "main";

  return (
    <Container className={`ti-shell${embedded ? " ti-embedded" : ""}`}>
      {!embedded && <nav className="ti-navigation" aria-label="工作台导航">
        <div><span className="ti-brand-mark"><MessageSquareText size={17} /></span><strong>Plan AI</strong><span className="ti-nav-divider" /><span>外贸工作台</span></div>
        <a href="/chat"><ArrowLeft size={15} />用户端问答</a>
      </nav>}
      <header className="ti-page-heading">
        <div>
          {!embedded && <h1>AI 智能客服</h1>}
          <p>{mode === "dual" ? "打开买家窗口发一条询盘，业务员在这里核对并回复。" : mode === "solo" ? "用虚构询盘体验收件、查资料和拟稿。" : "最新会话每 30 秒刷新，核对建议后在国际站发送。"}</p>
        </div>
        <div className="ti-tabs" role="group" aria-label="会话模式">
          <button aria-pressed={mode === "dual"} onClick={() => setMode("dual")}><PanelsTopLeft size={15} />双窗演示</button>
          <button aria-pressed={mode === "solo"} onClick={() => setMode("solo")}><Sparkles size={15} />单窗体验</button>
          <button aria-pressed={mode === "live"} onClick={() => { setMode("live"); setCursor(0); }}><Globe2 size={15} />我的国际站</button>
        </div>
      </header>
      {mode === "dual" ? <Simulation /> : mode === "solo" ? <SalesExample /> : <Inbox key={cursor} cursor={cursor} setCursor={setCursor} />}
    </Container>
  );
}
