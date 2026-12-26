"use client";

import { useRef, useState } from "react";
import { PromptStudio, type Template } from "./PromptStudio";
import { Bot, Layers, History } from "lucide-react";
import { api } from "../lib/api";
import s from "./agent.module.css";

export const fields = {routing:"工具选择", knowledge:"知识库使用", answer:"回答格式"};
export const slots = Object.keys(fields) as (keyof typeof fields)[];
export type Overrides = Partial<Record<keyof typeof fields,string>>;
type Company = Required<Overrides> & {name:string;identity:string;version:number;prompts?:Record<string,string>};
export type Enterprise = {active:Company;draft:Company|null;versions:Company[];defaults:Company;library:Template[]};
type Resolved = {
  planning:string;cloud:string;skills:{id:string;name:string;skill:string}[];
  sources:Record<keyof typeof fields,string>;departmentVersion:number;enterpriseVersion:number;
  planningEnabled:boolean;cloudEnabled:boolean;simulation:boolean;bases:string[]|null;cloudBases:string[];
};
const root="/api/admin/agents";

export function Effective({team,edit,bases}:{team:string;edit:object;bases:{id:string;name:string}[]}) {
  const [result,setResult]=useState<Resolved>();
  const [error,setError]=useState("");
  const [pending,setPending]=useState(false);
  const request=useRef(0);
  async function show(preview:boolean){
    const id=++request.current;
    setPending(true);setError("");setResult(undefined);
    try{
      const value=await api<Resolved>(root+"/"+team+"/effective",{
        method:"POST",body:JSON.stringify(preview?edit:{})
      });
      if(id===request.current)setResult(value);
    }catch(e){setError(e instanceof Error?e.message:"无法预览配置");}
    finally{if(id===request.current)setPending(false)}
  }
  return <section className={s.panel}>
    <h3><Layers size={17}/>指令与授权预览</h3>
    <p>仅预览该部门的指令和技能。个人知识库权限与只读 MCP 在员工请求时另行核对，预览不会调用模型。</p>
    <div className={s.row}>
      <button type="button" className={s.secondary} disabled={pending} onClick={()=>show(false)}>查看生效配置</button>
      <button type="button" className={s.secondary} disabled={pending} onClick={()=>show(true)}>预览当前编辑</button>
    </div>
    {pending&&<p role="status">正在装配…</p>}
    {error&&<p role="alert">{error}</p>}
    {result&&<div className={s.resolved}>
      <strong>{result.simulation?"模拟 · 未发布":"当前生效"} · 企业 V{result.enterpriseVersion} / 部门 V{result.departmentVersion}</strong>
      <p>{slots.map(k=>fields[k]+" · "+result.sources[k]).join("　")}</p>
      <details open><summary>技能规划指令 · {result.planningEnabled?"需员工确认":"已关闭"}</summary>
        <div className={s.prompt}>{result.planning}</div></details>
      <details><summary>云端问答附加指令 · {result.cloudEnabled?"需资料审批和员工确认":"已关闭"}</summary>
        <div className={s.prompt}>{result.cloud}</div></details>
      <details><summary>可装配技能 · {result.skills.length} 项</summary>
        {result.skills.map(t=><p key={t.id}><b>{t.name}</b>　{t.skill}</p>)}</details>
      <p>知识库范围 · {result.bases===null?"沿用个人授权":bases.filter(b=>result.bases?.includes(b.id)).map(b=>b.name).join("、")||"未开放"}</p>
      <p>允许云端使用 · {result.cloudEnabled?bases.filter(b=>result.cloudBases.includes(b.id)).map(b=>b.name).join("、")||"未开放":"未开放"}</p>
    </div>}
  </section>;
}

