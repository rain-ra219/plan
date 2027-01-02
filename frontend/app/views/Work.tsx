"use client";

import {useCallback, useEffect, useRef, useState, type FormEvent} from "react";
import {ArrowRight, History, CalendarDays, Check, Clock3, FileText, Inbox, ListChecks, Plus, RotateCw, Sparkles, X, ChevronLeft, ChevronRight} from "lucide-react";
import {api, API_BASE} from "../lib/api";
import {Pilot} from "./Pilot";
import {TaskActions,Score,jobLabels,remaining,type JobStatus,type Metrics,type Share,type ExtraTask} from "./TaskActions";
import {SecretaryDesk,FilePicker} from "./SecretaryDesk";
import {sampleBoard,SampleDetail} from "./SampleBoard";
import {Overview} from "./Overview";
import {DraftPreview, HistoryList, TaskHistory, entries, type DraftInfo} from "./DraftHistory";
import type {Directory} from "./OrganizationView";
const roleTitles={admin:"系统管理员",owner:"老板",manager:"部长",employee:"员工"};
import s from "./Work.module.css";

const base="/api/auth/work";
const labels:Record<string,string>={cancelled:"已取消",pending:"待接单",active:"处理中",submitted:"待验收",approved:"已验收",returned:"退回修改",split:"已分派",revision:"需补交",collected:"已交齐"};
type Person=Directory["me"];
export type Task=ExtraTask & {
  id:string; direct?:boolean; personal?:boolean; steps?:string[]; title:string; criteria:string; due:string; status:string; revision:number;
  creator:string; creatorName:string; unit:string; unitName:string; person:string; assignee:string;
  receiver:string; receiverName:string; parent:string; mine:boolean; review:boolean; manage:boolean;
  children:{id:string; title:string; person:string; status:string}[];
  events:{at:string;by:string;label:string}[];
  versions:(Share&{number:number;author:string;at:string;by:string;text:string;filename:string})[];
  history?:DraftInfo[];
  draft?:{id?:string;number?:number;state:string;text:string;expires:number;error?:string}|null;
};
export type Board={night?:number;expiringFiles?:number;urgent?:number;jobs?:JobStatus[];metrics?:Metrics;unread?:number;me:Person;people:Person[];items:Task[]};
export type Post=(url:string,body:object|FormData)=>Promise<boolean>;
const active=(t:Task)=>["pending","active","returned"].includes(t.status);
const needsReview=(t:Task)=>t.review && t.status==="submitted";
const ready=(t:Task)=>t.mine && active(t) && !running(t) && !t.hold && t.draft?.state==="ready";
const toSubmit=(t:Task)=>t.mine&&active(t)&&!running(t)&&!t.hold&&t.draft?.state==="confirmed";
const running=(t:Task)=>t.mine && active(t) && (t.draft?.state==="running"||["queued","working"].includes(t.commission?.status||""));
const todo=(t:Task)=>needsReview(t)||!!(t.manage&&t.extension)|| (t.mine && active(t) && !running(t) && !ready(t)&& !toSubmit(t));
const filters:[string,(t:Task)=>boolean][]=[
  ["待处理",todo],["AI 执行中",running],["待我确认",ready],
  ["已交付",t=>t.mine && !!t.versions.length && !active(t)],["待我验收",needsReview],
  ["我交办的",()=>false],["全部任务",()=>true],["待提交",toSubmit],["需决定",t=>!!(t.hold||t.extension||["attention","blocked","partial","failed"].includes(t.commission?.status||""))]
];
const dateName=(date:string)=>date.slice(0,10);
const stamp=(date:string)=>date.slice(5,16).replace("T"," ");
const china=(d:Date)=>new Date(d.getTime()+8*3600000).toISOString().slice(0,16);
const overdue=(t:Task)=>!!t.due && !["approved","submitted","collected","cancelled"].includes(t.status) && Date.parse(t.due)<Date.now();
function status(t:Task) {
  if(needsReview(t)) return "待我验收";
  if(t.hold&&active(t))return "等待资料";
  if(t.manage&&t.extension)return "待批延期";
  if(t.commission&&["attention","blocked","failed","partial"].includes(t.commission.status))return jobLabels[t.commission.status];
  if(running(t)) return "AI 执行中";
  if(toSubmit(t))return "待提交";
  if(t.department&&t.status==="pending")return "部门待分派";
  if(t.mine && active(t) && t.draft?.state==="error") return "生成异常";
  if(ready(t)) return t.draft?.state==="confirmed"?"待提交":"待我确认";
  return labels[t.status];
}
function Tag({task:t}:{task:Task}){
  return <span className={s.tag} data-state={t.status}>{status(t)}</span>
}

