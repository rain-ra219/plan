import {useEffect,useState} from "react";
import {api} from "../lib/api";

const root="/api/admin/agents/budget";
type Bill={month:string;total:number;settings:{version:number;monthly:number;reserve:number};
  calls:{id:string;created:string;purpose:string;model:string;host:string;actual:number|null;reserved:number;status:string;tokens?:{total_tokens?:number}}[]};
const yuan=(amount:number)=>"¥"+(amount/100).toFixed(2);
function cents(value:string){
  if(!/^\d{1,7}(\.\d{1,2})?$/.test(value))throw Error("请输入非负金额，最多两位小数");
  return Math.round(Number(value)*100);
}

export function ModelBudget(){
  const [data,setData]=useState<Bill>();
  const [notice,setNotice]=useState("");
  const [busy,setBusy]=useState(false);
  async function request(path="",method="GET",payload?:object){
    setBusy(true);setNotice("");
    try{setData(await api<Bill>(root+path,{method,body:JSON.stringify(payload)}));if(method!=="GET")setNotice("已保存")}
    catch(e){setNotice((e as Error).message)}finally{setBusy(false)}
  }
  useEffect(()=>{void request()},[]);
  return <section>
    <h3>模型月预算</h3>
    <p>按北京时间自然月统计共享模型接口的对话、向量和重排请求。每次先预留固定金额，按供应商账单手动核销。实际费用可能超过预留。两项填 0 关闭后，新调用不再登记。</p>
    {notice&&<p role="status">{notice}</p>}
    {data&&<>
      <form key={data.settings.version} style={{display:"flex",gap:12,flexWrap:"wrap",alignItems:"end"}} onSubmit={e=>{
        e.preventDefault();const form=new FormData(e.currentTarget);
        try{
          const monthly=cents(String(form.get("monthly"))),reserve=cents(String(form.get("reserve")));
          if(!monthly&&data.settings.monthly&&!confirm("确认关闭预算保护和新增调用登记？"))return;
          void request("","PUT",{monthly,reserve,version:data.settings.version});
        }catch(e){setNotice((e as Error).message)}
      }}>
        <label>每月预算（元）<input required name="monthly" inputMode="decimal" defaultValue={data.settings.monthly/100}/></label>
        <label>每次预留（元）<input required name="reserve" inputMode="decimal" defaultValue={data.settings.reserve/100}/></label>
        <button className="button primary fit" disabled={busy}>保存预算</button>
      </form>
      <p>{data.settings.monthly?"预算保护已开启":"预算保护未开启"}　<input type="month" value={data.month} disabled={busy} onChange={e=>{if(e.target.value)void request("?month="+e.target.value)}}/>　已核销和预留合计 {yuan(data.total)} · 待核销 {data.calls.filter(r=>r.actual===null).length} 笔　<button disabled={busy} onClick={()=>request("?month="+data.month)}>刷新</button></p>
      <div style={{maxHeight:360,overflow:"auto"}}>{data.calls.map(row=><p key={row.id}>
        {row.created} · {row.host} · {row.model} · {row.purpose} · {row.tokens?.total_tokens??"未知"} tokens　{row.actual!==null?"已核销 "+yuan(row.actual):<>
          {row.status==="returned"?"已返回":row.status==="pending"?"处理中或待核实":"结果未知"} · 预留 {yuan(row.reserved)}　
          <button disabled={busy} onClick={()=>{
            const input=prompt("仅在已核对供应商最终账单后输入本次实际费用（元）。提交后不能重复核销。");
            if(input===null)return;
            try{void request("/settle","POST",{month:data.month,ticket:row.id,actual:cents(input)})}catch(e){setNotice((e as Error).message)}
          }}>核销</button></>}
      </p>)}</div>
    </>}
  </section>
}
