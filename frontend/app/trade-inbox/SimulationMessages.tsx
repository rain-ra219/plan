import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { buyerRequest, type History, type Post } from "./simulationApi";

export function messageTime(iso: string) {
  return new Date(iso).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

export default function SimulationMessages({ page, url, ticket }: { page?: History; url?: string; ticket?: string }) {
  const log = useRef<HTMLDivElement>(null);
  const [earlier, setEarlier] = useState<Post[]>([]);
  const [more, setMore] = useState<boolean>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const latest = page?.items.at(-1)?.seq;
  const items = [...earlier, ...(page?.items || [])];
  useEffect(() => {
    setEarlier([]); setMore(undefined);
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [latest]);

  async function loadEarlier() {
    if (!items.length || loading) return;
    setLoading(true); setError("");
    try {
      const suffix = `?before=${items[0].seq}`;
      const older = ticket ? await buyerRequest<History>(ticket, suffix) : await api<History>(url + suffix);
      const offset = log.current ? log.current.scrollHeight - log.current.scrollTop : 0;
      setEarlier(previous => [...older.items, ...previous]); setMore(older.more);
      requestAnimationFrame(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight - offset; });
    } catch (reason) { setError((reason as Error).message); }
    finally { setLoading(false); }
  }
  return <div ref={log} className="sales-chat-scroll">
    <div className="sales-product"><Image src="/trade-inbox/ax-17.webp" alt="支架示意" width={54} height={54} unoptimized />
      <div><small>模拟询盘商品</small><strong>AX-17 安装支架</strong><span>汽车配件 · Ford Ranger</span></div>
    </div>
    {(more ?? page?.more) && <button className="sales-text-button" onClick={loadEarlier} disabled={loading}>查看更早的消息</button>}
    {error && <p role="alert">{error}</p>}
    <div className="sales-messages" role="log" aria-label="聊天记录">
      {items.map(message => {
        const mine = ticket ? message.role === "customer" : message.role === "salesperson";
        return <article className={`sales-message ${mine ? "outgoing" : "incoming"}`} key={message.id}>
          <div><small>{mine ? "我" : ticket ? "业务员" : page?.name} · {messageTime(message.created_at)}</small><p dir="auto">{message.content}</p></div>
        </article>;
      })}
      {!items.length && <p className="sales-chat-empty">{page ? "发送首条消息后，业务员会收到这份询盘。" : "正在同步会话…"}</p>}
    </div>
  </div>;
}
