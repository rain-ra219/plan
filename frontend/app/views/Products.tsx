import {useState,useEffect,useRef,type Ref} from "react";
import {API_BASE,api} from "../lib/api";
import {RefreshCw, Search, Sparkles, ImagePlus, Box, ChevronDown} from "lucide-react";
import s from "./agent.module.css";

const fields={code:"产品编号",sku:"SKU",name:"产品名称",spec:"规格",category:"品类",use:"使用方法",caution:"注意事项",note:"管理员备注"};
type Item=Record<keyof typeof fields,string>&{preview?:string};
type Archive={version:number;live:Item[];draft:Item[];history:{version:number;at:string;items:Item[]}[];audit:{at:string;action:string;user:string;version:number}[]};
type Preview={items:Item[];sources:string[];errors:string[];version:number};
const path="/api/admin/archive";
const empty:Item={code:"",sku:"",name:"",spec:"",category:"",use:"",caution:"",note:""};
const labels:Record<string,string>={save:"保存草稿",remove:"移出草稿",restore:"载入旧版到草稿",discard:"放弃草稿变更",publish:"审核并发布到员工端"};
const template="data:text/csv;charset=utf-8,"+encodeURIComponent("\uFEFF"+Object.values(fields).join(",")+"\r\n");

export type ProductList={items:Item[];version?:number};
export function Products({employee,active,initial,refreshButton,ask}:{ask:(p:import("../chat/useSecretary").ProductHint)=>void;refreshButton?:Ref<HTMLButtonElement>;employee:boolean;active:boolean;initial?:ProductList}){
 const pendingList=useRef(!!initial);
 const [tab,select]=useState<"demo"|"live"|"draft">("live");
 const [items,setItems]=useState<Item[]>(initial?.items ?? []);
 const [archive,setArchive]=useState<Archive>();
 const [preview,setPreview]=useState<Preview>();
 const [files,setFiles]=useState<File[]>([]);
 const [editor,edit]=useState<Item>();
 const [editing,lock]=useState(false);
 const [query,search]=useState("");
 const [notice,say]=useState("");
 const [busy,wait]=useState(false);
 const [rev,reload]=useState(0);
 const [photoRev,refreshPhoto]=useState(0);
 const [version,mark]=useState(initial?.version ?? 0);
 const draft=tab==="draft"&&!employee;
 useEffect(()=>{
   if(!active){setArchive(undefined);setItems([]);edit(undefined);setFiles([]);return;}
   const preload=pendingList.current;
   pendingList.current=false;
   if(preload && tab==="live" && !rev)return;
   const c=new AbortController();
   wait(true);say("");setArchive(undefined);setPreview(undefined);
   const signal=c.signal;
   const read=async()=>{
     if(draft){
       const res=await api<Archive>(path,{signal});
       if(!signal.aborted)setArchive(res);
     }else{
       const res=await api<ProductList>(tab==="live"?"/api/products?internal=true&previews=true":"/api/products?internal=false",{signal});
       if(!signal.aborted){setItems(res.items);mark(res.version||0)}
     }
   };
   read().catch(()=>{if(!signal.aborted){setItems([]);mark(0);say("读取失败，请核对权限并刷新。")}}).finally(()=>{if(!signal.aborted)wait(false)});
   return ()=>c.abort();
 },[active,tab,draft,rev]);
 function add(list:FileList|null){
   const input=Array.from(list||[]).filter(f=>/\.(xlsx|csv)$/i.test(f.name)&&!f.name.startsWith("~$"));
   setPreview(undefined);setFiles(old=>[...old,...input]);say(input.length?"":"没有找到 XLSX 或 CSV");
 }
 async function inspect(){
   const form=new FormData();
   files.forEach(f=>form.append("files",f,f.webkitRelativePath||f.name));
   wait(true);say("");setPreview(undefined);
   try{
     const p=await api<Preview>(path+"/preview",{method:"POST",body:form});
     if(p.version!==archive?.version)throw Error("档案已有变化，请刷新后重新预览");
     setPreview(p);
   }catch(e){say((e as Error).message)}finally{wait(false)}
 }
 async function change(action:string,extra:object={}){
   if(!archive)return;
   if(action!=="save"&&!confirm(labels[action]+"？"+(action==="publish"?"员工将看到下方全部草稿内容，包括下架变更。":"")))return;
   wait(true);say("");
   try{
     const result=await api<Archive>(path+"/"+action,{method:"POST",body:JSON.stringify({version:archive.version,...extra})});
     setArchive(result);edit(undefined);setPreview(undefined);setFiles([]);search("");
     say(labels[action]+"成功。"+(["save","remove","restore"].includes(action)?"员工端仍保留原发布版。":""));
   }catch(e){say((e as Error).message)}finally{wait(false)}
 }
 async function reference(sku:string,file?:File){
   if(file && (file.size>2097152 || !["image/png","image/jpeg"].includes(file.type)))return say("请使用 2 MB 以内的 PNG 或 JPG。");
   if(!confirm(file?"允许将此原图、已发布的商品资料和员工的主图要求发送至已配置的生图服务？":"取消此规格的生图授权并移除原图？"))return;
   wait(true);
   try{
     const photo=file?await new Promise<string>((resolve,reject)=>{
       const reader=new FileReader();
       reader.onload=()=>resolve(String(reader.result));reader.onerror=()=>reject(Error("原图读取失败"));
       reader.readAsDataURL(file);
     }):"";
     await api(path+"/reference/"+encodeURIComponent(sku),{method:"PUT",body:JSON.stringify({version,photo})});
     setItems(old=>old.map(item=>item.sku===sku?{...item,preview:undefined}:item));
     refreshPhoto(n=>n+1);
     say(file?"原图已绑定，可在问答中直接生成主图。":"已移除原图。");
   }catch(e){say((e as Error).message)}finally{wait(false)}
 }
 const rows=draft?archive?.draft||[]:items;
 const filter=rows.filter(p=>[p.code,p.name,p.sku,p.spec,p.category].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
 const prior=(p:Item)=>archive?.live.find(i=>i.sku.toLowerCase()===p.sku.toLowerCase());
 const pending=(p:Item)=>!prior(p)?"新增":JSON.stringify(prior(p))===JSON.stringify(p)?"无变化":"更新";
 const removed=archive?.live.filter(p=>!rows.some(i=>i.sku.toLowerCase()===p.sku.toLowerCase()))||[];
 const changes=rows.filter(p=>pending(p)!=="无变化").length+removed.length;
 return <div className={s.page+" catalog"}>
  <section className={s.panel}>
   <div className={s.tabs+" catalog-tabs"}>
    {(["demo","live","draft"] as const).map(t=>employee&&t==="draft"?null:<button key={t} aria-pressed={tab===t} disabled={busy} onClick={()=>{if(t!==tab){setItems([]);mark(0)}select(t);search("");edit(undefined);setFiles([])}}>{{demo:"虚拟样例",live:"内部产品",draft:"导入与审核"}[t]}</button>)}
    <button ref={refreshButton} disabled={busy} onClick={()=>{edit(undefined);reload(x=>x+1)}}><RefreshCw size={14}/>刷新档案</button>
   </div>
   <p>{tab==="demo"?"虚拟数据仅供演练，与正式档案及真实库存隔离。":draft?"先保存到草稿，审核后员工才可查询。仅供内部使用，不向外部平台发布。":version?"内部发布版 V"+version+" · 仅供授权员工查询，不代表实时库存。":"尚无内部发布版。"}</p>
   {busy&&<p role="status">正在处理…</p>}{notice&&<div role="status">{notice}</div>}
   {draft&&archive&&<>
    <h3>批量导入</h3>
    <p>支持多选表格，也可连续选择多个文件夹。按 SKU 追加或更新，每批最多 20 个文件，总计 10 MB。编号列请保存为文本，保留前导零。<a href={template} download="产品导入模板.csv">下载 CSV 模板</a></p>
    <fieldset disabled={busy} style={{border:0,padding:0,minWidth:0}}>
     <div className={s.row}>
      <label>选择表格<input type="file" accept=".xlsx,.csv" multiple onChange={e=>{add(e.target.files);e.target.value=""}}/></label>
      <label>添加文件夹<input type="file" {...{webkitdirectory:""}} multiple onChange={e=>{add(e.target.files);e.target.value=""}}/></label>
     </div>
     {files.length>0&&<p>{files.map(f=>f.webkitRelativePath||f.name).join(" · ")}</p>}
     <div className={s.row}>
      <button className={s.primary} disabled={!files.length} onClick={inspect}>预览 {files.length} 个文件</button>
      <button className={s.secondary} onClick={()=>{setFiles([]);setPreview(undefined)}}>清空所选</button>
      <button className={s.secondary} onClick={()=>{lock(false);edit(empty)}}>手动新增规格</button>
     </div>
     {preview&&<div className={s.resolved}>
      <h3>待导入 {preview.items.length} 条</h3>
      {preview.errors.map((msg,i)=><p key={i} role="alert">{msg}</p>)}
      <div style={{maxHeight:270,overflow:"auto"}}>{preview.items.map((p,i)=><details key={i}><summary>{rows.some(r=>r.sku.toLowerCase()===p.sku.toLowerCase())?"覆盖草稿":"新增"} · {p.sku}　{p.name}　{p.spec}　{preview.sources[i]}</summary><p>{p.code} / {p.category} · {p.use} · {p.caution} · {p.note}</p></details>)}</div>
      <button className={s.primary} disabled={!!preview.errors.length||!preview.items.length} onClick={()=>change("save",{items:preview.items})}>确认导入草稿</button>
     </div>}
     {editor&&<form className={s.resolved+" archive-editor"} onSubmit={e=>{e.preventDefault();void change("save",{items:[editor]})}}>
       <div className={s.grid}>{(Object.keys(fields) as (keyof typeof fields)[]).map(k=><label key={k}>{fields[k]}<input required={k!=="note"} disabled={editing&&(k==="sku"||k==="code")} value={editor[k]} onChange={e=>edit({...editor,[k]:e.target.value})}/></label>)}</div>
       <div className={s.row}><button className={s.primary}>{rows.some(r=>r.sku.toLowerCase()===editor.sku.toLowerCase())?"更新已有规格":"保存新规格"}</button><button type="button" className={s.secondary} onClick={()=>edit(undefined)}>取消</button></div>
     </form>}
     <hr/><h3>审核草稿 · {changes} 项变更</h3>
     {removed.map(p=><p key={p.sku}>待下架　{p.sku} · {p.name}</p>)}
     <div className={s.row}><button className={s.primary} disabled={!changes||!!editor||!!preview||!!query} onClick={()=>change("publish")}>审核并发布到员工端</button>
      <button className={s.secondary} disabled={!changes} onClick={()=>change("discard")}>放弃草稿变更</button></div>
     <details><summary>版本与操作记录</summary>
      {archive.history.map(h=><p key={h.version}>V{h.version} · {h.items.length} 个规格 · {h.at} <button className={s.secondary} onClick={()=>change("restore",{target:h.version})}>载入到草稿</button></p>)}
      {archive.audit.map(a=><small key={a.version}>{a.at} · {labels[a.action]} · {a.user}</small>)}
     </details>
    </fieldset>
   </>}
  </section>
  <section className={s.panel}>
   <div className="catalog-head"><h3>{draft?"草稿明细":"产品档案"} <span>{new Set(rows.map(p=>p.code)).size} 款 · {rows.length} 个规格</span></h3><label className="find-field"><Search size={16}/>
   <input type="search" placeholder="输入编号、名称、规格或品类" value={query} onChange={e=>search(e.target.value)}/></label></div>
   <div className="catalog-grid">{filter.map(p=><article key={tab+p.sku}>
    <div className="catalog-art"><Box size={38}/><span>{draft?pending(p):tab==="demo"||p.sku.startsWith("DEMO-SH")?"虚拟样品":"内部"}</span>
    {tab==="live"&&<img key={photoRev+"-"+version} loading="lazy" src={p.preview||API_BASE+"/api/products/"+encodeURIComponent(p.sku)+"/reference?v="+version+"-"+photoRev}
      alt={p.name+" 生图原图"}
      onError={e=>{e.currentTarget.hidden=true}} onLoad={e=>{e.currentTarget.hidden=false}}/>}
    </div>
    <div className="catalog-info"><small>{p.category}　·　{p.code} / {p.sku}</small><h3>{p.name}</h3><div>{p.spec}</div></div>
    <details><summary>使用方法与注意事项 <ChevronDown size={15}/></summary>
      <p><strong>使用方法</strong>{p.use}</p><p><strong>注意事项</strong>{p.caution}</p>
    </details>
    {draft&&<><p>管理备注　{p.note||"无"}</p>
     {pending(p)==="更新"&&<details><summary>对照已发布内容</summary><p>{Object.values(prior(p)!).join(" · ")}</p></details>}
     <div className={s.row}><button className={s.secondary} disabled={busy} onClick={()=>{lock(true);edit(p);setTimeout(()=>document.querySelector(".archive-editor")?.scrollIntoView({block:"center"}),0)}}>编辑</button><button className={s.secondary} disabled={busy} onClick={()=>change("remove",{sku:p.sku})}>移出草稿</button></div></>}
    {!employee&&tab==="live"&&<details><summary><ImagePlus size={15}/>原图与生图授权<ChevronDown size={15}/></summary>
     <label>绑定生图原图（JPG / PNG，最多 2 MB）<input type="file" disabled={busy} accept="image/jpeg,image/png"
       onChange={e=>{const file=e.target.files?.[0];if(file) void reference(p.sku,file);e.target.value=""}}/></label>
     <button className="button danger fit" disabled={busy} onClick={()=>void reference(p.sku)}>撤销生图授权</button>
    </details>}
    {!draft && (employee || tab==="live" || tab==="demo") && <button className={s.secondary} onClick={()=>ask({name:p.name,sku:p.sku,demo:tab==="demo"})}><Sparkles size={15}/>问 AI 小秘 →</button>}
   </article>)}</div>
   {!busy&&!filter.length&&<p>{query?"没有匹配的编号或名称":draft?"暂无草稿，请添加表格或手动新增规格。":"暂无可见产品。"}</p>}
  </section>
 </div>
}
