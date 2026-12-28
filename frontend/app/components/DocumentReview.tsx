import {useEffect,useState} from "react";
import {KnowledgeChunkSettings, type ChunkSettings} from "./KnowledgeChunkSettings";
import {api} from "../lib/api";

type Review = {
  token:string; level:number; approved:boolean;
  providers:Record<string,{model:string;host:string}>;
  events:{at:string;action:string;version:number}[];
  chunks:{index:number;page:number;text:string}[];
};

export function DocumentReview({doc,done,close,next}:{next?:()=>void;doc:ChunkSettings & {id:string;filename:string;status:string};done:(message:string)=>Promise<void>;close:()=>void}) {
  const url="/api/knowledge-documents/"+doc.id;
  const [view,setView]=useState<Review>();
  const [level,setLevel]=useState(2);
  const [settings,setSettings]=useState<ChunkSettings>({chunk_size:doc.chunk_size,chunk_overlap:doc.chunk_overlap,chunk_strategy:doc.chunk_strategy});
  const [page,setPage]=useState(0);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const running=["queued","processing"].includes(doc.status);
  useEffect(()=>{
    let active=true;
    api<Review>(url+"/review").then(v=>{if(active){setView(v);setLevel(v.level)}}).catch(e=>{if(active)setError(e.message)});
    return ()=>{active=false};
  },[url]);
  async function decide(action:"index"|"publish"|"withdraw"){
    const revoke=action==="withdraw";
    if(!window.confirm(revoke?"撤回将阻止后续使用。已经发出的请求无法撤销。":"确认已核对分块和供应商？重新执行索引可能重复计费。请先核对上次执行结果。"))return;
    setBusy(true);
    try{
      const result=await api<{status:string}>(url+(revoke?"/withdraw":"/review"),{method:"POST",body:revoke?undefined:JSON.stringify({token:view?.token,level,publish:action==="publish"})});
      await done(revoke?"已撤回授权，文档回到待审核状态":result.status==="queued"?"已批准，索引任务已排队":"已更新问答授权");
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  const chunk=view?.chunks[page];
  return <dialog open aria-label="资料审核" style={{position:"fixed",inset:0,zIndex:500,width:"min(760px,94vw)",margin:"auto",maxHeight:"88vh",overflow:"auto",border:"1px solid #cedaea",borderRadius:16,padding:24,boxShadow:"0 0 0 100vmax #15253c66"}}>
    <div style={{display:"flex",justifyContent:"space-between"}}><h3>资料审核 · {doc.filename}</h3><button className="button secondary fit" disabled={busy} onClick={close}>关闭</button></div>
    {error&&<p role="alert">{error}</p>}
    {!view&&!error&&<p>正在解析原件…</p>}
    {view&&<>
      <label>资料等级　<select value={level} onChange={e=>setLevel(Number(e.target.value))}><option value={1}>一级 · 公开资料</option><option value={2}>二级 · 内部普通资料</option></select></label>
      <p>仅索引会将分块发送给向量服务。批准问答还允许重排和回答服务处理资料，员工访问仍受部门与个人授权限制。</p>
      {Object.entries({embedding:"向量",rerank:"重排",text:"回答"}).map(([key,label])=><div key={key}>{label}　{view.providers[key]?view.providers[key].host+" · "+view.providers[key].model:"未配置"}</div>)}
      <hr/>
      <button disabled={!page} onClick={()=>setPage(page-1)}>上一块</button>　片段 {page+1} / {view.chunks.length} · 原文第 {chunk?.page} {/\.(csv|xlsx)$/i.test(doc.filename)?"行":"页"}　<button disabled={page+1>=view.chunks.length} onClick={()=>setPage(page+1)}>下一块</button>
      <pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:"26vh",overflow:"auto",padding:16,background:"#f2f6fa"}}>{chunk?.text}</pre>
      {!running&&<details><summary>修改分块参数</summary>
        <KnowledgeChunkSettings value={settings} onChange={setSettings} disabled={busy}/>
        <button className="button secondary fit" disabled={busy} onClick={async()=>{
          if(!confirm("保存将撤回原有授权，重新审核后才能使用。"))return;
          setBusy(true);
          try{
            await api(url+"/reindex",{method:"POST",body:JSON.stringify(settings)});
            await done("参数已保存，请重新打开审核并核对新分块");
          }catch(e){setError((e as Error).message)}finally{setBusy(false)}
        }}>保存参数并返回待审</button>
      </details>}
      <details><summary>最近审核记录</summary>{view.events.map((e,i)=><p key={i}>{e.at} · v{e.version} · {e.action}</p>)}</details>
    </>}
    <div style={{display:"flex",gap:8,flexWrap:"wrap",marginTop:16}}>
      <button className="button secondary fit" disabled={!view?.providers.embedding||running||busy} onClick={()=>decide("index")}>仅批准索引</button>
      <button className="button primary fit" disabled={!view?.providers.text||!view.providers.rerank||!view.providers.embedding||running||busy} onClick={()=>decide("publish")}>批准索引和内部问答</button>
      {next && <button className="button secondary fit" disabled={busy} onClick={next}>暂不处理，查看下一份</button>}
      <button className="button danger fit" disabled={busy||doc.status==="review"} onClick={()=>decide("withdraw")}>撤回并暂停</button>
    </div>
  </dialog>
}
