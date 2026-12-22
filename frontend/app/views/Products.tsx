import { useState, useEffect } from "react";
import { api } from "../lib/api";
import s from "./agent.module.css";

type Item={code:string;sku:string;name:string;spec:string;use:string;caution:string;category:string};

export function Products({employee}:{employee:boolean}){
  const [items,setItems]=useState<Item[]>([]);
  const [query,search]=useState("");
  const [status,setStatus]=useState("正在读取产品…");
  useEffect(()=>{api<{items:Item[]}>("/api/products").then(d=>{setItems(d.items);setStatus("没有匹配的编号或名称")}).catch(()=>setStatus("产品不可用，请核对授权"))},[]);
  const filtered=items.filter(item=>[item.name,item.sku,item.spec,item.category].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  return <div className={s.page}>
    <section className={s.panel}><h3>产品档案 · 虚拟数据</h3>
      <p>共 {new Set(items.map(i=>i.code)).size} 款 · {items.length} 个规格。仅供流程验证，不计入真实库存或对外发布。</p>
      <input type="search" placeholder="输入编号、名称、规格或品类" value={query} onChange={e=>search(e.target.value)}/>
      <div className={s.grid}>{filtered.map(p=><article key={p.sku}>
        <small>{p.category}　{p.sku} · 虚拟</small><h3>{p.name}</h3><b>{p.spec}</b>
        <p>用法　{p.use}</p><p>注意　{p.caution}</p>
        {employee&&<a href={"/chat?sku="+encodeURIComponent(p.sku)}>向助手询问这个规格 →</a>}
      </article>)}</div>{!filtered.length&&<p>{status}</p>}
    </section>
  </div>
}
