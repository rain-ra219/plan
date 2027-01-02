import { useRef, useState } from "react";
import { Download, Images, Loader2, RefreshCw, Trash2, X } from "lucide-react";
import type { ProductTask } from "../lib/contracts";
import { api, API_BASE } from "../lib/api";
import { CatalogPicker, catalogPhoto, photoData } from "./ProductMedia";
import { StatusBadge } from "../components/StatusBadge";
import { formatTime } from "../lib/format";

type Props = {
  busy: string;
  setBusy: (v:string)=>void;
  setNotice: (v:string)=>void;
  refreshAll: ()=>Promise<void>;
};

// Keep long references legible instead of shrinking the entire page to a thumbnail.
async function splitReference(file:File, count:number) {
  if (!["image/jpeg","image/png","image/webp"].includes(file.type) || file.size>32*1024*1024)
    throw Error("参考图请使用 32 MB 内的 JPG、PNG 或 WebP");
  const source=await createImageBitmap(file);
  try {
    const {width:w,height:h}=source;
    const n=h/w>3.3 ? count : 1;
    const parts:string[]=[];
    for(let k=0;k<n;k++) {
      const top=Math.max(0,Math.floor((k-0.045)*h/n));
      const height=Math.min(h,Math.ceil((k+1.045)*h/n))-top;
      const canvas=document.createElement("canvas");
      const scale=Math.min(1,800/w,1800/height);
      canvas.width=Math.max(1,Math.round(w*scale));
      canvas.height=Math.max(1,Math.round(height*scale));
      const ctx=canvas.getContext("2d")!;
      ctx.fillStyle="white";ctx.fillRect(0,0,canvas.width,canvas.height);
      ctx.drawImage(source,0,top,w,height,0,0,canvas.width,canvas.height);
      parts.push(canvas.toDataURL("image/jpeg",0.88));
    }
    return parts;
  } finally {source.close()}
}