export function EnterpriseAssistant({value,names,bases,onChange,busy,work,studio,configs}:{
  studio:boolean;configs:Record<string,unknown>;value:Enterprise; names:Record<string,string>;bases:{id:string;name:string}[];
  onChange:(value:Enterprise,message:string)=>void;
  busy:boolean;work:(fn:()=>Promise<void>)=>Promise<void>;
}){
  const [draft,setDraft]=useState(value.draft||value.active);
  const [team,setTeam]=useState("commerce");
  const restore=(source:Company)=>setDraft({...source,prompts:source.prompts||{},version:value.active.version});
  const save=(action:"draft"|"publish")=>work(async()=>{
    const result=await api<Company>(root+"/enterprise/"+action,{method:"PUT",body:JSON.stringify(draft)});
    const publishing=action==="publish";
    setDraft(result);
    onChange(publishing?{...value,active:result,draft:null,versions:[value.active,...value.versions].slice(0,10)}:
      {...value,draft:result},publishing?"企业助手已发布。下次请求按各部门权限和新指令执行。":"企业草稿已保存。线上仍使用发布版。");
  });
  const buttons=<div className={s.row}>
    <button type="button" className={s.secondary} onClick={()=>save("draft")}>保存企业草稿</button>
    <button type="button" className={s.primary} onClick={()=>{if(confirm("将全部企业草稿（含提示词）发布到三个部门？部门权限保持不变。"))void save("publish")}}>发布到全部门</button>
    <small>企业助手与提示词共用版本 · V{value.active.version}{JSON.stringify(draft)!==JSON.stringify(value.draft||value.active)?" · 改动未保存":value.draft?" · 草稿已保存":""}</small>
  </div>;
  if(studio)return <fieldset disabled={busy} style={{border:0,padding:0,margin:0,minWidth:0,display:"grid",gap:14}}>
    {buttons}
    <PromptStudio library={value.library} values={draft.prompts||{}} active={value.active.prompts||{}} change={prompts=>setDraft({...draft,prompts})} names={names} configs={configs}/>
  </fieldset>
  return <fieldset className={s.columns} disabled={busy}>
    <section className={s.panel}>
      <h3><Bot size={18}/>企业主助手 · V{value.active.version}{value.draft?" · 有草稿":""}</h3>
      <p>所有部门共用身份与默认规则。部门可单独调整三项规则，工具、知识库及外发权限保持独立。</p>
      <label>企业助手名称<input value={draft.name} maxLength={30} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
      <label>企业身份与职责<textarea rows={4} maxLength={1200} value={draft.identity} onChange={e=>setDraft({...draft,identity:e.target.value})}/></label>
      {slots.map(k=><label key={k}>{fields[k]}<textarea rows={3} value={draft[k]} maxLength={600} onChange={e=>setDraft({...draft,[k]:e.target.value})}/></label>)}
      <small>这些内容用于模型规划或云端问答。请勿填写密钥和内部敏感信息。本地业务计算仍按固定规则执行。</small>
      {buttons}
    </section>
    <div className={s.page}>
      <section className={s.panel}>
        <h3>按部门检查</h3>
        <p>将左侧编辑内容与所选部门的已发布岗位配置组合。</p>
        <div className={s.tabs}>{Object.entries(names).map(([k,label])=><button type="button" key={k} aria-pressed={team===k} onClick={()=>setTeam(k)}>{label}</button>)}</div>
      </section>
      <Effective key={JSON.stringify([team,draft,value.active.version])} team={team} edit={{company:draft}} bases={bases}/>
      <section className={s.panel}><h3><History size={17}/>版本管理</h3>
        <p>保留最近 10 个历史版本。载入后可以继续编辑，重新发布后才生效。</p>
        <div className={s.row}>
          <button type="button" className={s.secondary} onClick={()=>restore(value.active)}>载入发布版</button>
          <button type="button" className={s.secondary} onClick={()=>restore(value.defaults)}>恢复内置内容</button>
          {value.versions.map(v=><button type="button" className={s.secondary} key={v.version} onClick={()=>restore(v)}>载入 V{v.version}</button>)}
        </div>
      </section>
    </div>
  </fieldset>
}
