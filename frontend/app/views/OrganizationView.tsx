"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight, Building2, CheckCircle2, ChevronRight, Pencil, Plus, Search, Trash2, Users, X } from "lucide-react";

import { api } from "../lib/api";
import s from "./Organization.module.css";

export const roleTitles = {admin:"系统管理员", owner:"老板", manager:"部长", employee:"员工"};
type Role = keyof typeof roleTitles;
type Person = {
  id:string; username:string; enabled:boolean; orgRole:Role; unitId:string; unitName:string; toolGroup?:string;
};
type Unit = {id:string; name:string; head:string; builtin:boolean};
export type Directory = {version:number; me:Person; units:Unit[]; people:Person[]};
type Editor = {action:"create"} | {action:"rename" | "remove"; unit:Unit} | {action:"assign"; person:Person};
const tools:Record<string,string> = {finance:"财务", commerce:"电商", hr:"人事", "":"基础"};
const actions = {create:"新建部门", rename:"修改部门名称", remove:"删除空部门", assign:"调整岗位"};
const active = (list:Person[]) => list.filter(p => p.enabled).length;

function EditDialog({data, editor, close, saved}:{
  data:Directory; editor:Editor; close:()=>void; saved:(data:Directory)=>void
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const person = editor.action === "assign" ? editor.person : undefined;
  const unit = "unit" in editor ? editor.unit : undefined;
  const [unitId,setUnit] = useState(unit?.id ?? person?.unitId ?? "");
  const [position,setPosition] = useState<Role>(person?.orgRole ?? "employee");
  const [name,setName] = useState(unit?.name ?? "");
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const head = data.units.find(u => u.id === unitId)?.head;
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  async function submit(event:FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      const body = JSON.stringify({action:editor.action, version:data.version, unitId,
        userId:person?.id, position, name:name.trim()});
      saved(await api<Directory>("/api/auth/organization", {method:"POST",body}));
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败，请刷新后重试");
      setBusy(false);
    }
  }
  return <dialog ref={ref} className={s.dialog} aria-labelledby="org-edit" onCancel={e=>busy?e.preventDefault():close()}>
    <form onSubmit={submit}>
      <div className={s.row}><h2 id="org-edit">{actions[editor.action]}</h2>
        <button type="button" aria-label="关闭" disabled={busy} onClick={close}><X size={18}/></button></div>
      {person ? <>
        <strong>{person.username}</strong>
        <label>岗位<select value={position} onChange={e=>setPosition(e.target.value as Role)}>
          <option value="employee">员工</option>
          {person.enabled && <option value="manager">部长</option>}
          {person.enabled && data.me.orgRole === "admin" && <option value="owner">老板</option>}
        </select></label>
        {position !== "owner" && <label>所属部门<select required={position==="manager"} value={unitId} onChange={e=>setUnit(e.target.value)}>
          <option value="">未分配</option>{data.units.map(u=><option key={u.id} value={u.id}>{u.name}</option>)}
        </select></label>}
        {position==="manager" && head && head!==person.username &&
          <p className={s.warning}>保存后，原部长 {head} 将转为该部门员工。</p>}
        {position==="owner" && <p className={s.warning}>老板可以查看全公司成员、维护部门和任命部长。</p>}
        <p>岗位调整会保留现有工具和知识库权限。调岗时请由系统管理员在用户管理中核对授权。</p>
      </> : editor.action==="remove" ? <p>确认删除空部门「{name}」？</p> :
        <label>部门名称<input autoFocus required maxLength={40} value={name} onChange={e=>setName(e.target.value)} placeholder="例如 设计部"/></label>}
      {error && <p role="alert" className={s.warning}>{error}</p>}
      <footer><button type="button" disabled={busy} onClick={close}>取消</button>
        <button className={editor.action==="remove"?s.danger:s.primary} disabled={busy}>{busy?"保存中…":editor.action==="remove"?"删除":"保存"}</button></footer>
    </form>
  </dialog>;
}

