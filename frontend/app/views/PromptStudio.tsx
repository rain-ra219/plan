"use client";

import {useState} from "react";
import {BookOpen, Check, Copy, FlaskConical, RotateCcw} from "lucide-react";
import {api} from "../lib/api";
import s from "./studio.module.css";

export type Template={key:string;title:string;hint:string;required:string[];original:string;plan:string};
type Hit={key:string;name:string;reasons:string[]};
type Route={steps:{label:string}[];intent:Hit[];trial:Hit[]|null;available:{key:string;name:string}[];answer:string};
const roles:Record<string,string>={
  "询盘顾问":"核对买家最近一次明确的需求，列出已知条件和还缺的参数。回复草稿采用买家的语言。没有真实库存与审批时，不能承诺价格、交期或发送。",
  "财务复核员":"先核对币种、口径和截止日期，再逐项列出应收、实收、差额与公式。缺少原始依据时只指出缺口，不上传账表或直接入账。",
  "人事流程向导":"按员工身份与制度版本列出操作步骤、所需材料、审批人和例外条件。不披露他人档案，不代替管理员变更权限。",
  "经营分析师":"先给结论，再分列事实、推测和建议。所有数字注明口径、周期、数据来源。仅讨论当前授权数据，不跨部门汇总未授权信息。"
};
const examples:Record<string,string[]>={commerce:["对比 001 和 003","查 001 补充装并准备主图","统计我的模拟询盘有多少待回复，再查店铺库存"],finance:["应收 128.80，实收 100","应收 180，到账 160，到期日 2026-01-01，截至 2026-02-01"],hr:["先转岗，再重置密码","怎么停用管理员？"]};

function Exercise({team,config}:{team:string;config:unknown}){
  const [q,setQ]=useState(examples[team][0]);
  const [result,setResult]=useState<Route>();
  const [error,setError]=useState("");
  const [waiting,setWaiting]=useState(false);
  const [key,pick]=useState("");
  const [word,edit]=useState("");
  async function test(trial=false){
    setWaiting(true);setError("");if(!trial)setResult(undefined);
    try{setResult(await api<Route>("/api/admin/agents/"+team+"/preview",{method:"POST",body:JSON.stringify({config,content:q,...(trial?{trialWord:word,trialKey:key}:{})})}))}
    catch(e){setError(e instanceof Error?e.message:"无法演练")}
    finally{setWaiting(false)}
  }
  return <section className={s.exercise}>
    <h3><FlaskConical size={17}/>意图演练 · 多步任务</h3>
    <p>按所选部门权限和技能手册模拟本轮任务。仅使用虚拟产品和本地计算，不查询经营记录、不调用模型或外部工具。</p>
    <fieldset disabled={waiting}>
      <div className={s.actions}>{examples[team].map(x=><button type="button" key={x} onClick={()=>{setQ(x);setResult(undefined)}}>{x}</button>)}</div>
      <div className={s.line}><input aria-label="意图演练问题" maxLength={1500} value={q} onChange={e=>{setQ(e.target.value);setResult(undefined)}}/>
      <button type="button" className={s.solid} disabled={!q.trim()} onClick={()=>test()}>{waiting?"分析中…":"分析意图"}</button></div>
    </fieldset>
    {error&&<p role="alert">{error}</p>}
    {result&&<div role="status" className={s.result}>
      <b>① 可用技能</b>　{result.available.map(t=>t.name).join("、")||"无"}
      <div><b>② 候选顺序</b>　{result.intent.map(x=>x.name+"（"+x.reasons.join("、")+"）").join(" → ")||"没有命中。检查授权和技能手册中的触发词。云端资料检索需另行开启。"}</div>
      <div><b>③ 模拟步骤</b>　{result.steps.map(s=>s.label).join(" → ")||"未调用技能"}</div>
      <div style={{whiteSpace:"pre-wrap"}}><b>④ 本轮试答</b>　{result.answer}</div>
      {result.available.length>0&&<fieldset disabled={waiting}>
        <strong>对照练习 · 临时加一个触发词</strong>
        <p>例：先分析“查一下货号”，再选产品中心，添加“货号”。只影响本次对照，不修改员工配置。</p>
        <div className={s.line}>
          <select aria-label="对照技能" style={{width:"auto"}} value={key} onChange={e=>{pick(e.target.value);setResult({...result,trial:null})}}>
            <option value="">选择已开放技能</option>{result.available.map(t=><option value={t.key} key={t.key}>{t.name}</option>)}
          </select>
          <input aria-label="临时触发词" value={word} maxLength={24} placeholder="如 货号" onChange={e=>{edit(e.target.value);setResult({...result,trial:null})}}/>
          <button type="button" disabled={!key||word.trim().length<2} onClick={()=>test(true)}>对照结果</button>
        </div>
        {result.trial&&<div><b>添加后</b>　{result.trial.map(x=>x.name+"（"+x.reasons.join("、")+"）").join(" → ")||"没有命中"}<p>要长期使用，请到「技能手册」修改补充触发词并发布。授权始终优先。</p></div>}
      </fieldset>}
    </div>}
  </section>
}

