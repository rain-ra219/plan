"use client";

import { ArrowDown, ArrowUpRight, Check, ChevronRight, Copy, Globe2, Inbox, Loader2, MessageCircle, RotateCcw, Send, Sparkles } from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { copyReply } from "./copyReply";
import SalesFlow, { type SalesDraft, type SalesMessage, type SalesPhase } from "./SalesFlow";

const root = "/api/chat/trade-inbox/example";
const followUp = "When can you ship them?";
const buyers = [
  {
    id: "fitment", name: "Ethan Miller", initials: "EM", company: "Ridgeway Auto Parts", country: "美国", topic: "车型适配与库存",
    question: "Hi! Will the AX-17 bracket fit my 2020 Ford Ranger with a 2.0L diesel engine? I need 10 units. Are they in stock?",
  },
  {
    id: "inventory", name: "Sophie Chen", initials: "SC", company: "Northline Parts", country: "加拿大", topic: "批量采购库存",
    question: "Can you supply 30 units of the AX-17 bracket from stock?",
  },
  {
    id: "shipping", name: "Lucas Moreau", initials: "LM", company: "Motive Supply", country: "法国", topic: "发货时效",
    question: "I'm interested in the AX-17 bracket. How soon can you ship after payment?",
  },
] as const;

type Buyer = typeof buyers[number];

function BuyerAvatar({ buyer }: { buyer: Buyer }) {
  return <span className={`sales-avatar ${buyer.id}`} aria-hidden="true">{buyer.initials}</span>;
}

