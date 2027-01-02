import type { Lead, Customer } from "../lib/contracts";
import { useState } from "react";

export function DataView({ leads, customers }: { leads: Lead[]; customers: Customer[] }) {
  const [tab, setTab] = useState<"leads" | "customers">("leads");
  const [q,setQ]=useState("");
  const match=(row:{customer_name?:string|null;contact_person?:string|null;source_platform?:string|null})=>[row.customer_name,row.contact_person,row.source_platform].join(" ").toLowerCase().includes(q.trim().toLowerCase());
  const entries=leads.filter(match), clients=customers.filter(match);
  return (
    <section className="panel">
      <div className="panel-head">
        <input type="search" placeholder="搜索客户、联系人或平台" aria-label="搜索业务数据" value={q} onChange={e=>setQ(e.target.value)}/>
        <div className="segmented">
          <button className={tab === "leads" ? "active" : ""} onClick={() => setTab("leads")}>
            线索 {entries.length}
          </button>
          <button className={tab === "customers" ? "active" : ""} onClick={() => setTab("customers")}>
            客户 {clients.length}
          </button>
        </div>
      </div>
      {tab === "leads" ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>客户</th>
                <th>联系人</th>
                <th>平台</th>
                <th>商品</th>
                <th>数量</th>
                <th>意向</th>
                <th>缺失信息</th>
                <th>建议回复</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((lead) => (
                <tr key={lead.id}>
                  <td>{lead.customer_name}</td>
                  <td>{lead.contact_person || "-"}</td>
                  <td>{lead.source_platform}</td>
                  <td>{lead.product_title || "-"}</td>
                  <td>{lead.quantity || "-"}</td>
                  <td>{lead.intent_level}</td>
                  <td>{lead.missing_info || "-"}</td>
                  <td className="summary-cell">{lead.suggested_reply}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>客户</th>
                <th>联系人</th>
                <th>地区</th>
                <th>来源</th>
                <th>联系方式</th>
                <th>线索数</th>
                <th>待处理</th>
                <th>状态</th>
                <th>摘要</th>
              </tr>
            </thead>
            <tbody>
              {clients.map((customer) => (
                <tr key={customer.id}>
                  <td>{customer.customer_name}</td>
                  <td>{customer.contact_person || "-"}</td>
                  <td>{customer.region || "-"}</td>
                  <td>{customer.source_platform || "-"}</td>
                  <td>{customer.contact || "-"}</td>
                  <td>{customer.lead_count}</td>
                  <td>{customer.pending_count}</td>
                  <td>{customer.customer_status || "-"}</td>
                  <td className="summary-cell">{customer.summary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!(tab==="leads"?entries:clients).length&&<div className="empty-line">{q?"没有匹配的记录":"暂无记录"}</div>}
    </section>
  );
}
