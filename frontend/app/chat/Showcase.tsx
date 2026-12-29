import {useState,useRef,useEffect} from "react";
import {api} from "../lib/api";
import style from "./showcase.module.css";

type Memory={number:string;task:string;style:string};
type Turn={question:string;answer:string;steps:{label:string;ms:number}[];history:Memory[];limit:number;source:string;evidence?:string};
export default function Showcase({close,allowModel}:{close:()=>void;allowModel:boolean}){
  const [turns,setTurns]=useState<Turn[]>([]);
  const [question,setQuestion]=useState("");
  const [model,setModel]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [copied,setCopied]=useState(-1);
  const pane=useRef<HTMLDivElement>(null);
  const dialog=useRef<HTMLDialogElement>(null);
  const last=turns[turns.length-1];
  const history=last?.history||[];
  const active=[...history].reverse().find(h=>h.number)?.number;
  useEffect(()=>{dialog.current?.showModal()},[]);
  useEffect(()=>{if(pane.current)pane.current.scrollTop=pane.current.scrollHeight},[turns,busy]);
  const examples=active?["依据是哪条制度？","改成一句话回复客户","语气再温和一点","换成 DEMO000002，帮我回复","只查 DEMO000001"]:["客户没收到货，查 DEMO000003，按制度帮我回复","只查 DEMO000001","查物流，按制度回复客户"];
  async function send(text:string){
    const q=text.trim();
    if(!q||busy)return;
    setBusy(true);setError("");setQuestion(q);
    try{
      const result=await api<Turn>("/api/chat/showcase",{method:"POST",body:JSON.stringify({question:q,history,model})});
      setTurns(old=>[...old,{...result,question:q}]);setQuestion("");
    }catch(e){setError(e instanceof Error?e.message:"连接中断，请重试")}
    finally{setBusy(false)}
  }
  return <dialog aria-label="售后协同演示" ref={dialog} className={style.demo} onCancel={close}>
    <header><strong>Plan AI　/　电商售后协同</strong><button onClick={()=>{setTurns([]);setError("");setQuestion("");setCopied(-1)}} disabled={busy}>新对话</button><button onClick={close}>关闭</button></header>
    <section>虚拟订单 · 只读 · 不发送给客户　{active||"待提供单号"}　{last&&"记忆 "+history.length+" / "+last.limit+" 轮"}</section>
    <div className={style.thread} ref={pane} aria-live="polite">
      {!last&&<div className={style.start}><small>售后演练　/　虚拟数据</small><h2>客户催件，怎么回？</h2>
      <p>选一张运单，查最新节点、核对售后条款，再起草回复。</p>
      <div>{["青柚晨露","桂花微风","雪松夜雨"].map((name,i)=><button disabled={busy} key={name} onClick={()=>setQuestion("客户没收到"+name+"，查 DEMO00000"+(i+1)+" 并按制度帮我回复")}><b>{name}</b><br/>DEMO00000{i+1}</button>)}</div></div>}
      {turns.map((t,i)=><article key={i}><p className={style.mine}>{t.question}</p>
        <small>{t.source}　{t.steps.slice(1).map(s=>s.label).join(" → ")}</small>
        <p>{t.answer}</p>
        {t.evidence&&<aside>{t.evidence}</aside>}
        <button onClick={async()=>{try{await navigator.clipboard.writeText(t.answer);setCopied(i)}catch{setError("请选中文字手动复制")}}}>{copied===i?"已复制":"复制结果"}</button>
      </article>)}
      {busy&&<p>{model?"模型正在选择工具…":"正在核对演练资料…"}</p>}
    </div>
    <footer>
      {error&&<div role="alert">{error}</div>}
      <div className={style.chips}>{(last&&!active?["DEMO000003","DEMO000002","DEMO000001"]:examples).map(q=><button key={q} disabled={busy} onClick={()=>setQuestion(q)}>{q}</button>)}</div>
      <form onSubmit={e=>{e.preventDefault();void send(question)}}><input aria-label="演练问题" maxLength={180} disabled={busy} value={question} onChange={e=>setQuestion(e.target.value)} placeholder="输入需求，或选择上方示例"/> <button disabled={!question.trim()||busy}>发送</button></form>
      {allowModel&&<label><input type="checkbox" checked={model} disabled={busy} onChange={e=>setModel(e.target.checked)}/> 模型自主规划 · 向演练、默认或问答模型发送问题和近期任务摘要，可能计费。仅填虚拟资料。</label>}
      {!model&&<div>当前使用本地规则，关闭后清空演练。</div>}
    </footer>
  </dialog>
}