function SalesConversation({ buyer, selectBuyer }: { buyer: Buyer; selectBuyer: (buyer: Buyer) => void }) {
  const storageKey = buyer.id === "fitment" ? "sales-example-thread" : `sales-example-thread-${buyer.id}`;
  const [thread, setThread] = useState("");
  const [messages, setMessages] = useState<SalesMessage[]>([]);
  const [question, setQuestion] = useState<string>(buyer.question);
  const [phase, setPhase] = useState<SalesPhase>(null);
  const [error, setError] = useState("");
  const [edited, setEdited] = useState("");
  const [copyState, setCopyState] = useState<"idle" | "copied" | "selected">("idle");
  const [ready, setReady] = useState(false);
  const [reload, setReload] = useState(0);
  const retry = useRef<SalesMessage | null>(null);
  const editor = useRef<HTMLTextAreaElement>(null);
  const messageLog = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const last = messages.at(-1);
  const customer = messages.findLast(message => message.role === "customer");
  const draft = customer?.draft;
  const responded = last?.role === "salesperson";
  const needsDraft = last?.role === "customer" && !draft;

  useEffect(() => {
    const threadId = sessionStorage.getItem(storageKey) || crypto.randomUUID();
    sessionStorage.setItem(storageKey, threadId);
    setThread(threadId);
    const abort = new AbortController();
    api<SalesMessage[]>(`${root}/${threadId}`, { signal: abort.signal, cache: "no-store" }).then(rows => {
      if (abort.signal.aborted) return;
      setMessages(rows);
      setEdited(rows.at(-1)?.draft?.text || "");
      setQuestion(rows.length ? "" : buyer.question);
      setError("");
      setReady(true);
    }).catch(reason => {
      if (!abort.signal.aborted) setError(reason.message);
    });
    return () => abort.abort();
  }, [buyer.question, reload, storageKey]);

  useEffect(() => {
    const log = messageLog.current;
    if (log) log.scrollTop = log.scrollHeight;
  }, [last?.id]);

  async function generate(message: SalesMessage) {
    setPhase("processing");
    setError("");
    try {
      const result = await api<SalesDraft>(`${root}/${thread}/draft/${message.id}`, { method: "POST" });
      setMessages(rows => rows.map(row => row.id === message.id ? { ...row, draft: result } : row));
      setEdited(result.text);
      setCopyState("idle");
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setPhase(null);
    }
  }

  async function send(role: SalesMessage["role"], content: string) {
    const clean = content.trim();
    if (!clean || !ready || phase) return;
    const pending = retry.current;
    const message = pending?.role === role && pending.content === clean ? pending : { id: crypto.randomUUID(), role, content: clean };
    retry.current = message;
    setPhase(role === "customer" ? "receiving" : "replying");
    setError("");
    try {
      await api(`${root}/${thread}/messages`, { method: "POST", body: JSON.stringify(message) });
      retry.current = null;
      setMessages(rows => [...rows.filter(row => row.id !== message.id), message].slice(-12));
      setEdited("");
      setCopyState("idle");
      if (role === "customer") {
        setQuestion("");
        await generate(message);
      }
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setPhase(null);
    }
  }

  function startOver() {
    sessionStorage.setItem(storageKey, crypto.randomUUID());
    retry.current = null;
    setReady(false);
    setMessages([]);
    setEdited("");
    setQuestion(buyer.question);
    setError("");
    setCopyState("idle");
    setReload(version => version + 1);
  }

  function fillQuestion(content: string) {
    setQuestion(content);
    input.current?.focus();
  }

  async function copyDraft() {
    if (!editor.current) return;
    setCopyState(await copyReply(editor.current) ? "copied" : "selected");
  }

  const assistantStatus = phase === "processing" ? "正在处理" : responded ? "已加入会话" : draft ? "草稿就绪" : needsDraft ? "待拟稿" : "等待询盘";

  return (
    <>
      <div className="sales-workspace" id="sales-workspace">
        <aside className="sales-inbox" aria-label="演示会话列表">
          <header className="sales-inbox-header">
            <div className="sales-inbox-title"><Inbox size={17} /><h2>消息中心</h2></div>
            <a className="sales-icon-button" href="#sales-workflow" aria-label="查看处理流程" title="查看处理流程"><ArrowDown size={16} /></a>
          </header>
          <ul className="sales-buyer-list">
            {buyers.map(option => (
              <li key={option.id}>
                <button className="sales-buyer" aria-pressed={buyer.id === option.id} onClick={() => selectBuyer(option)} disabled={!!phase && buyer.id !== option.id}>
                  <BuyerAvatar buyer={option} />
                  <span><strong>{option.name}</strong><small>{option.topic}</small></span>
                  <ChevronRight className="sales-buyer-arrow" size={14} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <section className="sales-chat" aria-labelledby="sales-buyer-name">
          <header className="sales-chat-header">
            <BuyerAvatar buyer={buyer} />
            <div className="sales-contact">
              <h2 id="sales-buyer-name">{buyer.name}</h2>
              <p>{buyer.company}<span><Globe2 size={12} />{buyer.country}</span></p>
            </div>
            <button className="sales-icon-button sales-reset" type="button" aria-label="重置当前演示会话" title="重置当前演示会话" onClick={startOver} disabled={!!phase || !ready || !messages.length}><RotateCcw size={17} /></button>
          </header>

          <div className="sales-chat-scroll" ref={messageLog}>
            <div className="sales-product">
              <Image src="/trade-inbox/ax-17.webp" alt="AX-17 支架示意" width={54} height={54} unoptimized />
              <div><small>询盘商品</small><strong>AX-17 安装支架</strong><span>SKU AX-17 · 汽车配件</span></div>
            </div>
            <div className="sales-messages" role="log" aria-label="聊天记录">
              {messages.length ? messages.map(message => (
                <article className={`sales-message ${message.role === "salesperson" ? "outgoing" : "incoming"}`} key={message.id}>
                  {message.role === "customer" ? <BuyerAvatar buyer={buyer} /> : <span className="sales-avatar agent" aria-hidden="true">PA</span>}
                  <div><small>{message.role === "customer" ? buyer.name : "业务员 · 模拟回复"}</small><p dir="auto">{message.content}</p></div>
                </article>
              )) : <p className="sales-chat-empty">{ready ? "发送下方询盘，开始和 AI 一起接待客户。" : "正在读取会话…"}</p>}
            </div>
          </div>

          <form className="sales-composer" onSubmit={event => { event.preventDefault(); void send("customer", question); }}>
            <div className="sales-composer-top">
              <label htmlFor="demo-question">模拟买家输入</label>
              <button type="button" className="sales-text-button" disabled={!ready || !!phase} onClick={() => fillQuestion(messages.length ? followUp : buyer.question)}>
                {messages.length ? "追问发货时间" : "载入示例询盘"}
              </button>
            </div>
            <textarea ref={input} id="demo-question" maxLength={2000} rows={2} value={question} onChange={event => setQuestion(event.target.value)} placeholder="输入客户消息…" disabled={!ready || !!phase} />
            <div className="sales-composer-actions">
              <span>{question.length} / 2000</span>
              <button type="submit" className="sales-primary" disabled={!ready || !!phase || !question.trim()}><Send size={15} />发送客户消息</button>
            </div>
          </form>
        </section>

        <aside className="sales-assistant" aria-labelledby="sales-assistant-title" aria-busy={phase === "processing"}>
          <header className="sales-assistant-header">
            <span className="sales-ai-icon"><Sparkles size={19} /></span>
            <h2 id="sales-assistant-title">AI 回复助手</h2>
          </header>
          <div className="sales-assistant-content">
            <div className="sales-assistant-status" role="status">
              <span className={`sales-status ${phase === "processing" ? "active" : draft ? "done" : "idle"}`}><i />{assistantStatus}</span>
              {draft && <small>读取 {draft.context_count} 条消息</small>}
            </div>
            {error && <p className="sales-error" role="alert">{error}</p>}
            {!ready && error && <button className="sales-secondary" onClick={() => { setError(""); setReload(version => version + 1); }}>重新加载</button>}

            {phase === "processing" ? (
              <div className="sales-assistant-empty"><Loader2 className="sales-spinner" size={24} /><strong>正在查资料并拟稿</strong><p>会结合这条询盘和本会话的前文。</p></div>
            ) : last?.draft ? (
              <>
                {draft && draft.sources.length > 0 && <a className="sales-source-link" href="#sales-evidence">查看 {draft.sources.length} 项查询依据 <ArrowUpRight size={14} /></a>}
                <label className="sales-reply-label" htmlFor="demo-reply">建议回复</label>
                <textarea ref={editor} id="demo-reply" rows={6} value={edited} onChange={event => { setEdited(event.target.value); setCopyState("idle"); }} />
                <div className="sales-reply-actions">
                  <button className="sales-primary" disabled={!edited.trim() || !!phase} onClick={() => void copyDraft()}>
                    {copyState === "copied" ? <Check size={15} /> : <Copy size={15} />}{copyState === "copied" ? "已复制" : "复制回复"}
                  </button>
                  <button className="sales-secondary" disabled={!edited.trim() || !!phase || edited.trim().length > 2000} onClick={() => void send("salesperson", edited)}>加入模拟对话</button>
                </div>
                {copyState === "selected" && <p className="sales-copy-note" role="status">已选中正文，可使用系统的复制快捷键。</p>}
              </>
            ) : needsDraft ? (
              <button className="sales-secondary" disabled={!!phase} onClick={() => void generate(last)}>重新处理这条消息</button>
            ) : (
              <div className="sales-assistant-empty">
                <MessageCircle size={24} />
                <strong>{responded ? "等待客户追问" : "收到询盘后生成建议"}</strong>
                <p>{responded ? "下一条消息会带上这段对话。" : "你可以核对来源，编辑并复制回复。"}</p>
              </div>
            )}
          </div>
        </aside>
      </div>
      <SalesFlow customer={customer} phase={phase} responded={responded} copied={copyState === "copied"} />
    </>
  );
}

export default function SalesExample() {
  const [buyer, selectBuyer] = useState<Buyer>(buyers[0]);
  return <SalesConversation key={buyer.id} buyer={buyer} selectBuyer={selectBuyer} />;
}
