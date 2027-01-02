import { Check, ChevronDown, Loader2, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import styles from "./assistant.module.css";

export type AuthUser = { unitName?:string; orgRole?:string; department?: string; id: string; username: string; role: "admin" | "user"; avatar?: string };
export type ReadTool = { server:string; name:string; label:string; fields:string[] };
type Skill = { key:string; name:string; skill:string; example?:string };
export type ChatAccess = {
  manual?:Record<string,string>;
  agent?:{
    extras?:string[]; enterpriseName:string; enterpriseVersion:number; name:string;
    version:number; cloud:boolean; planning?:boolean; mcp?:ReadTool[]; tools:Skill[];
  };
  hasKnowledgeBaseAccess:boolean;
  knowledgeBaseCount:number;
  knowledgeBaseNames:string[];
  modelConfigured:boolean;
};

export function departmentLabel(user: AuthUser) {
  const departments: Record<string,string> = {commerce:"电商部", finance:"财务部", hr:"人事部"};
  return user.role === "admin" ? "系统管理员" : user.unitName || departments[user.department || ""] || "未分配部门";
}

export function Identity({user, access, fill, navigate}: {navigate:(key:string)=>void; user:AuthUser; access:ChatAccess; fill:(question:string)=>void}) {
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const skills = access.agent?.tools || [];
  const queries = access.agent?.mcp || [];
  const manual = Object.entries(access.manual || {}).filter(([key]) => !skills.some(t=>t.key===key));
  const count = skills.length + queries.length + manual.length;
  useEffect(()=>{
    if (!open) return;
    function outside(event:PointerEvent) {
      if (!panel.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", outside);
    return ()=>document.removeEventListener("pointerdown", outside);
  }, [open]);
  return <div ref={panel} className={styles.identity} onKeyDown={e=>{
    if(e.key==="Escape" && open) {e.preventDefault();setOpen(false);panel.current?.querySelector("button")?.focus()}
  }} onBlur={e=>{if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false)}}>
    <button className={styles.trigger} type="button" aria-label="我的工具权限" title="我的工具权限" aria-expanded={open} aria-controls="tool-access"
      onClick={()=>setOpen(!open)}>
      <ShieldCheck size={18}/>
      <span><b>{user.username}</b><small>{departmentLabel(user)}</small></span>
      <span className={styles.count}>{count} 项工具</span><ChevronDown size={14}/>
    </button>
    {open && <section id="tool-access" className={styles.popover} aria-label="我的工具权限">
      <strong>{user.username} · {departmentLabel(user)}</strong>
      {!!skills.length && <><h3>对话技能 · 选择示例后可修改</h3>
        {skills.map(t=><button key={t.key} onClick={()=>{setOpen(false);fill(t.example || t.name)}}>
          {t.name}<small>{t.skill}</small>
        </button>)}</>}
      {!!queries.length && <><h3>只读查询</h3>{queries.map(t=>
        <div key={t.server+"/"+t.name}>{t.label}</div>)}</>}
      {!!manual.length && <><h3>工作台入口</h3><div className={styles.links}>
        {manual.map(([key,name])=><button key={key} onClick={()=>{setOpen(false);navigate(key)}}>{name}</button>)}
      </div></>}
      {!count && <small>当前账号未分配工具。</small>}
      <h3>已授权知识库 · {access.knowledgeBaseCount}</h3>
      <div>{access.knowledgeBaseNames?.join("、") || "暂无授权知识库"}</div>
      <small>每次执行都会重新核对权限。</small>
    </section>}
  </div>;
}

export type Proposal = { id:string; title:string; subject:string; validMinutes:number; field:string; tracking:string };
type Outcome = {cancelled?:boolean; answer?:string; status?:string};

export function ActionCard({plan, active, disabled}: {plan:Proposal;active:boolean;disabled:boolean}) {
  const [tracking,setTracking]=useState(plan.tracking);
  const [busy,setBusy]=useState(false);
  const [result,setResult]=useState<Outcome>();
  const [error,setError]=useState("");
  const pending = useRef<AbortController | null>(null);
  useEffect(()=>()=>pending.current?.abort(),[]);
  async function decide(decision:"confirm"|"cancel") {
    if(pending.current || disabled || !active) return;
    const params = decision==="cancel" ? {} : {tracking};
    pending.current=new AbortController();
    setBusy(true);setError("");
    try {
      const data = await api<Outcome>("/api/chat/actions/"+plan.id, {
        method:"POST", signal:pending.current.signal, body:JSON.stringify({decision,...params})
      });
      setResult(data);
    } catch(err) {
      setError(err instanceof TypeError ? "连接中断，请先核对任务记录，避免重复创建。" : err instanceof Error ? err.message : "任务未完成");
    } finally {pending.current=null;setBusy(false)}
  }
  if(!active && !busy && !result && !error) return <small>上一个方案已收起，未执行。</small>;
  const valid = /^(?=.*[0-9])[a-z0-9][a-z0-9-]{5,38}[a-z0-9]$/i.test(tracking.trim());
  return <section className={styles.card} aria-label={plan.title} aria-live="polite">
    <div className={styles.title}>
      {busy?<Loader2 className="spin" size={17}/>:result?<Check size={17}/>:<ShieldCheck size={17}/>}
      <strong>{busy?"正在处理，请稍候…":plan.title}</strong>
      {!result&&!busy&&active&&<small>待确认 · {plan.validMinutes} 分钟内有效</small>}
    </div>
    <div>{plan.subject}</div>
    {result ? <div className={styles.output}>{result.cancelled?"已取消查询":result.answer}</div> : active&&!busy&&<>
        <label>快递单号<input value={tracking} placeholder="7–40 位字母、数字或短横线" maxLength={40} onChange={e=>setTracking(e.target.value)}/></label>
        <small>确认后只向上述工具发送单号（{plan.field}），结果仅在本页展示。</small>
      <div className={styles.actions}>
        <button disabled={!valid||disabled} onClick={()=>void decide("confirm")}>确认查询</button>
        <button disabled={disabled} onClick={()=>void decide("cancel")}>取消方案</button>
      </div>
    </>}
    {error&&<div role="alert" className={styles.error}>{error}</div>}
  </section>;
}