export function DetailForm({busy,setBusy,setNotice,refreshAll}: Props) {
  const [name,setName]=useState("");
  const [category,setCategory]=useState("");
  const [brief,setBrief]=useState("");
  const [concept,setConcept]=useState(false);
  const [planner,setPlanner]=useState("");
  const [layout,setLayout]=useState("auto");
  const [count,setCount]=useState(7);
  const [photo,setPhoto]=useState("");
  const [refs,setRefs]=useState<string[]>([]);
  const [loading,setLoading]=useState(false);
  const [revision,setRevision]=useState(0);
  const picking=async (work:()=>Promise<void>)=>{
    setLoading(true);
    try{await work()}catch(e){setNotice((e as Error).message)}finally{setLoading(false)}
  };
  const submit=async()=>{
    if(!name.trim()||!photo){setNotice("请填写商品名称并选择商品原图");return}
    setBusy("detail-create");
    try{
      await api("/api/product-tasks/detail-page",{method:"POST",body:JSON.stringify({
        product_name:name,product_category:category,product_image:photo,prompt:brief,
        count,references:refs,concept,planner,layout
      })},{waitForJob:false});
      setNotice("详情页已加入队列，可在下方历史记录查看进度");
      setPhoto("");setRefs([]);setName("");setBrief("");setCategory("");setConcept(false);setRevision(v=>v+1);
      await refreshAll();
    }catch(e){setNotice((e as Error).message)}finally{setBusy("")}
  };
  return <>
    <fieldset className="media-box" disabled={loading||!!busy}>
      <CatalogPicker key={revision} onPick={p=>{
        setName(p.name);setCategory(p.category);setBrief([p.spec,p.use,p.caution].filter(Boolean).join("。"));
        setPhoto("");setConcept(p.sku.startsWith("DEMO-"));
        void picking(async()=>setPhoto(await catalogPhoto(p.sku)));
      }}/>
      <label className="field"><span>商品原图 · 必填</span><input type="file" accept="image/jpeg,image/png,image/webp"
        onChange={e=>{const file=e.target.files?.[0];e.target.value="";
          if(file){setPhoto("");void picking(async()=>setPhoto(await photoData(file)))}}}/></label>
      <label className="field"><span>参考详情页 · 选填，长图或多张分屏</span>
        <input type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={e=>{
          const files=Array.from(e.target.files||[]);e.target.value="";
          if(!files.length)return;
          void picking(async()=>{
            const all=[...refs];
            for(const f of files){
              const parts=await splitReference(f,count);
              if(all.length+parts.length>10)throw Error("最多 10 张分屏，请单独上传一张长图或减少参考图");
              all.push(...parts);
            }
            setRefs(all);
          });
        }}/>
      </label>
      <div className="media-strip">
        {photo&&<button onClick={()=>setPhoto("")} title="移除商品"><img src={photo} alt="商品原图"/>商品 ×</button>}
        {refs.map((url,k)=><button key={k} onClick={()=>setRefs(r=>r.filter((_,j)=>j!==k))} title="移除"><img src={url} alt={"参考 "+(k+1)}/>参考 {k+1} ×</button>)}
        {refs.length>1&&<button onClick={()=>setRefs([])}>清空参考</button>}
        <small>{loading?"正在读取并拆分图片…":"商品原图用于锁定外观。参考图按顺序借鉴构图与营销逻辑，素材会发送到配置的视觉和生图服务。"}</small>
      </div>
    </fieldset>
    <div className="main-image-form">
      <label className="field"><span>商品名称</span><input value={name} maxLength={160} onChange={e=>setName(e.target.value)} placeholder="例如 雪松夜雨洗发水"/></label>
      <label className="field"><span>商品分类</span><input value={category} maxLength={160} onChange={e=>setCategory(e.target.value)} placeholder="例如 个护 / 洗护"/></label>
      <label className="field"><span>分屏数量</span><select value={count} disabled={loading||layout==="haircare"} onChange={e=>setCount(+e.target.value)}>
        {Array.from({length:9},(_,k)=><option key={k} value={k+2}>{k+2} 屏</option>)}
      </select></label>
      <label className="field"><span>画幅 · 分辨率</span><input value="1:2 · 1K" readOnly/></label>
      <label className="field main-image-prompt"><span>商品资料与视觉要求</span>
        <textarea value={brief} maxLength={3000} onChange={e=>setBrief(e.target.value)}
          placeholder="填写已确认的规格、卖点、适用场景和风格偏好。留空时按商品原图及参考图策划。"/>
      </label>
      <div className="detail-submit">
        <button className="button primary fit" disabled={!!busy||loading||!photo||!name.trim()} onClick={submit}>
          {busy==="detail-create"?<Loader2 className="spin" size={16}/>:<Images size={16}/>}一键生成详情页
        </button>
        <label><input type="checkbox" checked={concept} onChange={e=>setConcept(e.target.checked)}/> 虚拟商品 · 添加概念标识</label>
        <label>版式 <select value={layout} disabled={loading||!!busy} onChange={e=>{setLayout(e.target.value);if(e.target.value==="haircare")setCount(7)}}>
          <option value="auto">智能适配</option><option value="haircare">洗护七屏 · 锁定版式</option>
        </select></label>
        <label>视觉策划 <select value={planner} onChange={e=>setPlanner(e.target.value)} disabled={!!busy}>
          <option value="">跟随平台配置</option>
          <option value="Qwen/Qwen3.8-27B">Qwen3.8-27B</option>
        </select></label>
        <small>先出首屏，余屏并行。共 {count} 张，按屏计费。</small>
      </div>
      {layout==="haircare"&&<small className="main-image-prompt">请提供三项利益、四组困扰与方案、三个使用时刻、两种清洁成分、三种调理成分和三段香调。上传参考长图前请先选择版式。</small>}
    </div>
  </>;
}

async function saveLong(task:ProductTask) {
  const pages=task.detail!.pages;
  const images=await Promise.all(pages.map(async p=>{
    const res=await fetch(API_BASE+p.url,{credentials:"include"});
    if(!res.ok)throw Error("分屏读取失败，请刷新后重试");
    return createImageBitmap(await res.blob());
  }));
  try{
    const canvas=document.createElement("canvas");
    canvas.width=Math.min(1500,...images.map(im=>im.width));
    const heights=images.map(im=>Math.round(im.height*canvas.width/im.width));
    canvas.height=heights.reduce((a,b)=>a+b,0);
    const ctx=canvas.getContext("2d")!;
    let y=0;
    images.forEach((im,k)=>{ctx.drawImage(im,0,y,canvas.width,heights[k]);y+=heights[k]});
    const blob=await new Promise<Blob|null>(resolve=>canvas.toBlob(resolve,"image/jpeg",0.96));
    if(!blob)throw Error("长图导出失败，请尝试使用桌面浏览器");
    const a=document.createElement("a");
    a.href=URL.createObjectURL(blob);a.download=task.product_name+"-详情页.jpg";a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }finally{images.forEach(im=>im.close())}
}