function NewTask({board,parent,post,close}:{board:Board;parent?:Task;post:Post;close:()=>void}){
  const [nonce]=useState(()=>crypto.randomUUID());
  const [who,setWho]=useState("");
  const [receiver,setReceiver]=useState(board.me.id);
  const [copies,setCopies]=useState<string[]>([]);
  const [helpers,setHelpers]=useState<string[]>([]);
  const [copyUnit,setCopyUnit]=useState("");
  const [approver,setApprover]=useState("");
  const [optional,setOptional]=useState(false);
  const [autoAccept,setAutoAccept]=useState(false);
  const units=[...new Map(board.people.filter(p=>p.unitId).map(p=>[p.unitId,p.unitName]))];
  const [title,setTitle]=useState("");
  const [criteria,setCriteria]=useState("");
  const [due,setDue]=useState(parent?parent.due.slice(0,16):china(new Date(Date.now()+86400000)).slice(0,10)+"T17:00");
  const choices=board.people.filter(p=>!parent || (p.unitId===parent.unit && p.id!==parent.assignee));
  const option=(p:Person)=><option value={p.id} key={p.id}>{p.unitName} · {p.username}（{roleTitles[p.orgRole]}）</option>;
  async function send(e:FormEvent) {
    e.preventDefault();
    if(await post("",{nonce,assignee:who,department:who.startsWith("unit:")?who.slice(5):"",helpers,copies,copyUnit,approver,optional,autoAccept,receiver,title,criteria,due:due+":00+08:00",parent:parent?.id,revision:parent?.revision})) close();
  }
  return <form className={s.stack} onSubmit={send}>
    <div className={s.row}><h2>{parent?"分派子任务":"新建任务"}</h2><button type="button" onClick={close} aria-label="关闭"><X size={17}/></button></div>
    {parent && <p>上级任务 · {parent.title}　截止 {stamp(parent.due)}</p>}
    <label>任务名称<input required maxLength={100} placeholder="例如 雪松夜雨渠道单页" value={title} onChange={e=>setTitle(e.target.value)}/></label>
    <label>负责人<select required value={who} onChange={e=>setWho(e.target.value)}><option value="">选择部门部长或具体成员</option>{!parent&&units.filter(([u])=>board.people.some(p=>p.unitId===u&&p.orgRole==="manager")).map(([u,n])=><option key={u} value={"unit:"+u}>{n} · 交部长分派</option>)}{choices.map(option)}</select></label>
    <label>截止时间（北京时间）<input type="datetime-local" required max={parent?.due.slice(0,16)} value={due} onChange={e=>setDue(e.target.value)}/></label>
    {parent?<p>接收人 · {parent.receiverName}（沿用上级任务）</p>:
      <label>接收及验收人<select required value={receiver} onChange={e=>setReceiver(e.target.value)}>{board.people.map(option)}</select></label>}
    <label>交付标准<textarea required rows={5} maxLength={2500} value={criteria} placeholder="需要交付什么、使用哪些资料、怎样算完成" onChange={e=>setCriteria(e.target.value)}/></label>
    <details className={s.box}><summary>协作、核价与交付设置</summary><div className={s.stack}>
      <label>协作人（可多选）<select multiple value={helpers} onChange={e=>setHelpers([...e.target.selectedOptions].map(x=>x.value))}>{board.people.map(option)}</select></label>
      <label>核价人<select value={approver} onChange={e=>setApprover(e.target.value)}><option value="">由任务管理者核价</option>{board.people.map(option)}</select></label>
      {parent?<label className={s.check}><input type="checkbox" checked={optional} onChange={e=>setOptional(e.target.checked)}/>选做，不计入父任务必交项</label>:<>
        <label>抄送部门<select value={copyUnit} onChange={e=>setCopyUnit(e.target.value)}><option value="">不抄送部门</option>{units.map(([u,n])=><option value={u} key={u}>{n}</option>)}</select></label>
        <label>抄送成员（可多选）<select multiple value={copies} onChange={e=>setCopies([...e.target.selectedOptions].map(x=>x.value))}>{board.people.map(option)}</select></label>
      </>}
      <label className={s.check}><input type="checkbox" checked={autoAccept} onChange={e=>setAutoAccept(e.target.checked)}/>无需验收，提交即完成</label>
    </div></details>
    {!choices.length && <p>暂时没有其他可分派成员，请先完善部门人员。</p>}
    <div className={s.actions}><button type="button" onClick={close}>取消</button><button className={s.primary} disabled={!choices.length}>确认派发</button></div>
  </form>
}

