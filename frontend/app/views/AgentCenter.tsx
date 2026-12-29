"use client";

import { useEffect, useState } from "react";
import { Bot, Boxes, Activity, ShieldCheck, MessagesSquare, History, SlidersHorizontal, RefreshCw, BookOpen } from "lucide-react";
import { ModelBudget } from "../components/ModelBudget";
import { SkillGuides } from "./SkillGuides";
import { api } from "../lib/api";
import s from "./agent.module.css";
import { EnterpriseAssistant, Effective, fields, slots, type Enterprise, type Overrides } from "./EnterpriseAssistant";

type Rules={overrides?:Overrides;daily?:number;concurrent?:number;name:string;persona:string;manual:string[];agent:string[];bases:string[]|null;mcp:string[][]|null;cloud:boolean;planning?:boolean;cloudBases?:string[];version:number};
type Cap={key:string;name:string;team:string;skill:string;mode:string;scope:string;workflows:string[]};
type Model={id:string;name:string;model:string;purpose:string;eligible:boolean;failures:number;seconds:number;status:string};
type Overview={
  contextRounds:number;
  enterprise:Enterprise;
  items:Cap[];teams:Record<string,{active:Rules;draft:Rules|null;versions:Rules[]}>;
  bases:{id:string;name:string}[];mcp:{server:string;name:string;enabled:boolean}[];
  models:Model[];fallback:Record<string,string>;audit:{at:string;operation:string;detail:string;actor:string}[];
};
const names:Record<string,string>={commerce:"电商部",finance:"财务部",hr:"人事部"};
const examples:Record<string,string>={commerce:"查看产品 001 的规格",finance:"应收 128.80 实收 100",hr:"如何办理员工调岗？"};
const root="/api/admin/agents";
const toggle=(a:string[],key:string)=>a.includes(key)?a.filter(v=>v!==key):[...a,key];