export function DetailCard({task,readOnly,busy,setBusy,setNotice,refreshAll,remove}: Props & {
  task: ProductTask;readOnly:boolean;remove:()=>void
}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [saving,setSaving]=useState(false);
  const {pages,style,dispatched}=task.detail!;
  const ready=pages.filter(p=>p.url);
  const running=["pending","running"].includes(task.main_image_status||"");
  const failed=pages.filter(p=>p.error);
  const retry=async (panel?:number)=>{
    const n=panel?1:pages.length-ready.length;
    if(!window.confirm((panel?"重做第 "+panel+" 屏":"补齐 "+n+" 屏")+"将调用付费服务。若上次请求中断，请先核对计费记录。继续吗？"))return;
    setBusy(task.id);
    try{
      await api("/api/product-tasks/"+task.id+"/detail-retry"+(panel?"?panel="+panel:""),{method:"POST"},{waitForJob:false});
      await refreshAll();
    }catch(e){setNotice((e as Error).message)}finally{setBusy("")}
  };
  const download=async()=>{
    setSaving(true);
    try{await saveLong(task)}catch(e){dialog.current?.close();setNotice((e as Error).message)}finally{setSaving(false)}
  };
  return <article className="product-task-card">
    <button className="product-image-preview detail-cover" onClick={()=>dialog.current?.showModal()} aria-label="查看详情页">
      {ready.length?ready.slice(0,2).map(p=><img key={p.url} src={API_BASE+p.url} alt={p.title}/>):running?<Loader2 className="spin" size={32}/>:<Images size={42}/>}
      <span>{task.detail?.pages[0]?.approved_prompt ? "详情页 · 定稿" : task.detail?.layout==="haircare" ? "详情页 · 锁定版式" : "详情页"} · {ready.length}/{pages.length} 屏</span>
    </button>
    <div className="product-task-body">
      <div className="tool-card-head"><div><strong>{task.product_name}</strong><span>{task.product_category||"未填写分类"}</span></div>
        <StatusBadge status={task.main_image_status||"pending"}/></div>
      <p>{running?(!style?"正在策划分屏…":!dispatched?"正在生成首屏…":"正在生成分屏…"):pages[0].title}</p>
      {task.prompt&&<details><summary>查看提示词</summary><p>{task.prompt}</p></details>}
      <div className="tool-meta"><span>详情页</span><span>1:2</span><span>1K</span>{task.detail?.planner&&<span>{task.detail.planner}</span>}<span>{formatTime(task.updated_at)}</span></div>
      {!!failed.length&&<p className="error-text">{failed.length} 屏异常 · {failed[0].error}</p>}
      <div className="action-row">
        <button className="button secondary fit" onClick={()=>dialog.current?.showModal()}>查看分屏</button>
        {ready.length===pages.length&&<button className="button secondary fit" onClick={download} disabled={saving}><Download size={16}/>下载长图</button>}
        {!readOnly&&<>
          {!running&&ready.length<pages.length&&<button className="button secondary fit" disabled={!!busy} onClick={()=>retry()}>补齐缺屏</button>}
          <button className="button danger fit" onClick={remove} disabled={!!busy||running}><Trash2 size={16}/>删除</button>
        </>}
      </div>
    </div>
    <dialog className="detail-preview" ref={dialog} aria-label="分屏审稿">
      <div className="push-head"><b>{task.product_name} · {ready.length}/{pages.length} 屏</b>
        <button className="button secondary fit" aria-label="关闭分屏" onClick={()=>dialog.current?.close()}><X size={16}/></button>
      </div>
      {task.detail?.layout==="haircare"&&<b>洗护七屏 · 锁定版式</b>}
      {style&&<p>{style}</p>}
      {pages.map((p,k)=><div key={k} className="detail-row">
        {p.url?<a href={API_BASE+p.url} target="_blank" rel="noreferrer"><img src={API_BASE+p.url} loading="lazy" alt={p.title}/></a>:<div className="empty-line">{p.job?"处理中":p.error?"未生成":"等待首屏"}</div>}
        <div><h3>{k+1} · {p.title||"策划中"}</h3><p>{p.copy}</p><p>{p.scene}</p>
          {p.labels?.map((label,i)=><p key={i}><strong>{label.text}</strong> · {label.position}</p>)}
          {p.error&&<p className="error-text">{p.error}</p>}
          {p.prompt&&<details><summary>实际提示词</summary><p>{p.prompt}</p></details>}
          <div className="action-row">
            {p.url&&<a className="button secondary fit" href={API_BASE+p.url} download={task.product_name+"-"+(k+1)}>下载单屏</a>}
            {!readOnly&&dispatched&&<button className="button secondary fit" disabled={running||!!busy} onClick={()=>retry(k+1)}><RefreshCw size={14}/>重做本屏</button>}
          </div>
        </div>
      </div>)}
    </dialog>
  </article>;
}