function Direct({post,close}:{post:Post;close:()=>void}){
  const [nonce]=useState(()=>crypto.randomUUID());
  const [review,setReview]=useState(false);
  const [title,setTitle]=useState("");
  const [receiver,setReceiver]=useState("");
  const [text,setText]=useState("");
  const [file,setFile]=useState<File|null>(null);
  const [files,setFiles]=useState<import("./SecretaryDesk").Asset[]>([]);
  const [checked,setChecked]=useState(false);
  const warnings=[...new Set(files.flatMap(f=>[...(f.risks||[]),...(f.needsReview?["有质检问题，请核实内容"]:[])]).concat(file?["请检查附件、隐藏内容、批注与链接"]:[]))];
  async function send(e:FormEvent) {
    e.preventDefault();
    if(!review){setReview(true);return}
    const data=new FormData();
    Object.entries({title,receiver,nonce,text,confirmed:"true"}).forEach(([k,v])=>data.set(k,v));
    data.set("riskConfirmed",String(checked));files.forEach(f=>data.append("privateFiles",f.id));
    if(file) data.set("attachment",file);
    if(await post("/direct",data))close();
  }
  return <form className={s.stack} onSubmit={send}>
    <div className={s.row}><h2>{review?"核对投稿":"自主投稿"}</h2><button type="button" aria-label="关闭" onClick={close}><X size={17}/></button></div>
    {review?<><strong>{title}</strong>{files.map(f=><strong key={f.id}>{f.name}</strong>)}<p className={s.notice}>仅你和接收账号「{receiver}」可以查看，提交后将归档到内容池。</p>
      {text && <article>{text}</article>}{file&&<strong>{file.name}</strong>}
      <div className={s.actions}><button type="button" onClick={()=>{setChecked(false);setReview(false)}}>返回修改</button>
      {!!warnings.length&&<label className={s.check}><input type="checkbox" checked={checked} onChange={e=>setChecked(e.target.checked)}/>我已核对 · {warnings.join("、")}</label>}<button disabled={!!warnings.length&&!checked} className={s.primary}>确认投稿</button></div></>:<>
      <p>直接提交已完成的作品，无需派单和截止日期。</p>
      <label>作品标题<input required maxLength={100} value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <label>接收人账号<input required maxLength={40} value={receiver} placeholder="填写同事完整的登录账号" onChange={e=>setReceiver(e.target.value)}/></label>
      <label>成品文字<textarea rows={6} maxLength={30000} value={text} onChange={e=>setText(e.target.value)}/></label>
      {!file&&<FilePicker selected={files} change={setFiles}/>}
      <label>成品文件（最大 8 MB）<input type="file" disabled={!!files.length} accept=".png,.jpg,.jpeg,.webp,.pdf,.docx,.pptx,.xlsx,.csv,.txt,.md,.zip" onChange={e=>setFile(e.target.files?.[0]||null)}/></label>
      {file&&<p>{file.name} {file.size>8388608?"· 超过 8 MB":""} <button type="button" onClick={()=>setFile(null)}>移除文件</button></p>}
      <button className={s.primary} disabled={(!files.length&&!file&&!text.trim())||!!(file&&file.size>8388608)}>预览投稿</button>
    </>}
  </form>
}

