"use client";
import {useState} from "react";
import {api} from "../lib/api";

const labels:Record<string,string>={RECOMMENDED_QUESTIONS:"推荐追问",CONVERSATION_SUMMARY:"对话摘要",AGENT_CONTEXT_COMPACTION:"生成交接单",AGENT_MEMORY_EXTRACTION:"提取偏好预览"};
export function ConversationActions({keys,version,session,last,fill}:{keys:string[];version:number;session:string;last:string;fill:(q:string)=>void}){
  const [pending,setPending]=useState("");
  const [text,setText]=useState("");
  const [questions,setQuestions]=useState<string[]>([]);
  async function ask(key:string){
    const recent="当前对话中管理员设定的最近几轮问答（最多 5 轮，长消息会截短）";
    const range=key==="RECOMMENDED_QUESTIONS"?"最后一轮问答与最多四段引用":key==="AGENT_MEMORY_EXTRACTION"?recent+"中的本人发言":recent;
    if(!confirm("将"+range+"发送给已配置的模型生成"+labels[key]+"，可能产生费用。请确认仅含已批准的公开或虚拟资料。结果不会自动写入记忆。"))return;
    setPending(key);setQuestions([]);setText("");
    try{
      const r=await api<{text?:string;questions?:string[]}>("/api/chat/sessions/"+encodeURIComponent(session)+"/assist",{method:"POST",body:JSON.stringify({key,last,consent:true,version})});
      setText(r.text||(r.questions?.length?"点击填入问题，核对后发送。":"暂无相关追问。"));setQuestions(r.questions||[]);
    }catch(e){setText(e instanceof Error?e.message:"暂时无法生成")}
    finally{setPending("")}
  }
  return <div style={{marginTop:10}}>
    {keys.filter(k=>labels[k]).map(k=><button type="button" key={k} className="copy-answer" disabled={!!pending} onClick={()=>ask(k)}>{pending===k?"整理中…":labels[k]}</button>)}
    <div role="status" style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{text}</div>
    {questions.map(q=><button type="button" className="copy-answer" key={q} onClick={()=>fill(q)}>{q}</button>)}
  </div>
}