export function OrganizationView({data,home,open,tools:links,saved,initialFilter="*"}:{
  data:Directory; home:boolean; initialFilter?:string; open:(id:string,unit?:string)=>void; tools:Record<string,string>; saved:(d:Directory)=>void
}) {
  const [filter,setFilter] = useState(initialFilter);
  const [preview,setPreview] = useState<(Directory & {tools:Record<string,string>})|null>(null);
  const [pending,setPending] = useState(false);
  const [previewError,setPreviewError] = useState("");
  async function previewHome(userId:string) {
    setPending(true);
    setPreviewError("");
    try {
      setPreview(await api<Directory & {tools:Record<string,string>}>("/api/auth/organization?preview="+encodeURIComponent(userId)));
    } catch (e) {
      setPreviewError(e instanceof Error ? e.message : "预览失败，请刷新后重试");
    } finally { setPending(false); }
  }
  useEffect(()=>{
    if (filter && filter!=="*" && !data.units.some(u=>u.id===filter)) setFilter("*");
    if (preview && !data.people.some(p=>p.id===preview.me.id && p.enabled && p.orgRole===preview.me.orgRole && p.unitId===preview.me.unitId)) setPreview(null);
  },[data,filter,preview]);
  const [search,setSearch] = useState("");
  const [editor,setEditor] = useState<Editor|null>(null);
  const [notice,setNotice] = useState("");
  const {people,units,me} = data;
  const admin = me.orgRole==="admin";
  const manage = admin || me.orgRole==="owner";
  const unassigned = people.filter(p=>p.orgRole==="employee" && !p.unitId);
  const visible = people.filter(p=>(filter==="*" || (filter ? p.unitId===filter : unassigned.includes(p))) &&
    p.username.toLowerCase().includes(search.trim().toLowerCase()));
  const selected = units.find(u=>u.id===filter);
  const members = (id:string)=>people.filter(p=>p.unitId===id);
  const group = me.orgRole==="manager";
  const needsHead = units.filter(u=>!u.head);
  if (!home && admin && preview) return <div className={s.page}>
    <section className={s.panel}>
      <div className={s.row}>
        <div><h2>{preview.me.username} · 首页预览</h2>
        <p>仅预览岗位信息和工具入口。当前仍以系统管理员身份登录。</p></div>
        <button className={s.primary} onClick={()=>setPreview(null)}>退出预览</button>
      </div>
    </section>
    <div inert><OrganizationView data={preview} tools={preview.tools} home open={()=>{}} saved={()=>{}}/></div>
  </div>;
  if (home) return <div className={s.page}>

    <section className={s.panel}>
      <div className={s.row}><div><p>{roleTitles[me.orgRole]} · {me.unitName}</p>
        <h2>{manage?"公司概览":group?"我的部门":"你好，"+me.username}</h2></div>
        {manage || group ? <button className={s.primary} onClick={()=>open("organization")}>{manage?"管理组织":"查看成员"}<ArrowRight size={15}/></button> :
        <button className={s.primary} onClick={()=>open("assistant")}>打开 AI 小秘 <ArrowRight size={15}/></button>}</div>
      <div className={s.stats}>
        {manage ? <><div>部门数<b>{units.length}</b></div><div>启用账号<b>{active(people)}</b></div>
           <div>待任命部长<b>{needsHead.length}</b></div><div>未分配员工<b>{unassigned.length}</b></div></> :
         group ? <><div>部门成员<b>{people.length}</b></div><div>启用账号<b>{active(people)}</b></div><div>部长<b>{me.username}</b></div></> :
         <><div>所属部门<b>{me.unitName}</b></div><div>直属部长<b>{units[0]?.head || "暂未任命"}</b></div></>}
      </div>
    </section>

    {manage && <section className={s.panel}><h2>组织提醒</h2>
      {manage && (needsHead.length || unassigned.length) ? <>
        {unassigned.length>0 && <button className={s.line} onClick={()=>open("organization","")}>{unassigned.length} 名员工尚未分配部门<ChevronRight size={16}/></button>}
        {needsHead.map(u=><button key={u.id} className={s.line} onClick={()=>open("organization",u.id)}>{u.name} · 待任命部长<ChevronRight size={16}/></button>)}
      </> : <p className={s.empty}><CheckCircle2 size={18}/>暂无待处理事项</p>}
    </section>}
    <section className={s.panel}><h2>常用入口</h2><div className={s.quick}>
      <button onClick={()=>open("assistant")}>AI 小秘 <ArrowRight size={14}/></button>
      {Object.entries(links).filter(([k])=>k!=="account").map(([k,label])=><button key={k} onClick={()=>open(k)}>{label}<ArrowRight size={14}/></button>)}
      <button onClick={()=>open("account")}>我的记录 <ArrowRight size={14}/></button>
    </div></section>
  </div>;

  return <div className={s.page}>
    <section className={s.panel}>
      <div className={s.row}><div><h2>{manage?"组织管理":me.unitName}</h2>
        <p>{manage?"维护部门和岗位，工具权限在用户管理中单独配置。":"仅显示本部门成员。"}</p></div>
        <div className={s.buttons}>{admin && <button onClick={()=>open("users")}><Users size={15}/>用户管理</button>}
        {manage && <button className={s.primary} onClick={()=>setEditor({action:"create"})}><Plus size={16}/>新建部门</button>}</div>
      </div>
      {previewError && <p role="alert" className={s.warning}>{previewError}</p>}
      {notice && <p role="status" className={s.success}>{notice}</p>}
      {manage && <div className={s.units}>
        {[{id:"*", name:"全部成员",head:""}, ...units, {id:"",name:"未分配",head:""}].map(u=>
          <button key={u.id} aria-pressed={filter===u.id} onClick={()=>{setFilter(u.id);setSearch("")}}>
            <strong><Building2 size={16}/>{u.name}</strong>
            <span>{u.id==="*"?people.length:!u.id?unassigned.length:members(u.id).length} 人
            {u.id!=="*" && u.id && (" · "+(u.head?"部长 "+u.head:"待任命部长"))}</span>
          </button>)}
      </div>}
    </section>
    <section className={s.panel}>
      <div className={s.row}><div className={s.buttons}><h2>{selected?.name || (filter?"成员名单":"未分配员工")} · {visible.length}</h2>
        {manage && selected && <>
          <button onClick={()=>setEditor({action:"rename",unit:selected})}><Pencil size={14}/>改名</button>
          {!selected.builtin && !members(filter).length && <button onClick={()=>setEditor({action:"remove",unit:selected})}><Trash2 size={14}/>删除空部门</button>}
        </>}</div>
        <label className={s.find}><Search size={16}/><input aria-label="搜索成员" value={search} placeholder="搜索成员" onChange={e=>setSearch(e.target.value)}/></label>
      </div>
      <div className={s.scroll}><table><thead><tr><th>成员</th><th>所属部门</th><th>岗位</th>{admin&&<th>工具权限</th>}<th>账号状态</th>{manage&&<th>操作</th>}</tr></thead>
      <tbody>{visible.map(p=><tr key={p.id}>
        <td><strong>{p.username}</strong></td><td data-label="所属部门">{p.unitName}</td><td data-label="岗位"><span className={s.tag}>{roleTitles[p.orgRole]}</span></td>
        {admin && <td data-label="工具权限">{p.orgRole==="admin"?"全部":tools[p.toolGroup || ""]}</td>}
        <td data-label="账号状态" className={p.enabled?s.success:""}>{p.enabled?"已启用":"已停用"}</td>
        {manage && <td>{p.orgRole==="admin" || (!admin && p.orgRole==="owner") ? "—" :
          <div className={s.buttons}><button onClick={()=>setEditor({action:"assign",person:p})}>调整岗位</button>
            {admin && p.enabled && <button disabled={pending} onClick={()=>previewHome(p.id)}>预览首页</button>}
          </div>}</td>}
      </tr>)}</tbody></table></div>
      {!visible.length && <p className={s.empty}>{search?"没有匹配的成员":"暂无成员，请从全部成员中调整岗位。"}</p>}
    </section>
    {editor && <EditDialog data={data} editor={editor} close={()=>setEditor(null)} saved={next=>{
      saved(next);setEditor(null);setNotice("组织信息已保存");
      if(editor.action==="create") setFilter(next.units.find(u=>!units.some(old=>old.id===u.id))?.id || "*");
      if(editor.action==="remove") setFilter("*");
      setSearch("");
    }}/>}
  </div>;
}