function Delivery({task:t,post}:{task:Task;post:Post}){
  const [text,setText]=useState(t.draft?.text || "");
  const [recipient,setRecipient]=useState("");
  const [title,setTitle]=useState(t.title);
  const [instruction,setInstruction]=useState("");
  const [consent,setConsent]=useState(false);
  const [file,setFile]=useState<File|null>(null);
  const [files,setFiles]=useState<import("./SecretaryDesk").Asset[]>([]);
  const [checked,setChecked]=useState(false);
  const warnings=[...new Set(files.flatMap(f=>[...(f.risks||[]),...(f.needsReview?["有质检问题，请核实内容"]:[])]).concat(file?["请检查附件、隐藏内容、批注与链接"]:[]))];
  const [shareText,setShareText]=useState(t.draft?.state==="confirmed");
  const [review,setReview]=useState(false);
  const confirmed=t.draft?.state==="confirmed" && text===t.draft.text;
  const act=(action:string)=>post("/"+t.id+"/action",{revision:t.revision,action,text:action==="generate"?instruction:text,consent,version:t.draft?.id});
  function submit(){
    const form=new FormData();
    form.set("revision",String(t.revision));form.set("confirmed","true");form.set("includeText",String(shareText && confirmed));
    if(t.personal){form.set("receiver",recipient.trim());form.set("title",title.trim())}
    form.set("audience",Object.keys(t.audience||{}).sort().join(","));
    form.set("riskConfirmed",String(checked));files.forEach(f=>form.append("privateFiles",f.id));
    if(file) form.set("attachment",file);
    return post("/"+t.id+"/submit",form);
  }
  if(running(t)) return <p className={s.notice}>AI 正在撰写私稿，离开本页后仍会继续。完成后在「待我确认」查看。</p>
  if(review) return <div className={s.stack}>
    <h3>提交前核对</h3>
    {t.personal&&<strong>{title}</strong>}
    <p className={s.notice}>接收人　{t.personal?recipient.trim():t.receiverName}　·　提交后将归档为 v{t.versions.length+1}</p>
    {shareText && confirmed && <article>{text}</article>}{file && <strong>附件　{file.name}</strong>}
    {files.map(f=><strong key={f.id}>{f.name}</strong>)}
    {t.audience&&<p>完整名单　{Object.values(t.audience).map(x=>x.name).join("、")||"成员已变更，请联系派单人"}</p>}
    <p>只共享以上内容，私人修改要求不会提交。</p>
    {!!warnings.length&&<label className={s.check}><input type="checkbox" checked={checked} onChange={e=>setChecked(e.target.checked)}/>我已核对 · {warnings.join("、")}</label>}
    <div className={s.actions}><button onClick={()=>{setChecked(false);setReview(false)}}>返回修改</button><button className={s.primary} disabled={!!warnings.length&&!checked} onClick={submit}>确认提交</button></div>
  </div>
  return <div className={s.stack}>
    <div className={s.row}><h3>我的工作区</h3>{t.draft?.number&&<span className={s.tag}>第 {t.draft.number} 稿</span>}</div>
    <TaskHistory task={t} post={post} dirty={text!==(t.draft?.text||"")||!!file||!!files.length||!!instruction||!!recipient||title!==t.title}/>
    {t.draft?.error && <p className={s.error}>{t.draft.error}</p>}
    <details className={s.box}>
      <summary>交给 AI 写作或改稿</summary>
      <div className={s.stack}>
        <textarea aria-label="给 AI 的要求" placeholder="补充资料、写作要求或修改意见" rows={3} value={instruction} maxLength={3000} onChange={e=>setInstruction(e.target.value)}/>
        <label className={s.check}><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/>允许将任务名称、标准、已保存稿及本次要求发送到配置的模型，可能消耗额度。</label>
        {text!==(t.draft?.text||"") && <p>请先保存当前修改，再交给 AI。</p>}
        <button className={s.primary} disabled={!consent || text!==(t.draft?.text||"")} onClick={()=>act("generate")}><Sparkles size={15}/>开始撰写</button>
      </div>
    </details>
    <label>私人成稿<textarea rows={6} maxLength={30000} value={text} placeholder="在这里撰写，或直接在下方提交外部制作的文件" onChange={e=>setText(e.target.value)}/></label>
    <p>{t.draft?"本稿保留至 "+china(new Date(t.draft.expires*1000)).replace("T"," "):"私稿保存 7 天，仅本人可见。"}　确认后仍需主动提交。</p>
    <div className={s.actions}>
      <button disabled={!text.trim()||text===t.draft?.text} onClick={()=>act("edit")}>保存私稿</button>
      <button disabled={!text.trim()||confirmed} onClick={()=>act("confirm")}><Check size={15}/>{confirmed?"已确认":"确认成稿"}</button>
    </div>
    <h3>提交到内容池</h3>
    {t.personal&&<>
      <label>投稿标题<input maxLength={100} value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <label>接收人账号<input maxLength={40} value={recipient} placeholder="同事完整的登录账号" onChange={e=>setRecipient(e.target.value)}/></label>
    </>}
    {confirmed && <label className={s.check}><input type="checkbox" checked={shareText} onChange={e=>setShareText(e.target.checked)}/>提交已确认文字</label>}
    {!file&&<FilePicker selected={files} change={setFiles}/>}
    <label>外部制作的文件（可选，最大 8 MB）<input type="file" disabled={!!files.length} accept=".png,.jpg,.jpeg,.webp,.pdf,.docx,.pptx,.xlsx,.csv,.txt,.md,.zip" onChange={e=>setFile(e.target.files?.[0]||null)}/></label>
    {file && <p>{file.name} {file.size>8388608?"· 超过 8 MB":""}</p>}
    <button className={s.primary} disabled={(t.personal&&(!title.trim()||!recipient.trim())) || (!files.length && !file && !(shareText && confirmed)) || !!(file && file.size>8388608)} onClick={()=>setReview(true)}>预览提交内容 <ArrowRight size={15}/></button>
  </div>
}
function Detail({board,task:t,post,split,open,delegate}:{delegate:(v:Task,run?:string)=>void;board:Board;task:Task;post:Post;split:()=>void;open:(id:string)=>void}){
  const [who,setWho]=useState("");
  const [dest,setDest]=useState("");
  const [reason,setReason]=useState("");
  const act=(action:string)=>post("/"+t.id+"/action",{revision:t.revision,action,text:reason,assignee:who});
  const choices=board.people.filter(p=>p.id!==t.assignee && p.unitId===t.unit);
  return <div className={s.stack}>
    <div className={s.row}><Tag task={t}/>{t.personal?<small>AI 小秘 · 仅自己可见</small>:t.direct?<small>自主投稿</small>:<small className={overdue(t)?s.late:""}>{overdue(t)?"已逾期 · ":""}{t.due.slice(0,16).replace("T"," ")} 截止</small>}</div>
    <h2>{t.title}</h2>
    {t.personal?<>{t.title==="小秘撰稿"&&<p>{t.criteria}</p>}<article>{t.steps?.join(" → ")} · {status(t)}</article></>:<p>{t.direct?t.person+" 投稿":t.creatorName+" 交办　→　"+t.unitName+" · "+t.person+" 负责"}　→　{t.receiverName} 验收</p>}
    {!t.direct && <article>{t.criteria}</article>}
    {t.status==="returned" && <p className={s.error}>{t.events.at(-1)?.label}</p>}
    <TaskActions task={t} post={post} uid={board.me.id}/>
    {t.mine&&!t.direct&&active(t)&&!t.hold&&<div className={s.actions}>
      {!running(t)&&<button className={s.primary} onClick={()=>delegate(t)}><Sparkles size={15}/>{t.status==="pending"?"接单并交给小秘":"交给小秘"}</button>}
      {t.commission?.notice&&<p>{t.commission.notice}</p>}{t.commission&&<button onClick={()=>delegate(t,t.commission!.id)}>查看委托 · {jobLabels[t.commission.status]}</button>}
    </div>}
    {t.mine && t.status==="pending" && <button className={s.primary} onClick={()=>act("accept")}>接单并开始处理</button>}
    {t.manage && !t.parent && ["active","split","revision"].includes(t.status) && !t.draft && !t.history?.length && <button onClick={split}><Plus size={15}/>分派子任务</button>}
    {t.children.map(p=><button className={s.line} key={p.id} onClick={()=>open(p.id)}><strong>{p.title}</strong>{p.person} · {labels[p.status]}</button>)}
    {t.parent && board.items.some(p=>p.id===t.parent) && <button onClick={()=>open(t.parent)}>查看上级任务</button>}
    {t.manage&&!t.direct&&!["approved","cancelled"].includes(t.status)&&<details><summary>变更验收人</summary>
      <div className={s.stack}><select aria-label="新验收人" value={dest} onChange={e=>setDest(e.target.value)}><option value="">选择新验收人</option>{board.people.filter(p=>p.id!==t.receiver).map(p=><option key={p.id} value={p.id}>{p.username}</option>)}</select>
      <p>已有成果不会自动转交新账号，已提交的任务需要由本人重新核对提交。</p>
      <button disabled={!dest} onClick={()=>{const text=prompt("说明变更原因");if(text)void post("/"+t.id+"/action",{action:"reviewer",revision:t.revision,text,assignee:dest})}}>确认变更验收人</button></div></details>}
    {t.manage && active(t) && choices.length>0 && <details><summary>改派负责人</summary>
      <div className={s.stack}><select aria-label="新负责人" value={who} onChange={e=>setWho(e.target.value)}>
        <option value="">选择同部门成员</option>{choices.map(p=><option key={p.id} value={p.id}>{p.username}</option>)}</select>
        <p>原待办将失效，新负责人不会继承前任私稿。</p>
        <button disabled={!who} onClick={()=>act("reassign")}>确认改派</button></div></details>}
    {t.mine && !t.hold && ["active","returned"].includes(t.status) && <Delivery task={t} post={post}/>}
    {t.mine && !active(t) && <TaskHistory task={t} post={post} dirty={false}/>}
    {!!t.versions.length && <h3>正式交付 · {t.versions.length} 版</h3>}
    {t.versions.slice().reverse().map(v=><div className={s.box} key={v.number}>
      <strong>{v.number!==t.versions.at(-1)?.number?"历史版本 · ":""}v{v.number}　{v.by} · {stamp(v.at)}</strong>
      {v.withdrawn&&<p className={s.notice}>已撤回 · {v.reason}　{v.receipts!==undefined&&"已回执 "+v.receipts+" 人"}</p>}
      {!!v.recipients?.length&&<p>接收人　{v.recipients.join("、")}{v.downloads!==undefined&&" · 下载 "+v.downloads+" 人"}</p>}
      {v.feedback&&<p>退回意见 · {v.feedback}</p>}
      {v.text && <article>{v.text}</article>}
      {v.filename && <a href={API_BASE+base+"/"+t.id+"/file/"+v.number} download><FileText size={15}/>{v.filename}</a>}
    </div>)}
    {needsReview(t) && <>
      <label>退回原因（退回时必填）<textarea rows={2} maxLength={500} value={reason} onChange={e=>setReason(e.target.value)} placeholder="具体需要修改什么？"/></label>
      <div className={s.actions}><button disabled={!reason.trim()} onClick={()=>act("return")}>退回修改</button><button className={s.primary} onClick={()=>act("approve")}>验收通过</button></div>
    </>}
    <h3>任务动态</h3>
    {t.events.slice().reverse().map((e,i)=><p key={i}>{stamp(e.at)}　{e.by} · {e.label}</p>)}
  </div>
}

