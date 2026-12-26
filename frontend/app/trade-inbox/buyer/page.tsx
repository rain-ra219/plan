"use client";

import { useEffect, useRef, useState } from "react";
import { MessageSquareText, Send } from "lucide-react";
import { buyerRequest, type History, useSubmission, useSync } from "../simulationApi";
import SimulationMessages from "../SimulationMessages";
import "../style.css";
import "../simulation.css";

const prompts = [
  ["适配与库存", "Will the AX-17 fit my 2020 Ford Ranger with a 2.0L diesel engine? I need 10 units. Are they in stock?"],
  ["改为 30 件", "Correction: I need 30 units of AX-17. Can you supply all 30 from stock?"],
  ["追问发货", "When can you ship them?"],
];

const sequence = ["Hi, I need AX-17 brackets.", "For my 2020 Ford Ranger.", "2.0L diesel.", "Do you have 10 units?", "Sorry, I actually need 30 units."];

function BuyerChat({ ticket }: { ticket: string }) {
  const feed = useSync<History>("buyer", ticket);
  const { submit, busy, error } = useSubmission();
  const [profile, setProfile] = useState({ name: "Ethan Miller", company: "Ridgeway Auto Parts", country: "美国" });
  const [text, setText] = useState("");
  const [progress, setProgress] = useState(0);
  const mounted = useRef(true);
  const burst = useRef<{ ids: string[]; next: number } | null>(null);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const established = !!feed.data?.name;
  const buyer = established ? { name: feed.data!.name!, company: feed.data!.company, country: feed.data!.country } : profile;
  function send() {
    if (!buyer.name.trim() || !text.trim() || !feed.data || feed.error) return;
    void submit(text.trim(), async id => {
      await buyerRequest(ticket, "/messages", { ...buyer, id, content: text.trim() });
      setText(""); feed.refresh();
    });
  }
  function sendSequence() {
    if (!buyer.name.trim() || !feed.data || feed.error || busy) return;
    void submit("sequence", async () => {
      const run = burst.current ?? { ids: sequence.map(() => crypto.randomUUID()), next: 0 };
      burst.current = run;
      while (run.next < sequence.length && mounted.current) {
        await buyerRequest(ticket, "/messages", { ...buyer, id: run.ids[run.next], content: sequence[run.next] });
        run.next += 1;
        if (!mounted.current) return;
        setProgress(run.next); feed.refresh();
        if (run.next < sequence.length) await new Promise(resolve => window.setTimeout(resolve, 850));
      }
      burst.current = null; setProgress(0);
    });
  }
  return <main className="ti-shell sim-buyer-page">
    <div className="sim-buyer-brand"><MessageSquareText size={20} /><strong>Plan AI</strong><span>模拟买家端</span></div>
    <section className="sim-buyer-card">
      <header><span className="sales-avatar agent">PA</span><div><h1>Rainsolo Auto Parts</h1><p>虚拟店铺 · 仅用于演示，不会发往国际站</p></div></header>
      {!established && feed.data && <div className="sim-profile-fields">
        <label>买家姓名<input value={profile.name} maxLength={60} disabled={busy} onChange={e => setProfile({ ...profile, name: e.target.value })} /></label>
        <label>公司<input value={profile.company} maxLength={100} disabled={busy} onChange={e => setProfile({ ...profile, company: e.target.value })} /></label>
        <label>国家或地区<input value={profile.country} maxLength={50} disabled={busy} onChange={e => setProfile({ ...profile, country: e.target.value })} /></label>
      </div>}
      {established && <p className="sim-profile-strip">{[buyer.name, buyer.company, buyer.country].filter(Boolean).join(" · ")}</p>}
      <SimulationMessages page={feed.data} ticket={ticket} />
      <form className="sales-composer" onSubmit={event => { event.preventDefault(); send(); }}>
        <div className="sim-quick">{prompts.map(([title, content]) => <button disabled={busy} type="button" className="sales-text-button" key={title} onClick={() => setText(content)}>{title}</button>)}
          <button type="button" className="sales-text-button sim-burst" disabled={busy || !buyer.name.trim() || !feed.data || !!feed.error} onClick={sendSequence}>{progress ? `${busy ? "已发送" : "继续发送"} ${progress}/5` : "模拟连发 5 条"}</button>
        </div>
        <textarea autoFocus rows={3} aria-label="买家消息" maxLength={2000} placeholder="选择上方示例，或输入你的询盘…" value={text} disabled={busy} onChange={event => setText(event.target.value)} />
        {(error || feed.error) && <p className="sim-error" role="alert">{error || feed.error}</p>}
        <div className="sales-composer-actions"><span>{!established ? "首次发送将创建模拟客户档案" : feed.data?.items.at(-1)?.role === "salesperson" ? "已收到业务员回复，可继续追问" : "等待业务员确认回复"}</span>
          <button className="sales-primary" disabled={busy || !text.trim() || !buyer.name.trim() || !feed.data || !!feed.error}><Send size={15} />{busy ? "发送中…" : "发送消息"}</button>
        </div>
      </form>
    </section>
    <p className="sim-foot">请使用虚构资料。此窗口的专属链接 24 小时内有效，请勿转发。</p>
  </main>;
}

export default function BuyerPage() {
  const [ticket, setTicket] = useState<string>();
  useEffect(() => {
    document.title = "模拟买家 · Plan AI";
    const sync = () => setTicket(window.location.hash.slice(1));
    sync(); window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  if (ticket === undefined) return null;
  if (!/^[\w-]{43}$/.test(ticket)) return <main className="ti-shell"><h1>请从 AI 智能客服打开买家窗口</h1><a href="/trade-inbox">前往业务员工作台</a></main>;
  return <BuyerChat ticket={ticket} key={ticket} />;
}