export function AgentCenter(){
  const [team,setTeam]=useState("commerce");
  const [data,setData]=useState<Overview>();
  const [rule,setRule]=useState<Rules>();
  const [rounds,setRounds]=useState(5);
  const [tab,setTab]=useState(4);
  const [prompt,setPrompt]=useState(examples.commerce);
  const [answer,setAnswer]=useState("");
  const [notice,setNotice]=useState("");
  const [busy,setBusy]=useState(false);
  const [metrics,setMetrics]=useState<Record<string,{requests:number;tokens:number;missing:number;failed:number}>>({});
  async function work(fn:()=>Promise<void>){
    setBusy(true);setNotice("");
    try{await fn()}catch(e){setNotice(e instanceof Error?e.message:"操作失败")}finally{setBusy(false)}
  }
  function choose(d:Overview,t:string){
    setTeam(t);setRule(d.teams[t].draft||d.teams[t].active);setAnswer("");setPrompt(examples[t]);
  }
  async function load(){
    const [d,m]=await Promise.all([api<Overview>(root),api<typeof metrics>(root+"/metrics")]);
    setData(d);setRounds(d.contextRounds);setMetrics(m);choose(d,team);
  }
  useEffect(()=>{
    if (new URLSearchParams(window.location.search).get("tab") === "context") setTab(7);
    void work(load);
  },[]);
  if(!data||!rule)return <div className={s.panel}>{notice||"正在读取授权与模型状态…"}</div>;
  const active=data.teams[team].active;
  const caps=data.items.filter(c=>c.team===team);
  const baseIds=data.bases.map(b=>b.id);
  const bases=rule.bases??baseIds;
  const patch=(values:Partial<Rules>)=>{setRule({...rule,...values});setAnswer("");setNotice("")};
  const save=(action:string)=>work(async()=>{
    await api(root+"/"+team+"/"+action,{method:"PUT",body:JSON.stringify(rule)});
    await load();setNotice(action==="publish"?"新版本已发布，下一轮请求使用新权限。":"草稿已保存，员工仍使用发布版。");
  });
  return <div className={s.page}>
    <nav className={s.tabs}>{[4,7,6,0,5,1,2,3].map(i=>{
      const label=["部门助手","能力目录","模型运行","变更记录","企业主助手","技能手册","提示词与意图","对话记忆"][i];
      const Icon=[Bot,Boxes,Activity,History,SlidersHorizontal,BookOpen,BookOpen,MessagesSquare][i];
      return <button key={label} disabled={busy} aria-pressed={tab===i} onClick={()=>{setTab(i);setNotice("")}}><Icon size={16}/>{label}</button>
    })}</nav>
    {notice&&<div role="status" className={s.notice}>{notice}</div>}
    {tab===7&&<section className={s.panel}>
      <h3>对话记忆</h3>
      <p>每个新对话从零开始。当前每次提问最多带上同一对话最近 {data.contextRounds} 轮，一问一答算一轮。</p>
      <div className={s.memoryControls}>
        <label>上下文轮数
          <select value={rounds} disabled={busy} onChange={e=>{setRounds(Number(e.target.value));setNotice("")}}>
            {[1,2,3,4,5].map(n=><option value={n} key={n}>{n} 轮{n===5?"（默认）":""}</option>)}
          </select>
        </label>
        <button className={s.primary} disabled={busy||rounds===data.contextRounds} onClick={()=>work(async()=>{
          const saved=await api<Pick<Overview,"contextRounds"|"audit">>(root+"/context",{method:"PUT",body:JSON.stringify({rounds})});
          setData({...data,...saved});setNotice("已保存，所有用户下次提问时生效。");
        })}>保存设置</button>
      </div>
      <div className={s.memoryExample} aria-live="polite">
        <strong>第 7 次提问时，参考{rounds === 1 ? "第 6 轮" : "第 " + (7-rounds) + " 至 6 轮"}</strong>
        <div aria-hidden="true">
          {[1,2,3,4,5,6].map(n=><span key={n} data-used={n>6-rounds}>第 {n} 轮</span>)}
          <span data-new>当前问题</span>
        </div>
      </div>
      <p>保存后，所有用户从下一次提问开始使用新设置。长消息会截短，已保存的聊天记录不变。</p>
      <p>本地商品追问只带上必要的商品标识，不把聊天原文传给模型。</p>
    </section>}
    <div hidden={tab!==5}>
      <SkillGuides items={data.items} onSave={async()=>{
        try{
          const next=await api<Overview>(root);
          setData(old=>old?{...old,audit:next.audit}:next);
        }catch{setNotice("手册已保存，变更记录暂时无法刷新。")}
      }}/>
    </div>
    <div hidden={tab!==4&&tab!==6}>
      <EnterpriseAssistant studio={tab===6} configs={Object.fromEntries(Object.entries(data.teams).map(([k,v])=>[k,v.active]))} value={data.enterprise} names={names} bases={data.bases} work={work} busy={busy}
        onChange={(enterprise,message)=>{setData({...data,enterprise});setNotice(message)}}/>
    </div>
    {tab===0&&<>
      <div className={s.teams}>{Object.entries(names).map(([key,title])=>
        <button disabled={busy} key={key} aria-pressed={team===key} onClick={()=>{choose(data,key);setNotice("")}}>
          <span>{title} · V{data.teams[key].active.version}</span><strong>{data.teams[key].active.name}</strong>
          <small>{data.teams[key].active.agent.length} 项助手能力 {data.teams[key].draft?" · 有草稿":""}</small>
        </button>)}</div>
      <fieldset disabled={busy} className={s.columns}>
        <section className={s.panel}>
          <h3><SlidersHorizontal size={17}/>岗位与工具</h3>
          <p>继承 {data.enterprise.active.name} · V{data.enterprise.active.version}。岗位指令始终补充企业身份。</p>
          <label>岗位名称<input value={rule.name} maxLength={30} onChange={e=>patch({name:e.target.value})}/></label>
          <label>岗位指令<textarea value={rule.persona} maxLength={1600} rows={4} onChange={e=>patch({persona:e.target.value})}/></label>
          <p>发布后，手动权限控制员工导航和接口。岗位指令用于模型选技能和云端问答。本地技能按固定业务规则运行。</p>
          <details><summary>部门规则 · {slots.filter(k=>rule.overrides?.[k]?.trim()).length} 项覆盖</summary>
            <p>留空时沿用企业规则，填写后只替换对应项。清空并发布即可恢复继承。</p>
            {slots.map(k=><label key={k}>{fields[k]} · {rule.overrides?.[k]?.trim()?"部门覆盖":"继承企业"}
              <textarea rows={3} value={rule.overrides?.[k]||""} placeholder={data.enterprise.active[k]} maxLength={600}
                onChange={e=>patch({overrides:{...rule.overrides,[k]:e.target.value}})}/>
            </label>)}
          </details>
          <div className={s.line}><strong>部门能力</strong><span>手动</span><span>助手</span></div>
          {caps.map(c=><div className={s.line} key={c.key}><div><strong>{c.name}</strong><small>{c.skill}</small></div>
            <input type="checkbox" aria-label={c.name+"手动权限"} checked={rule.manual.includes(c.key)} onChange={()=>{const manual=toggle(rule.manual,c.key);patch({manual,agent:rule.agent.filter(k=>manual.includes(k))})}}/>
            <input type="checkbox" aria-label={c.name+"助手权限"} checked={rule.agent.includes(c.key)} disabled={!rule.manual.includes(c.key)} onChange={()=>patch({agent:toggle(rule.agent,c.key)})}/>
          </div>)}
        </section>
        <div className={s.page}>
          <section className={s.panel}>
            <h3><ShieldCheck size={17}/>用量与外发</h3>
            <label>部门近 24 小时请求上限<input type="number" min={0} max={1000000} value={rule.daily??0} onChange={e=>patch({daily:Number(e.target.value)})}/></label>
            <label>部门同时请求上限<input type="number" min={0} max={1000} value={rule.concurrent??0} onChange={e=>patch({concurrent:Number(e.target.value)})}/></label>
            <small>0 表示不额外限制，原账号限额始终生效。仅统计经过问答准入的请求。</small>
            <h3>知识库与外发</h3>
            <p>员工只能使用部门与个人同时获准的资料。云端选项只适用于已审核的虚拟或公开资料，员工每次还需主动选择。</p>
            <label className={s.tick}><input type="checkbox" checked={rule.bases===null} onChange={e=>patch({bases:e.target.checked?null:[],cloudBases:[],cloud:false})}/>沿用个人授权，不额外限制知识库</label>
            {data.bases.map(b=><div className={s.pair} key={b.id}>
              <label className={s.tick}><input type="checkbox" disabled={rule.bases===null} checked={bases.includes(b.id)} onChange={()=>{const next=toggle(bases,b.id);patch({bases:next,cloudBases:rule.cloudBases?.filter(id=>next.includes(id))})}}/>{b.name}</label>
              <label className={s.tick}><input type="checkbox" disabled={!bases.includes(b.id)} checked={rule.cloudBases?.includes(b.id)||false} onChange={()=>patch({cloudBases:toggle(rule.cloudBases||[],b.id)})}/>允许外发</label>
            </div>)}
            <label className={s.tick}><input type="checkbox" checked={rule.cloud} onChange={()=>patch({cloud:!rule.cloud})}/>启用该部门云端知识问答</label>
            <label className={s.tick}><input type="checkbox" checked={!!rule.planning} onChange={()=>patch({planning:!rule.planning})}/>允许模型选技能（员工逐次确认，仅公开问题）</label>
            {team==="commerce"&&<details><summary>只读 MCP 映射</summary>
              <label className={s.tick}><input type="checkbox" checked={rule.mcp===null} onChange={()=>patch({mcp:rule.mcp===null?[]:null})}/>沿用角色授权</label>
              {data.mcp.map(m=>{const pair=[m.server,m.name],same=(v:string[])=>v[0]===m.server&&v[1]===m.name;
                return <label className={s.tick} key={JSON.stringify(pair)}><input type="checkbox" disabled={rule.mcp===null} checked={rule.mcp===null||rule.mcp.some(same)}
                  onChange={()=>patch({mcp:rule.mcp?.some(same)?rule.mcp.filter(v=>!same(v)):[...(rule.mcp||[]),pair]})}/>{m.name} · {m.enabled?"已连接":"待检查"}</label>})}
            </details>}
          </section>
          <section className={s.panel}>
            <h3><Bot size={17}/>本地试用</h3><p>验证工具选择与操作指引，使用虚拟示例，不调用模型。</p>
            <input aria-label="试用问题" value={prompt} onChange={e=>setPrompt(e.target.value)}/>
            <button className={s.secondary} onClick={()=>work(async()=>{
              const res=await api<{answer:string;tool?:{name:string}}>(root+"/"+team+"/preview",{method:"POST",body:JSON.stringify({config:rule,content:prompt})});
              setAnswer((res.tool?.name||"岗位指引")+"\n"+res.answer)
            })}>试用当前配置</button>
            {answer&&<div className={s.notice}>{answer}</div>}
          </section>
          <Effective key={JSON.stringify([team,rule,data.enterprise.active.version,active.version])}
            team={team} edit={{department:rule}} bases={data.bases}/>
          <section className={s.panel}><h3>版本管理</h3>
            <p>当前生效 V{active.version}。可将旧版本载入编辑区后重新发布。切换部门前请保存草稿。</p>
            <div className={s.row}>
              <button className={s.secondary} onClick={()=>setRule(active)}>载入发布版</button>
              {data.teams[team].versions.map(r=><button className={s.secondary} key={r.version} onClick={()=>{setRule({...r,version:active.version});setAnswer("")}}>载入 V{r.version}</button>)}
            </div>
            <div className={s.row}><button className={s.secondary} onClick={()=>save("draft")}>保存草稿</button>
              <button className={s.primary} onClick={()=>{if(confirm("确认发布"+names[team]+"的新配置和权限？"))void save("publish")}}>发布到{names[team]}</button></div>
          </section>
        </div>
      </fieldset>
    </>}
    {tab===1&&<section className={s.panel}><h3>已注册的业务能力</h3><p>工具、技能说明、执行方式与工作流共用同一份注册信息。可用范围还受发布版授权约束。</p>
      <div className={s.grid}>{data.items.map(c=><article key={c.key}><small>{names[c.team]} · {c.scope}</small><h3>{c.name}</h3><p>{c.skill}</p><b>{c.mode}</b>
        <small>{c.workflows.join(" · ")||"无后台工作流"}</small></article>)}</div>
      <h3>只读 MCP</h3>{data.mcp.map(m=><p key={m.server+m.name}>{m.name} · {m.enabled?"服务正常":"待检查"}</p>)}
    </section>}
    {tab===2&&<section className={s.panel}><div className={s.row}><h3>模型健康与备选</h3><button disabled={busy} className={s.secondary} onClick={()=>work(load)}><RefreshCw size={14}/>刷新</button></div>
      <p>连续 2 次瞬时故障后暂停 30 秒，冷却结束由下一个真实请求单次探测。状态不代表主动联测。仅部门问答在请求尚未发出且主模型已熔断时尝试一次已授权备选。默认不配置。设置备选前请先在配置中心解锁。</p>
      <div className={s.grid}>{data.models.map(m=><article key={m.id}><small>{m.purpose} · {m.name}</small><h3>{m.model}</h3>
        <b>{m.status} · 连续失败 {m.failures} 次 {m.seconds>0?" · "+m.seconds+" 秒":""}</b>
        {m.eligible?<label>对话备选<select disabled={busy} value={data.fallback[m.id]||""} onChange={e=>{
          const target=e.target.value;
          if(target&&!confirm("确认该备选模型已获相同资料的处理授权？"))return;
          void work(async()=>{const fallback=await api<Record<string,string>>(root+"/fallback",{method:"PUT",body:JSON.stringify({primary:m.id,target})});setData({...data,fallback});setNotice("备选配置已更新")})
        }}><option value="">未配置</option>{data.models.filter(t=>t.eligible&&t.id!==m.id).map(t=><option key={t.id} value={t.id}>{t.name} · {t.model}</option>)}</select></label>:<small>独立熔断，不自动更换索引或重排模型</small>}
      </article>)}</div>
      <h3>近 7 天问答追踪</h3><p>仅汇总已记录的问答，Token 只累计供应商返回的用量，不推算金额。</p>
      {Object.entries(metrics).map(([day,m])=><p key={day}>{day}　请求 {m.requests}　失败 {m.failed}　已报告 {m.tokens} tokens　缺失用量 {m.missing} 次</p>)}
      {!Object.keys(metrics).length&&<p>暂无问答记录</p>}<ModelBudget/>
    </section>}
    {tab===3&&<section className={s.panel}><h3>最近 10 次配置变更</h3>{data.audit.map((a,i)=><p key={i}>{a.at}　{a.actor}　{a.operation}　{a.detail}</p>)}{!data.audit.length&&<p>暂无配置变更</p>}</section>}
  </div>
}