export function PromptStudio({library,values,active,change,names,configs}:{
  library:Template[];values:Record<string,string>;active:Record<string,string>;
  change:(value:Record<string,string>)=>void;names:Record<string,string>;configs:Record<string,unknown>;
}){
  const [slot,select]=useState("AGENT_MAIN");
  const [view,show]=useState<"plan"|"original"|"draft">("plan");
  const [team,setTeam]=useState("commerce");
  const item=library.find(t=>t.key===slot);
  if(!item)return <p>当前后端未提供提示词库。</p>;
  const text=view==="draft"?values[slot]??"":item[view];
  function put(value?:string){
    const copy={...values};
    if(value===undefined)delete copy[slot];else copy[slot]=value;
    change(copy);show("draft");
  }
  const missing=item.required.filter(k=>!text.includes("{"+k+"}"));
  return <div className={s.studio}>
    <div className={s.heading}><h3><BookOpen size={18}/>提示词工作台</h3><span>已发布 {Object.keys(active).length} / {library.length} 项</span></div>
    <p>只读模板可复制到企业草稿。未启用的项目沿用原有逻辑。修改不会授予新权限，也不会改变本地计算。</p>
    <div className={s.layout}>
      <aside>{[["Agent 专属",0,5],["对话与工作流",5,8],["通用",8,9]].map(([label,start,end])=><div key={label}>
        <strong>{label}</strong>
        {library.slice(+start,+end).map(t=><button type="button" key={t.key} aria-pressed={slot===t.key} onClick={()=>{select(t.key);show(t.key in values?"draft":"plan")}}>
          <i data-live={!!active[t.key]}/>{t.title}{values[t.key]!==active[t.key]&&<em>改</em>}</button>)}
      </div>)}<small>绿点表示已发布，实际调用取决于岗位权限和所选模式。</small></aside>
      <section>
        <div className={s.heading}><h3>{item.title}</h3><span>{active[slot]?"已发布":"未发布"} · {values[slot]!==active[slot]?"有差异":"与发布版一致"}</span></div>
        <p>{item.hint}</p>
        <div className={s.actions}>{(["plan","original","draft"] as const).map((v,i)=><button type="button" key={v} aria-pressed={view===v} onClick={()=>show(v)}>{["Plan 适配版","Ragent 原文","企业草稿"][i]}</button>)}</div>
        {item.required.length>0&&<div>必需变量　{item.required.map(k=><code key={k} data-error={missing.includes(k)}>{"{"+k+"}"}</code>)}</div>}
        {slot==="AGENT_MAIN"&&<details className={s.learn}><summary>岗位人设写法 · 四个示例</summary>
          <p>企业人设由三部门共享。只想改变一个部门时，把下面一段复制到「部门助手」的岗位指令中。</p>
          {Object.entries(roles).map(([name,body])=><div key={name}><b>{name}</b><p style={{userSelect:"all"}}>{body}</p></div>)}
        </details>}
        <textarea aria-label={item.title+"提示词"} readOnly={view!=="draft"} maxLength={12000} spellCheck={false} value={text} onChange={e=>put(e.target.value)} placeholder="可从 Plan 适配版复制，或输入自定义提示词。"/>
        <div className={s.heading}><small>{Array.from(text).length} 字 · {text?text.split("\n").length:0} 行 · {view==="draft"?"可编辑":"只读"}</small>
          {missing.length>0&&view==="draft"&&slot in values&&<b role="alert">缺少必需变量</b>}</div>
        {view==="original"&&<p>Ragent V2 · Apache 2.0。原文中的工具名、XML 结构和记忆写入约定可能与 Plan 不同，推荐从适配版开始。</p>}
        <div className={s.actions}>
          <button type="button" className={s.solid} onClick={()=>{if(!(slot in values)||confirm("替换本项草稿？"))put(view==="original"?item.original:item.plan)}}><Copy size={14}/>{view==="original"?"复制原文":"填入适配版"}</button>
          <button type="button" onClick={()=>put(active[slot])}><RotateCcw size={14}/>撤销至发布版</button>
          <button type="button" disabled={!(slot in values)} onClick={()=>put()}>停用本项</button>
          <button type="button" onClick={()=>{change({...Object.fromEntries(library.map(t=>[t.key,t.plan])),...values});show("draft")}}><Check size={15}/>补齐未配置项</button>
        </div>
      </section>
    </div>
    <details className={s.learn}><summary>我该改哪里？从一句话学意图识别</summary>
      <p>“查 001 的规格”依赖商品记录，先看产品权限和编号。“退货流程是什么”依赖制度，应查知识库。“订单符合退货条件吗”同时需要订单和制度。缺订单号时先问清对象。</p>
      <p>本地没命中 → 在技能手册补触发词。模型选错能力 → 改 Agent 人设、工具选择和技能描述。选对工具但答案不准 → 检查返回资料、知识库应答和部门覆盖。发布前到企业主助手预览实际指令。</p>
    </details>
    <div className={s.actions}>{Object.entries(names).map(([k,title])=><button type="button" key={k} aria-pressed={k===team} onClick={()=>setTeam(k)}>{title}</button>)}</div>
    <Exercise key={team+JSON.stringify(configs[team])} team={team} config={configs[team]}/>
  </div>
}
