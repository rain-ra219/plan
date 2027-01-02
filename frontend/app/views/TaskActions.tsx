import {useState} from "react";
import type {Task,Post} from "./Work";
import s from "./Work.module.css";

export type JobStatus={id:string;title:string;status:string;task:string;due?:number;nextCheck?:number;notice:string;unread:boolean;finished?:number};
export type ExtraTask={
  commission?:JobStatus;hold?:{who:string;reason:string;check:string};extension?:{due:string;reason:string};originalDue?:string;
  quote?:{name:string;price:string;quantity:number;by:string;version:number};meeting?:string;approver?:string;department?:string;
  audience?:Record<string,{name:string}>;optional?:boolean;autoAccept?:boolean
};
export type Share={withdrawn?:string;reason?:string;recipients?:string[];acknowledged?:boolean;receipts?:number;downloads?:number;outcome?:string;feedback?:string};
export type Metrics={total:number;due:number;onTime:number;original:number;graded:number;passed:number;accepted:number;cancelled:number;meeting:number};
export const jobLabels:Record<string,string>={queued:"已预约",working:"小秘办理中",attention:"需要核对",blocked:"待决定",failed:"生成异常",partial:"部分完成",done:"待确认",cancelled:"已停止"};
export function remaining(at:string){
  const minutes=Math.ceil((Date.parse(at)-Date.now())/60000);
  if(!Number.isFinite(minutes))return "";
  const v=Math.abs(minutes);
  return (minutes<0?"已超时 ":"还剩 ")+(v>=1440?Math.floor(v/1440)+" 天 ":"")+(v>=60?Math.floor(v%1440/60)+" 小时 ":"")+v%60+" 分钟";
}
export function TaskActions({task:t,post,uid}:{task:Task;post:Post;uid:string}){
  const [reason,setReason]=useState("");
  const [date,setDate]=useState("");
  const [who,setWho]=useState("");
  const [name,setName]=useState(t.quote?.name||"");
  const [price,setPrice]=useState(t.quote?.price||"");
  const [qty,setQty]=useState(String(t.quote?.quantity||1));
  const active=["pending","active","returned"].includes(t.status);
  const canChange=t.manage&&!t.direct&&(active||["split","revision"].includes(t.status));
  const act=(action:string,extra:object={})=>post("/"+t.id+"/action",{action,revision:t.revision,text:reason,waitFor:who,due:date?date+":00+08:00":null,...extra});
  const last=t.versions.at(-1);
  return <>
    {t.originalDue&&<p>原截止 {t.originalDue.slice(0,16).replace("T"," ")}　目前 {t.due.slice(0,16).replace("T"," ")}</p>}
    {t.hold&&<div className={s.notice}>等待 {t.hold.who} · {t.hold.reason}<br/>下次检查 {t.hold.check.slice(0,16).replace("T"," ")}
      {(t.mine||t.manage)&&active&&<button onClick={()=>act("clear")}>资料已补齐</button>}</div>}
    {t.extension&&<div className={s.notice}>申请延期至 {t.extension.due.slice(0,16).replace("T"," ")} · {t.extension.reason}
      {t.manage&&active&&<div className={s.actions}><button onClick={()=>act("reschedule",{due:null})}>批准延期</button><button onClick={()=>{const why=prompt("驳回原因");if(why)void act("reject",{text:why})}}>驳回</button></div>}</div>}
    {t.quote&&<article>核准报价 v{t.quote.version} · {t.quote.by}<br/>{t.quote.name}　{t.quote.quantity} 件 × {t.quote.price} 元</article>}
    {!t.direct&&active&&(t.manage||uid===t.approver)&&<details className={s.box}>
      <summary>核准报价</summary><div className={s.stack}>
      <label>品名与规格<input maxLength={36} value={name} onChange={e=>setName(e.target.value)}/></label>
      <label>核准单价（元）<input type="number" step="0.01" value={price} onChange={e=>setPrice(e.target.value)}/></label>
      <label>件数<input type="number" min="1" value={qty} onChange={e=>setQty(e.target.value)}/></label>
      <p>价格仅供本任务参与人员核对。更新将使旧报价文件失效。</p>
      <button disabled={!price||!qty||!name.trim()} onClick={()=>act("price",{text:name,price,quantity:Number(qty)})}>保存核准价</button>
      </div></details>}
    {!t.direct&&(active||canChange)&&(t.mine||t.manage)&&<details className={s.box}>
      <summary>澄清、等待资料与变更</summary><div className={s.stack}>
      <label>问题或变更原因<textarea rows={2} maxLength={400} value={reason} onChange={e=>setReason(e.target.value)}/></label>
      {active&&<label>等待谁提供资料<input value={who} onChange={e=>setWho(e.target.value)}/></label>}
      <label>下次检查或新的期限（北京时间）<input type="datetime-local" value={date} onChange={e=>setDate(e.target.value)}/></label>
      <div className={s.actions}>
        {active&&<button disabled={!who||!reason||!date} onClick={()=>act("hold")}>登记等待</button>}
        {active&&t.mine&&<button disabled={!date||!reason} onClick={()=>act("extend")}>申请延期</button>}
        {canChange&&<><button disabled={!date||!reason} onClick={()=>act("reschedule")}>确认改期</button>
        <button disabled={!reason} onClick={()=>{if(confirm("取消任务并停止未完成的委托？已发出的请求可能计费。"))void act("cancel")}}>取消任务</button></>}
      </div></div></details>}
    {last&&t.mine&&!last.withdrawn&&["approved","submitted"].includes(t.status)&&<button onClick={()=>{const text=prompt("撤回原因？将停止继续下载，已下载副本需收件人确认停用。");if(text)void act("withdraw",{text})}}>撤回最新交付</button>}
    {t.versions.filter(v=>v.withdrawn&&!v.acknowledged&&v.author!==uid).map(v=><button key={v.number} onClick={()=>act("receipt",{number:v.number})}>确认已停止使用 v{v.number}</button>)}
  </>
}

export function Score({metrics:m}:{metrics:Metrics}){
  return <details className={s.box}><summary>团队交付成效 · 已验收 {m.accepted} 件</summary>
    <div className={s.stack}>
      <p>按可管理的末级组织任务去重，排除私人委托与主动投稿。到期统计排除取消项。</p>
      <div className={s.counters}>{[["已到期",m.due],["原期限内合格",m.original],["新期限内合格",m.onTime],["首次通过",m.graded?Math.round(100*m.passed/m.graded)+"%":"—"]].map(([k,v])=><div className={s.box} key={k}><span>{k}</span><b>{v}</b></div>)}</div>
      <p>共 {m.total} 项，含会议来源 {m.meeting} 项，取消 {m.cancelled} 项。首次验收样本 {m.graded} 件。按通过验收的版本提交时间判断是否准时。</p>
    </div>
  </details>
}
