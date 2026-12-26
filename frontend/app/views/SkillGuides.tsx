"use client";

import { useEffect, useRef, useState } from "react";
import { BookOpen, ChevronRight, Play, RotateCcw } from "lucide-react";
import { api } from "../lib/api";
import s from "./agent.module.css";
import ui from "./skillGuides.module.css";

type Cap={key:string;name:string;team:string;mode:string;skill:string};
type Guide={version:number;title:string;enabled:boolean;example:string;triggers:string[];steps:string[]};
type Detail={active:Guide;draft:Guide|null;defaults:Guide;history:Guide[]};
type Trial={matched:boolean;enabled:boolean;authorized:boolean;steps:string[]};
type Editor=Omit<Guide,"steps"|"triggers">&{steps:string;triggers:string};
const edit=(g:Guide):Editor=>({...g,steps:g.steps.join("\n"),triggers:g.triggers.join("、")});
const path=(key:string)=>"/api/admin/agents/guides/"+encodeURIComponent(key);
const teams:Record<string,string>={commerce:"电商部",finance:"财务部",hr:"人事部"};

export function SkillGuides({items,onSave}:{items:Cap[];onSave:()=>Promise<void>}){
  const [key,select]=useState(items[0].key);
  const [detail,setDetail]=useState<Detail>();
  const [form,setForm]=useState<Editor>();
  const [trial,setTrial]=useState<Trial>();
  const [notice,tell]=useState("");
  const [busy,lock]=useState(false);
  const [revision,reload]=useState(0);
  const seq=useRef(0);
  const cap=items.find(c=>c.key===key)!;
  const dirty=!!form && !!detail && JSON.stringify(form)!==JSON.stringify(edit(detail.draft||detail.active));
  function display(d:Detail){
    setDetail(d);
    setForm(edit(d.draft||d.active));
    setTrial(undefined);
  }
  useEffect(()=>{
    const id=++seq.current;
    setDetail(undefined);setForm(undefined);setTrial(undefined);tell("");
    api<Detail>(path(key)).then(d=>{if(id===seq.current)display(d)})
      .catch(()=>{if(id===seq.current)tell("读取手册失败，请重新加载。")});
    return ()=>{seq.current++};
  },[key,revision]);
  const discard=()=>!dirty||confirm("这份手册有未保存的修改，确认放弃？");
  function patch(values:Partial<Editor>){
    if(form)setForm({...form,...values});
    setTrial(undefined);tell("");
  }
  function restore(g:Guide){
    if(detail&&discard())patch({...edit(g),version:detail.active.version});
  }
  async function submit(action:"draft"|"publish"|"trial"){
    if(!form||busy)return;
    const steps=form.steps.split("\n").map(t=>t.trim()).filter(Boolean);
    const triggers=form.triggers.split(/[、,，\n]/).map(t=>t.trim()).filter(Boolean);
    const guide={...form,steps,triggers};
    if(!form.title.trim()||!form.example.trim()||!steps.length||steps.length>8||steps.some(t=>t.length>160)){
      tell("请填写标题、试用问题和 1–8 行步骤，每行不超过 160 字。");return;
    }
    if(triggers.length>8||triggers.some(t=>t.length<2||t.length>24)){
      tell("最多填写 8 个触发词，每个 2–24 字。");return;
    }
    if(action==="publish"&&!confirm(form.enabled?"确认发布这份手册？下次请求将使用新版本。":"确认停用这项助手技能？原工具的手动权限保持不变。"))return;
    lock(true);tell("");setTrial(undefined);
    try{
      if(action==="trial"){
        setTrial(await api<Trial>(path(key)+"/trial",{method:"POST",body:JSON.stringify({question:guide.example,guide})}));
      }else{
        const d=await api<Detail>(path(key)+"/"+action,{method:"PUT",body:JSON.stringify(guide)});
        display(d);
        tell(action==="draft"?"手册草稿已保存，员工仍使用发布版。":"已发布 V"+d.active.version+" · "+(d.active.enabled?"已启用":"已停用"));
        await onSave();
      }
    }catch(e){tell(e instanceof Error?e.message:"操作失败，请检查网络。")}
    finally{lock(false)}
  }
  return <div className={ui.layout}>
    <section className={s.panel}>
      <h3><BookOpen size={17}/>技能手册</h3>
      <p>每项注册能力对应一份手册。按部门选择工具进行维护。</p>
      {Object.entries(teams).map(([id,label])=><div key={id} className={ui.group}>
        <small>{label}</small>
        {items.filter(c=>c.team===id).map(c=><button type="button" key={c.key} disabled={busy}
          aria-pressed={key===c.key} onClick={()=>{if(key!==c.key&&discard())select(c.key)}}>
          {c.name}<ChevronRight size={14}/></button>)}
      </div>)}
    </section>
    <div className={s.page}>
      <section className={s.panel}>
        <div className={s.row}><h3>{teams[cap.team]} · {cap.name}</h3>
          <button className={s.secondary} disabled={busy} onClick={()=>{if(discard())reload(n=>n+1)}}><RotateCcw size={15}/>重新载入</button>
        </div>
        <p>{cap.mode} · {cap.skill}</p>
        {notice&&<div className={s.notice} role="status">{notice}</div>}
        {!form&&!notice&&<p>正在读取技能手册…</p>}
        {form&&detail&&<fieldset disabled={busy} className={ui.editor}>
          <div className={s.row}><span>发布版 V{detail.active.version} · {detail.active.enabled?"已启用":"已停用"} {detail.draft?" · 已载入草稿":""}{dirty?" · 未保存":""}</span>
            <label className={s.tick}><input type="checkbox" checked={form.enabled} onChange={e=>patch({enabled:e.target.checked})}/>启用助手技能</label>
          </div>
          <label>手册名称<input value={form.title} maxLength={40} onChange={e=>patch({title:e.target.value})}/></label>
          <label>补充触发词<input placeholder="用顿号分隔，最多 8 个" value={form.triggers} onChange={e=>patch({triggers:e.target.value})}/></label>
          <label>操作步骤<textarea rows={6} placeholder="每行一步，最多 8 步" value={form.steps} onChange={e=>patch({steps:e.target.value})}/></label>
          <small>助手按关键词匹配，步骤供员工核对。手册不会改变工具权限、执行写入或发给模型。停用后仅关闭助手中的这项技能。</small>
          <label>试用问题<input maxLength={160} value={form.example} onChange={e=>patch({example:e.target.value})}/></label>
          <div className={s.row}>
            <button className={s.secondary} onClick={()=>submit("trial")}><Play size={15}/>测试匹配</button>
            <button className={s.secondary} onClick={()=>submit("draft")}>保存手册草稿</button>
            <button className={s.primary} onClick={()=>submit("publish")}>{form.enabled?"发布手册":"发布并停用"}</button>
          </div>
          {trial&&<div className={ui.result} role="status">
            <b>{!trial.enabled?"此版本已停用":!trial.authorized?"当前部门无授权或工具不可用":trial.matched?"匹配成功":"没有命中本手册的触发词"}</b>
            {!!trial.steps.length&&<ol>{trial.steps.map((t,i)=><li key={i}>{t}</li>)}</ol>}
            <small>只检查当前编辑内容与已发布的岗位权限，不执行工具或调用模型。</small>
          </div>}
          <details><summary>历史版本与恢复</summary>
            <p>仅载入到编辑区，需重新发布才生效。</p>
            <div className={s.row}>
              <button className={s.secondary} onClick={()=>restore(detail.active)}>载入发布版</button>
              <button className={s.secondary} onClick={()=>restore(detail.defaults)}>恢复内置手册</button>
              {detail.history.map(g=><button key={g.version} className={s.secondary} onClick={()=>restore(g)}>载入 V{g.version}</button>)}
            </div>
          </details>
        </fieldset>}
      </section>
    </div>
  </div>
}