function Month({items,day,select}:{items:Task[];day:string;select:(v:string)=>void}){
  const today=china(new Date()).slice(0,10);
  const [month,setMonth]=useState((day||today).slice(0,7));
  const first=new Date(month+"-01T00:00:00Z");
  const shift=(delta:number)=>{
    first.setUTCMonth(first.getUTCMonth()+delta);
    setMonth(first.toISOString().slice(0,7));select("");
  };
  const length=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth()+1,0)).getUTCDate();
  return <div className={s.stack}><div className={s.row}><button aria-label="上个月" onClick={()=>shift(-1)}><ChevronLeft size={16}/></button>
    <strong>{month}</strong><button aria-label="下个月" onClick={()=>shift(1)}><ChevronRight size={16}/></button></div>
    <div className={s.month}>
      {Array.from("一二三四五六日").map(d=><small key={d}>{d}</small>)}
      {Array.from({length:(first.getUTCDay()+6)%7}).map((_,i)=><span key={i}/>)}
      {Array.from({length},(_,i)=>{
        const key=month+"-"+String(i+1).padStart(2,"0");
        const count=items.filter(t=>dateName(t.due)===key && !["submitted","approved","collected"].includes(t.status)).length;
        const versions=items.filter(t=>t.versions.some(v=>dateName(v.at)===key&&!v.withdrawn)).length;
        return <button key={key} data-today={key===today} aria-pressed={day===key} onClick={()=>select(day===key?"":key)}>
          {i+1}<span>{count>0 && <b>{count}</b>}{versions>0 && <em>{versions}</em>}</span>
        </button>
      })}
    </div><p><b className={s.late}>橙色</b> 待交付　<b className={s.green}>绿色</b> 已提交任务　{day || "全部日期"}</p>
  </div>
}

