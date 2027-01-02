import {useEffect, useState} from "react";
import {ArrowRight, Clock3, Download, FileText, History, Trash2, X} from "lucide-react";
import {api} from "../lib/api";
import type {Task, Post} from "./Work";
import s from "./Work.module.css";

export type DraftInfo = {id:string; number:number; source:string; created:number; expires:number};
type Entry = {task:Task; version:DraftInfo};
const timestamp=(at:number)=>new Date(at*1000+8*3600000).toISOString().slice(0,19).replace("T"," ");
const soon=(v:DraftInfo)=>v.expires*1000-Date.now()<=86400000;

export function entries(items:Task[]){
  return items.flatMap(task=>(task.history||[]).filter(v=>v.expires*1000>Date.now())
    .map(version=>({task,version}))).sort((a,b)=>b.version.created-a.version.created);
}

export function HistoryList({items,choose,inline=false}:{items:Task[];choose:(item:Entry)=>void;inline?:boolean}){
  const [query,setQuery]=useState("");
  const [expiring,setExpiring]=useState(false);
  const all=entries(items);
  const count=all.filter(e=>soon(e.version)).length;
  const rows=all.filter(({task,version})=>(!expiring||soon(version)) &&
    [task.title,version.source,"第 "+version.number+" 稿"].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  return <div className={s.stack}>
    {!inline && <>
      <p>仅本人可见。任务私稿和小秘生成的文字分别保存 7 天，选稿或确认不会延长保存时间。以下均为北京时间。</p>
      <div className={s.actions}>
        <button aria-pressed={!expiring} onClick={()=>setExpiring(false)}>全部私稿 {all.length}</button>
        <button aria-pressed={expiring} onClick={()=>setExpiring(true)}><Clock3 size={15}/>24 小时内到期 {count}</button>
      </div>
      <input type="search" aria-label="搜索私稿" placeholder="搜索任务名称、来源或稿号" value={query} onChange={e=>setQuery(e.target.value)}/>
    </>}
    {rows.map(({task,version:v})=><button key={task.id+":"+v.id} className={s.line} onClick={()=>choose({task,version:v})}>
      <span><strong>{!inline&&task.title+" · "}第 {v.number} 稿</strong>
        {v.id===task.draft?.id && <span className={s.current}>当前稿</span>}
        <small>{v.source}　{timestamp(v.created)} 保存</small>
        <small className={soon(v)?s.late:""}>{soon(v)?"即将到期 · ":""}{timestamp(v.expires)} 到期</small>
      </span><ArrowRight size={16}/>
    </button>)}
    {!rows.length && <div className={s.empty}><History size={19}/>{!all.length?"近七天没有保存的文字私稿":"没有符合条件的私稿"}</div>}
  </div>
}

export function DraftPreview({task,version,post,back,open,dirty=false}:Entry & {
  post:Post; back:()=>void; open?:(id:string)=>void; dirty?:boolean;
}){
  const [body,setBody]=useState("");
  const [error,setError]=useState("");
  const [removing,setRemoving]=useState(false);
  const [compare,setCompare]=useState(false);
  const url="/api/auth/work/"+task.id+"/drafts/"+version.id;
  const isCurrent=task.draft?.id===version.id;
  const editable=["active","returned"].includes(task.status);
  const running=task.draft?.state==="running";
  useEffect(()=>{
    const controller=new AbortController();
    api<{text:string}>(url,{signal:controller.signal}).then(d=>setBody(d.text)).catch(e=>{
      if(!controller.signal.aborted)setError(e.message);
    });
    const timer=setTimeout(()=>{controller.abort();setBody("");setError("该稿已到期")},Math.max(0,version.expires*1000-Date.now()));
    return ()=>{controller.abort();clearTimeout(timer)};
  },[url,version.expires]);
  async function download(){
    try {
      const data=await api<{text:string}>(url);
      const link=document.createElement("a");
      link.href=URL.createObjectURL(new Blob([data.text],{type:"text/plain;charset=utf-8"}));
      link.download=task.title.replace(/[\\/:*?"<>|]/g,"_")+"-第"+version.number+"稿.txt";
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),1000);
    } catch(e){setError(e instanceof Error?e.message:"下载失败")}
  }
  async function change(action:"select_draft"|"delete_draft"){
    if(await post("/"+task.id+"/action",{action,revision:task.revision,version:version.id})){
      back();
      if(action==="select_draft")open?.(task.id);
    }
  }
  return <div className={s.stack}>
    <div className={s.row}><h3><FileText size={17}/>第 {version.number} 稿 · {version.source}</h3>
      <button aria-label="关闭私稿预览" onClick={back}><X size={16}/></button></div>
    <strong>{task.title}</strong>
    <p>{timestamp(version.created)} 保存<br/>{timestamp(version.expires)} 到期（北京时间）</p>
    {error?<p role="alert" className={s.error}>{error}</p>:!body?<p>正在读取私稿…</p>:<>
      <article>{body}</article>
      {compare&&task.draft&&<><h3>当前稿</h3><article>{task.draft.text}</article></>}
      {removing?<div className={s.stack}>
        <p className={s.error}>删除第 {version.number} 稿后无法恢复。{task.personal&&task.history?.length===1?"最后一稿删除后，这条私人委托也会移除。":"已提交的正式版本不受影响。"}</p>
        <div className={s.actions}><button onClick={()=>setRemoving(false)}>取消</button>
        <button className={s.danger} onClick={()=>change("delete_draft")}>确认删除</button></div>
      </div>:<>
        <div className={s.actions}>
          {!isCurrent&&task.draft?.text&&<button aria-pressed={compare} onClick={()=>setCompare(!compare)}>{compare?"收起对照":"对照当前稿"}</button>}
          <button onClick={download}><Download size={15}/>下载文字</button>
          <button disabled={dirty||running} className={s.danger} onClick={()=>setRemoving(true)}><Trash2 size={15}/>删除私稿</button>
        </div>
        {dirty&&<p>请先保存当前修改，再切换或删除私稿。</p>}
        {editable&&!isCurrent&&<button disabled={dirty||running} className={s.primary} onClick={()=>change("select_draft")}>选用此稿并继续编辑</button>}
        {open&&(isCurrent||!editable)&&<button className={s.primary} onClick={()=>open(task.id)}>{editable?"继续编辑当前稿":"查看任务"}</button>}
        {editable&&!isCurrent&&<p>选用后保留其他版本，确认成稿后才能提交。</p>}
      </>}
    </>}
  </div>
}

export function TaskHistory({task,post,dirty}:{task:Task;post:Post;dirty:boolean}){
  const [id,setId]=useState("");
  const version=task.history?.find(v=>v.id===id);
  if(!task.history?.length)return null;
  return <details className={s.box}>
    <summary>查看私人版本（{task.history.length}）</summary>
    {version?<DraftPreview key={version.id} task={task} version={version} post={post} dirty={dirty} back={()=>setId("")}/>:
      <HistoryList items={[task]} choose={e=>setId(e.version.id)} inline/>}
  </details>
}
