import {useEffect, useRef, useState} from "react";
import {ArrowRight, ArrowLeft, X, Sparkles} from "lucide-react";
import {api} from "../lib/api";
import type {Brief, ProductHint} from "./useSecretary";

type Plan = {title:string; steps:string[]; preview:string; cloud:boolean; taskRevision?:number; target?:string; accept?:boolean};
const roles = {admin:"系统管理员",owner:"老板",manager:"部门负责人",employee:"员工"};
const personal="个人工作简报", team="团队任务简报", card="产品资料卡", writing="撰写私稿";

export function Delegate({initial,brief,product,products,close,open}:{
  initial:string; brief?:Brief; product?:ProductHint; products:boolean;
  close:()=>void; open:(id:string)=>void;
}){
  const dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const el=dialog.current!;
    el.showModal();
    return ()=>el.close();
  },[]);
  const [kind,setKind]=useState([personal,team,card].includes(initial)?initial:writing);
  const [goal,setGoal]=useState(kind===writing?initial:"");
  const [sku,setSku]=useState(product?.sku||"");
  const [demo,setDemo]=useState(product?.demo||false);
  const [material,setMaterial]=useState("");
  const [task,setTask]=useState("");
  const [saveToTask,setSaveToTask]=useState(false);
  const [nonce,setNonce]=useState(()=>crypto.randomUUID());
  const [plan,setPlan]=useState<Plan>();
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [consent,setConsent]=useState(false);
  const tasks=brief?.assignments||[];
  const company=brief?.role==="admin"||brief?.role==="owner";
  const teamLabel=company?"公司任务简报":"部门任务简报";
  const label=(key:string)=>key===team?teamLabel:key;
  async function read(file?:File){
    if(!file)return;
    setBusy(true);setError("");
    try{
      if(file.size>32000 || !/\.(txt|md|csv)$/i.test(file.name))throw Error("请选择 32 KB 内的 TXT、MD 或 CSV 文件");
      const value=await file.text();
      if(value.includes("�")||value.includes("\0"))throw Error("请使用 UTF-8 文本文件");
      const combined=[material,value].filter(Boolean).join("\n");
      if(combined.length>8000)throw Error("合并后超过 8000 字，请节选需要的段落");
      setMaterial(combined);
    }catch(e){setError(e instanceof Error?e.message:"文件读取失败")}
    finally{setBusy(false)}
  }
  async function run(){
    if(busy)return;
    setBusy(true);setError("");
    const payload={nonce, goal:kind===writing?goal:kind,
      ...(kind===writing?{material,task,saveToTask}:kind===card?{sku,demo,task,saveToTask:!!task}:{}),
      taskRevision:plan?.taskRevision,
      execute:!!plan, consent, expected:plan?.preview};
    const endpoint="/api/auth/secretary/plan";
    const options={method:"POST",body:JSON.stringify(payload),signal:AbortSignal.timeout(30000)};
    try{
      if(plan){
        const result=await api<{id:string}>(endpoint,options);
        window.dispatchEvent(new Event("plan:work-changed"));
        open(result.id);
      }else setPlan(await api<Plan>(endpoint,options));
    }catch(e){setError(e instanceof Error?e.message:"暂时无法办理")}
    finally{setBusy(false)}
  }
  return <dialog ref={dialog} className="sec-delegate" aria-label="委托小秘" onCancel={e=>{e.preventDefault();if(!busy)close()}}>
    <header><Sparkles size={19}/><strong>{plan?"核对执行计划":"委托小秘"}</strong>
      <button disabled={busy} onClick={close} aria-label="关闭委托"><X size={18}/></button></header>
    <div className="sec-fields">
      {brief&&<small>{roles[brief.role]}　·　{brief.unit}　/　私稿仅本人可见，保留 7 天</small>}
      {plan?<><strong>{plan.title}</strong>
        <ol>{plan.steps.map(step=><li key={step}>{step}</li>)}</ol>
        {plan.target&&<p>原任务 · {plan.target}<br/>保留已有私稿，不会自动提交。{plan.cloud&&"此次不发送已有私稿。"}</p>}
        {plan.cloud&&<p>{goal}</p>}
        {plan.preview&&<pre>{plan.preview}</pre>}
        {plan.cloud?<label className="sec-confirm"><input type="checkbox" checked={consent} disabled={busy} onChange={e=>setConsent(e.target.checked)}/>允许将上述需求和材料发送到已配置的云端模型，可能消耗额度。</label>:
          <small>本地整理，不调用模型。保存后可在任务中心修改或提交。</small>}
      </>:<>
        <div className="sec-choices">{[personal,...(company||brief?.role==="manager"?[team]:[]),...(products?[card]:[]),writing].map(k=>
          <button key={k} disabled={busy} aria-pressed={kind===k} onClick={()=>{setKind(k);setTask("");setSaveToTask(false);setError("")}}>{label(k)}</button>)}</div>
        {kind===writing?<><label>工作要求<textarea disabled={busy} value={goal} maxLength={1000} rows={3} onChange={e=>setGoal(e.target.value)} placeholder="例如，根据会议记录整理决议、负责人和截止时间"/></label>
          {!!tasks.length&&<label>关联我的任务<select disabled={busy} value={task} onChange={e=>{setTask(e.target.value);setSaveToTask(false)}}><option value="">不关联</option>{tasks.map(t=><option key={t.id} value={t.id}>{t.title}</option>)}</select></label>}
          {task&&<label className="sec-confirm"><input type="checkbox" checked={saveToTask} disabled={busy} onChange={e=>setSaveToTask(e.target.checked)}/>保存回原任务，保留已有私稿。未勾选时仅参考任务，另存为私人委托。</label>}
          <label>参考材料（可选）<textarea disabled={busy} value={material} maxLength={8000} rows={4} onChange={e=>setMaterial(e.target.value)} placeholder="粘贴可公开材料，最多 8000 字"/></label>
          <label>追加文本文件 · TXT / MD / CSV<input type="file" disabled={busy} accept=".txt,.md,.csv" onChange={e=>{void read(e.target.files?.[0]);e.target.value=""}}/></label>
          <small>先预览，确认后才调用模型。请勿提供敏感信息。</small>
        </>:kind===card?<><label>数据来源<select value={demo?"demo":"live"} disabled={busy} onChange={e=>setDemo(e.target.value==="demo")}><option value="live">已发布产品</option><option value="demo">虚拟产品</option></select></label>
          {!!tasks.length&&<label>保存位置<select disabled={busy} value={task} onChange={e=>setTask(e.target.value)}><option value="">单独保存为私稿</option>{tasks.map(t=><option key={t.id} value={t.id}>原任务 · {t.title}</option>)}</select></label>}
          <label>产品 SKU<input maxLength={100} value={sku} disabled={busy} onChange={e=>setSku(e.target.value)} placeholder={demo?"例如 001-300":"输入完整 SKU"}/></label></>:
          <p>{kind===team?"统计"+(company?"全公司":"本部门")+"的交办任务，不读取个人私稿和自主投稿。":"汇总我负责和待我验收的任务。"}按截止时间标出逾期、即将到期和待验收的事项。</p>}
      </>}
      {error&&<p role="alert">{error}</p>}
    </div>
    <footer>{plan&&<button disabled={busy} onClick={()=>{setPlan(undefined);setConsent(false);setError("");setNonce(crypto.randomUUID())}}><ArrowLeft size={15}/>修改</button>}
      <button className="sec-start" onClick={run} disabled={busy||(plan?plan.cloud&&!consent:kind===writing?!goal.trim():kind===card&&!sku.trim())}>
        {busy?"处理中…":plan?plan.accept?(plan.cloud?"接单并撰写":"接单并保存私稿"):plan.cloud?"确认并撰写":"保存为私稿":"预览计划"}<ArrowRight size={15}/></button></footer>
  </dialog>
}
