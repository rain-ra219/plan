"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRightLeft, Monitor, RefreshCw } from "lucide-react";
import { api } from "../lib/api";
import "./migration.css";

type Job = {
  status: string; busy: boolean; browser: boolean; offerId?: string; title?: string; message?: string;
  pendingReviews: { offerId: string; title?: string }[]; warnings?: string[]; missingProperties?: string[];
  images?: { mainAttached?: number; mainFound: number; detailAttached?: number; detailFound: number };
  skuCount?: number; canSubmit?: boolean; canCheck?: boolean; link?: string;
};
const titles: Record<string, string> = {
  idle: "等待开始", running: "正在处理", ready: "千帆表单待复查", done: "已在草稿箱找到商品", review: "草稿需要核对",
  listed: "商品已上架", submitted: "已提交审核", rejected: "审核未通过", submission_unknown: "提交结果待核对",
  failed: "本次未完成", expired: "复查表单已失效", unknown: "保存结果待核对"
};
function offerId(input: string) {
  const text = input.trim();
  if (/^\d{6,18}$/.test(text)) return text;
  const link = text.match(/https?:\/\/[^\s，。；、,<>】）]+/i)?.[0] || text;
  try {
    const url = new URL(link.startsWith("http") ? link : `https://${link}`);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || !["detail.1688.com", "m.1688.com", "www.1688.com", "1688.com"].includes(url.hostname)) return "";
    const id = url.pathname.match(/\/offer\/(\d+)(?:\.html)?\/?$/)?.[1] || url.searchParams.get("offerId") || url.searchParams.get("offer_id") || "";
    return /^\d{6,18}$/.test(id) ? id : "";
  } catch { return ""; }
}
export function MigrationView({ refreshVersion, visible=true }: { refreshVersion: number; visible?:boolean }) {
  const [source, setSource] = useState("");
  const [markup, setMarkup] = useState("30");
  const [stock, setStock] = useState("10");
  const [mediaAllowed, setMediaAllowed] = useState(false);
  const [reviewed, setReviewed] = useState("");
  const [job, setJob] = useState<Job | null>(null);
  const [available, setAvailable] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const sequence = useRef(0);
  const actionLock = useRef(false);
  const read = useCallback(async () => {
    if (actionLock.current) return;
    const seq = ++sequence.current;
    try {
      const result = await api<Job>("/api/migration");
      if (sequence.current === seq) { setJob(result); setAvailable(result.status !== "local_only"); setConnectionError(""); }
    } catch (e) {
      if (sequence.current === seq) { setAvailable(false); setReviewed(""); setConnectionError((e as Error).message); }
    }
  }, []);
  useEffect(() => {
    if(visible) void read();
    return () => { sequence.current++; };
  }, [visible,refreshVersion, read]);
  const processing = job?.busy || job?.status === "running";
  useEffect(() => {
    if (!visible || job?.status === "local_only") return;
    const timer = window.setInterval(read, processing ? 1300 : 3500);
    return () => window.clearInterval(timer);
  }, [visible,read, processing, job?.status]);
  const ready = job?.status === "ready" && !!job.offerId;
  const reviewKey = ready ? JSON.stringify([job.offerId, job.title, job.canSubmit, job.missingProperties, job.warnings]) : "";
  useEffect(() => { setReviewed(""); }, [reviewKey]);
  async function act(action: string, payload: object) {
    if (actionLock.current || !available || processing) return;
    actionLock.current = true;
    const seq = ++sequence.current;
    setBusy(true); setError(""); setReviewed("");
    try {
      const result = await api<Job>(`/api/migration/${action}`, {method:"POST", body: JSON.stringify(payload)}, {waitForJob:false});
      if (sequence.current === seq) { setJob(result); setConnectionError(""); }
    } catch (e) { if (sequence.current === seq) setError((e as Error).message); }
    finally { actionLock.current = false; setBusy(false); void read(); }
  }
  const id = offerId(source);
  const duplicate = job?.pendingReviews.some(entry => entry.offerId === id);
  const disabled = busy || !!processing || !available;
  function start(e: FormEvent) {
    e.preventDefault();
    if (!id) {setError("请输入有效的 1688 商品详情链接或 6–18 位商品 ID。");return;}
    if (!duplicate && mediaAllowed) void act("prepare", {source:id, markup:Number(markup), stockCap:Number(stock), mediaAllowed});
  }
  const otherForms = job?.pendingReviews.filter(entry => !ready || entry.offerId !== job.offerId) || [];
  const listingLink = job?.link && /^https:\/\/([a-z\d-]+\.)*xiaohongshu\.com\//i.test(job.link) ? job.link : null;
  if (job?.status === "local_only") return <section className="panel"><h2>一键搬家需要本机执行</h2><p>在已登录 1688 和小红书千帆的 Windows 电脑上启动 Plan AI，在本地管理台的「电商业务 → 一键搬家」中准备商品、复查并保存草稿。</p></section>;
  return <div className="migration-workspace">
    <div className="migration-heading"><div className="migration-mark"><ArrowRightLeft size={22}/></div><div><h2>1688 商品搬到千帆</h2><p>准备商品资料，复查后保存草稿或提交审核。</p></div></div>
    {connectionError && <div className="migration-warning" role="alert">{connectionError} 可在 Windows 项目目录运行 <code>scripts/start-qianfan.ps1</code>。<button className="button secondary" onClick={read}>重新连接</button></div>}
    {error && <p className="migration-warning" role="alert">{error}</p>}
    <div className="migration-grid"><section className="panel"><h3>搬家设置</h3><div className="migration-login"><button className="button secondary" disabled={disabled} onClick={()=>act("sign-in",{})}><Monitor size={16}/>打开搬家浏览器</button><small>首次使用，在 Edge 内登录 1688 和千帆。</small></div>
      <form onSubmit={start}><label>1688 商品详情链接或 ID<input required maxLength={500} value={source} placeholder="粘贴 1688 详情链接或输入商品 ID" onChange={e=>{if (offerId(e.target.value)!==id) setMediaAllowed(false);setSource(e.target.value);setError("");}}/></label>
      <div className="migration-numbers"><label>采购价加价比例（%）<input type="number" required min="0" max="1000" step="0.1" value={markup} onChange={e=>setMarkup(e.target.value)}/></label><label>每个规格的库存（件）<input type="number" required min="0" max="1000000" step="1" value={stock} onChange={e=>setStock(e.target.value)}/></label></div>
      <label className="migration-check"><input type="checkbox" required checked={mediaAllowed} onChange={e=>setMediaAllowed(e.target.checked)}/>我已确认这款商品图可用于我的千帆店</label>
      {duplicate && <small>这件商品已有待复查表单，可在复查区继续处理。</small>}
      <button className="button primary" disabled={disabled || !source.trim() || !!duplicate || !mediaAllowed}>一键搬家，准备复查</button></form>
    </section><section className="panel" aria-label="商品复查"><div className="migration-review-head"><h3>进度与复查</h3><button className="button secondary" disabled={busy} onClick={read}><RefreshCw size={15}/>刷新状态</button></div>
    <div role="status"><strong>{job ? titles[job.status] || "搬家结果" : connectionError ? "等待连接" : "正在连接搬家服务…"}</strong><p>{job?.message || (available ? "提交商品后，可在这里查看搬家进度和待复查字段。" : "")}</p>{job?.offerId && <small>当前商品 ID · {job.offerId}</small>}{job?.title && <p>{job.title}</p>}</div>
    {!!job?.warnings?.length && <ul>{job.warnings.map((w,i)=><li key={i}>{w}</li>)}</ul>}
    {!!job?.missingProperties?.length && <p className="migration-warning">需要补齐：{job.missingProperties.join("、")}。请按商品标签或供应商资料填写。</p>}
    {job?.images && <p>已填写 {job.skuCount ?? 0} 个规格 · 主图 {job.images.mainAttached ?? "未确认"}/{job.images.mainFound} · 详情图 {job.images.detailAttached ?? "未确认"}/{job.images.detailFound}</p>}
    {ready && <div className="migration-review"><button className="button secondary" disabled={disabled} onClick={()=>act("focus",{source:job.offerId})}>打开复查表单并回查必填项</button><label className="migration-check"><input type="checkbox" checked={reviewed===reviewKey} disabled={disabled} onChange={e=>setReviewed(e.target.checked?reviewKey:"")}/>我已复查千帆当前商品</label><div className="migration-actions">{(job.canSubmit ? ["draft","submit"] : ["draft"]).map(decision=><button className={decision==="submit"?"button primary":"button secondary"} key={decision} disabled={disabled || reviewed!==reviewKey} onClick={()=>act("review",{source:job.offerId,decision,confirmed:true})}>{decision==="draft"?"保存草稿":"复查通过，提交审核"}</button>)}</div></div>}
    {otherForms.map(entry=><button key={entry.offerId} className="button secondary" disabled={disabled} onClick={()=>act("focus",{source:entry.offerId})}>复查 {entry.title || entry.offerId}</button>)}
    {job?.canCheck && <button className="button secondary" disabled={disabled} onClick={()=>act("check",{source:job.offerId})}>回查上架状态</button>}{listingLink && <a href={listingLink} target="_blank" rel="noopener noreferrer">查看已上架商品</a>}
    </section></div></div>;
}