export function Work({compact=false,go,requested}:{compact?:boolean;go?:()=>void;requested?:{id:string}}){
  const [real,setBoard]=useState<Board>();
  const [hideDemo,hide]=useState(()=>{try{return sessionStorage.getItem("plan-hide-demo")==="1"}catch{return false}});

  const [focus,setFocus]=useState("");
  const [selection,setSelection]=useState<{task?:Task;run?:string}>({});
  const [pilot,setPilot]=useState(false);
  const [week,setWeek]=useState(false);
  const [unit,setUnit]=useState("");
  const [state,setState]=useState("");
  const [member,setMember]=useState("");
  const [kind,setKind]=useState("");
  const [studio,setStudio]=useState<"new"|"files"|"runs">();
  const [history,setHistory]=useState(false);
  const [preview,setPreview]=useState<{key:string;id:string}>();
  useEffect(()=>{if(requested){setPreview(undefined);if(requested.id.startsWith("run:")){setFocus("");setSelection({run:requested.id.slice(4)});setStudio("runs")}else setFocus(requested.id)}},[requested]);
  const [direct,setDirect]=useState(false);
  const [creating,setCreating]=useState(false);
  const [parent,setParent]=useState<Task>();
  const [filter,setFilter]=useState(compact?0:6);
  const [calendar,setCalendar]=useState(false);
  const [day,setDay]=useState("");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [search,setSearch]=useState("");
  const seq=useRef(0);
  const refresh=useCallback(async()=>{
    const id=++seq.current;
    try {
      const data=await api<Board>(base,{signal:AbortSignal.timeout(20000)});
      if(seq.current===id) setBoard(data);
    } catch(e) {if(seq.current===id)setError(e instanceof Error?e.message:"刷新失败")}
  },[]);
  const generating=real?.items.some(running)||real?.jobs?.some(r=>["working","queued"].includes(r.status));
  useEffect(()=>{
    void refresh();
    const tick=()=>{if(!document.hidden)void refresh()};
    window.addEventListener("plan:work-changed",tick);
    const timer=window.setInterval(tick,generating?4000:30000);
    document.addEventListener("visibilitychange",tick);
    return ()=>{seq.current++;window.removeEventListener("plan:work-changed",tick);clearInterval(timer);document.removeEventListener("visibilitychange",tick)};
  },[refresh,generating]);
  useEffect(()=>{if(requested)void refresh()},[requested,refresh]);
  const post:Post=async(url,data)=>{
    if(busy) return false;
    setBusy(true);setError("");seq.current++;
    try{
      const result=await api<{id?:string}>(base+url,{method:"POST",body:data instanceof FormData?data:JSON.stringify(data)});
      if(result.id){setFocus(result.id);setFilter(6);setCalendar(false);setSearch("")}
      await refresh();
      window.dispatchEvent(new Event("plan:work-changed"));
      return true;
    } catch(e){setError(e instanceof Error?e.message:"操作失败");return false}
    finally{setBusy(false)}
  };
  if(!real)return <div className={s.work}><p>{error||"正在读取任务…"}</p>{error&&<button onClick={refresh}>重新加载</button>}</div>;
  const eligible=real.me.orgRole==="admin"&&!real.items.length&&!real.jobs?.length;
  const demo=eligible&&!hideDemo&&!history&&!studio&&!creating&&!direct;
  const board=demo?sampleBoard(real):real;
  const {items,me}=board;
  const canAssign=me.orgRole!=="employee";
  const lists=filters.map(([,match],i)=>items.filter(t=>i===5?!t.direct&&t.creator===me.id:match(t)));
  const anchor=day||china(new Date()).slice(0,10);
  const d0=new Date(anchor+"T00:00:00Z");
  const weekDates=Array.from({length:7},(_,i)=>new Date(+d0+(i-(d0.getUTCDay()+6)%7)*86400000).toISOString().slice(0,10));
  const matches=(value:string)=>week?weekDates.includes(dateName(value)):!day||dateName(value)===day;
  const byDay=(t:Task)=>(!unit||t.unitName===unit)&&(!state||t.status===state)&&(!member||t.person===member)&&
    ((!kind||kind==="计划")&&!!t.due&&matches(t.due)||(!kind||kind==="交付")&&t.versions.some(v=>matches(v.at))||(!kind||kind==="事件")&&t.events.some(v=>matches(v.at))||kind==="会议"&&!!t.meeting&&matches(t.events[0].at));
  const filtered=(calendar?items.filter(t=>!t.personal && byDay(t)):lists[filter]).filter(t=>
    [t.title,t.person,t.receiverName,t.criteria,...t.versions.map(v=>v.filename),...t.events.map(e=>e.label)].join(" ").toLowerCase().includes(search.trim().toLowerCase()));
  const selected=items.find(t=>t.id===focus);
  const privateRows=entries(items);
  const expiring=privateRows.filter(e=>e.version.expires*1000-Date.now()<=86400000).length;
  const entry=preview&&privateRows.find(e=>e.task.id===preview.key&&e.version.id===preview.id);
  const open=(id:string)=>{setPreview(undefined);setCreating(false);setFocus(id);setError("")};
  const begin=(task?:Task)=>{setParent(task);setCreating(true);setError("")};
  const counters=<div className={s.counters}>{filters.slice(0,4).map(([label],i)=>
    <button key={label} aria-pressed={filter===i&&!calendar} onClick={()=>{setFilter(i);setCalendar(false);setSearch("")}}>
      <span>{label}</span><b>{lists[i].length}</b></button>)}</div>;
  const rows=(compact?filtered.slice(0,8):filtered).map(t=>
    <button key={t.id} className={s.line} aria-pressed={focus===t.id} onClick={()=>open(t.id)}>
      <span><strong>{t.parent?"子任务 · ":""}{t.title}</strong><small>{t.person}　{t.personal?"委托小秘 · "+stamp(t.events[0].at):t.direct?"投稿 · "+stamp(t.events[0].at):<>负责　<span className={overdue(t)?s.late:""}>{overdue(t)?"已逾期 · ":""}{stamp(t.due)} 截止 {active(t)&&remaining(t.due)}</span></>}
      {calendar && !!t.versions.length && "　已提交 "+t.versions.length+" 版"}</small></span><Tag task={t}/>
    </button>);
  return <><section className={compact&&!history?"home-frame":s.work}>
    {eligible&&!history&&<div className="sample-switch">
      <span>{demo?"演示数据 · LUMORI 洗护上新周":"真实工作区 · 暂无任务"}</span>
      <button onClick={()=>{hide(!hideDemo);setFilter(6);setUnit("");setMember("");setKind("");setState("");setDay("");setSearch("");setFocus("");
        try{sessionStorage.setItem("plan-hide-demo",hideDemo?"0":"1")}catch{}
      }}>{demo?"查看真实数据":"预览演示数据"}</button>
    </div>}
    {compact&&!history?<Overview key={String(demo)} board={board} label={status} open={open} all={go!} lists={lists}
      studio={run=>{if(demo&&run)return open(run);setSelection({run});setStudio("runs")}} history={()=>setHistory(true)} expiring={expiring}/>:<>
    <div className={s.row}>
      {history?<h2><History size={20}/>我的七天历史</h2>:<h2><ListChecks size={20}/>{compact?"今日待处理":"团队任务"}</h2>}
      <div className={s.actions}>
        <button onClick={()=>setStudio(history?"files":"runs")}><Sparkles size={16}/>{history?"我的七天文件":"小秘工作室"}{(board.unread||0)>0&&<b>{board.unread} 未读</b>}</button>
        <button aria-pressed={history} onClick={()=>{setHistory(!history);setError("");void refresh()}}>
          {history?<><ChevronLeft size={16}/>返回任务</>:<><History size={16}/>我的七天历史{expiring>0&&<span className={s.late}>{expiring} 稿即将到期</span>}</>}
        </button>
        {!history&&(compact ? <button onClick={go}>任务中心 <ArrowRight size={15}/></button>:<>
          <button aria-label="刷新任务" onClick={()=>{setError("");void refresh()}}><RotateCw size={15}/></button>
          <button aria-pressed={calendar} onClick={()=>{setDay("");setCalendar(!calendar);setSearch("")}}><CalendarDays size={16}/>{calendar?"返回任务":"内容池日历"}</button>
          <button onClick={()=>{setDirect(true);setError("")}}><FileText size={15}/>自主投稿</button>
          {canAssign && <button className={s.primary} onClick={()=>begin()}><Plus size={16}/>新建任务</button>}
        </>)}
      </div>
    </div>
    {error && !selected && !creating && !direct && !entry && <p className={s.error}>{error}</p>}
    {history?<HistoryList items={items} choose={({task,version})=>{setError("");setPreview({key:task.id,id:version.id})}}/>:<>
    {!calendar&&!!(board.night||board.expiringFiles||board.urgent)&&<div className={s.notice}>昨晚至今早完成 {board.night||0} 项委托 · {board.urgent||0} 项私人委托需处理 · {board.expiringFiles||0} 份未提交文件将在 24 小时内到期</div>}
    {!calendar&&!!board.jobs?.length&&<div className={s.box}><h3>小秘在跟进</h3>{board.jobs.map(r=><button key={r.id} className={s.line} onClick={()=>{if(demo)return open(r.id);setSelection({run:r.id});setStudio("runs")}}><span><strong>{r.title}</strong><small>{r.notice||((r.due&&"期望 "+stamp(china(new Date(r.due*1000))))||"私人委托")}</small></span><b>{jobLabels[r.status]}</b></button>)}</div>}
    {!calendar && counters}
    {compact&&lists[8].length>0&&<button onClick={()=>setFilter(8)}>需我决定 {lists[8].length}</button>}
    {compact&&lists[7].length>0&&<button onClick={()=>setFilter(7)}>待提交 {lists[7].length}</button>}
    {!compact && !calendar && <div className={s.actions}>{filters.slice(4).map(([l],i)=><button key={l} aria-pressed={filter===i+4} onClick={()=>{setFilter(i+4);setSearch("")}}>{l} {lists[i+4].length}</button>)}</div>}
    {calendar&&<>
      <div className={s.actions}><button aria-pressed={!week} onClick={()=>setWeek(false)}>月历</button><button aria-pressed={week} onClick={()=>setWeek(true)}>周历</button><button onClick={()=>{setDay(china(new Date()).slice(0,10));setWeek(true)}}>本周</button>
        <button onClick={()=>{setDay("");setUnit("");setMember("");setState("");setKind("");setWeek(false)}}>重置筛选</button></div>
      {week?<><input aria-label="选择周" type="date" value={anchor} onChange={e=>setDay(e.target.value)}/><div className={s.month}>{weekDates.map(d=><button key={d} onClick={()=>{setDay(d);setWeek(false)}}>{d.slice(5)}<b>{items.filter(t=>!t.personal&&(dateName(t.due)===d||t.versions.some(v=>dateName(v.at)===d))).length}</b></button>)}</div></>:<Month items={items.filter(t=>!t.personal)} select={setDay} day={day}/>}
      <div className={s.filters}>
        <select aria-label="任务分类" value={kind} onChange={e=>setKind(e.target.value)}><option value="">所有分类</option>{["计划","交付","事件","会议"].map(k=><option key={k}>{k}</option>)}</select>
        <select aria-label="筛选部门" value={unit} onChange={e=>setUnit(e.target.value)}><option value="">所有部门</option>{[...new Set(items.map(t=>t.unitName))].map(n=><option key={n}>{n}</option>)}</select>
        <select aria-label="筛选成员" value={member} onChange={e=>setMember(e.target.value)}><option value="">所有成员</option>{[...new Set(items.map(t=>t.person))].map(n=><option key={n}>{n}</option>)}</select>
        <select aria-label="筛选状态" value={state} onChange={e=>setState(e.target.value)}><option value="">所有状态</option>{Object.entries(labels).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select>
      </div><p>匹配 {filtered.length} 项任务 · 同一任务重交只计一件</p>
    </>}
    {!compact && <input aria-label="搜索任务" placeholder="搜索任务、负责人、接收人或交付标准" value={search} onChange={e=>setSearch(e.target.value)}/>}
    {rows.length?<div className={s.taskList}>{rows}</div>:<div className={s.empty}><Inbox size={24}/>{search?"没有匹配的任务":calendar?"当天没有交付或截止事项":filter===6?"暂无任务":"暂无"+filters[filter][0]+"任务"}</div>}
    {!compact && <p><Clock3 size={13}/> 按截止时间排序 · 北京时间 · 仅本人可见私人稿</p>}
    {!compact&&board.metrics&&<Score metrics={board.metrics}/>}
    {!compact&&<details className={s.box} onToggle={e=>setPilot(e.currentTarget.open)}><summary>试点记录与成本</summary>{pilot&&<Pilot items={items} admin={me.orgRole==="admin"}/>}</details>}
    </>}
    </>}
    </section><div className={s.work} style={{display:"contents"}}>
    {studio&&<SecretaryDesk autoPlan={!!selection.task} first={studio} initialRun={selection.run} initialTask={selection.task?.id} initial={selection.task?.title} tasks={real.items.filter(t=>t.mine&&!t.direct&&active(t)).map(t=>({id:t.id,title:t.title,due:t.due}))} close={()=>{setStudio(undefined);setSelection({});void refresh()}} open={id=>{setStudio(undefined);setSelection({});void refresh();open(id)}}/>}
    {(direct || creating || selected || entry) && <Panel close={()=>{if(!busy){setPreview(undefined);setDirect(false);setCreating(false);setFocus("");setError("")}}}>
      {error&&<p role="alert" className={s.error}>{error}</p>}
      <fieldset disabled={busy}>
        {entry?<DraftPreview key={entry.task.id+entry.version.id} {...entry} post={post} back={()=>{setPreview(undefined);setError("")}} open={open}/>:
        direct?<Direct post={post} close={()=>setDirect(false)}/>:creating?<NewTask board={board} post={post} parent={parent} close={()=>setCreating(false)}/>:
        selected && <><div className={s.row}><h3>任务详情</h3><button aria-label="关闭" onClick={()=>{setFocus("");setError("")}}><X size={17}/></button></div>
          {demo?<SampleDetail task={selected} label={status(selected)}/>:<Detail delegate={(task,run)=>{setSelection({task,run});setFocus("");setStudio(run?"runs":"new")}} key={selected.id+":"+selected.revision+":"+(selected.draft?.state||"")} task={selected} board={board} post={post} split={()=>begin(selected)} open={open}/>}</>}
      </fieldset>
    </Panel>}
  </div></>
}

function Panel({close,children}:{close:()=>void;children:React.ReactNode}){
  const ref=useRef<HTMLDialogElement>(null);
  useEffect(()=>{const dialog=ref.current!;dialog.showModal();return ()=>dialog.close()},[]);
  return <dialog aria-label="任务操作" ref={ref} onCancel={e=>{e.preventDefault();close()}}>{children}</dialog>
}
