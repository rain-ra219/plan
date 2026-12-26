import { useState } from "react";
import { NotebookPen } from "lucide-react";
import { api } from "../lib/api";
import { type Memory, type MemoryField, useSubmission } from "./simulationApi";

const labels: Record<MemoryField, string> = {
  sku: "关注商品", vehicle: "车型与年份", engine: "发动机", quantity: "上次需求量", destination: "目的地",
};
const fields = Object.keys(labels) as MemoryField[];

export default function CustomerMemory({ memory, revision, editable, url, refresh }: {
  memory: Memory; revision: number; editable: boolean; url: string; refresh: () => void;
}) {
  const [values, setValues] = useState<Partial<Record<MemoryField, string>>>();
  const { submit, busy, error } = useSubmission();
  const active = fields.filter(key => memory[key]);
  const editing = !!values && editable;

  function save() {
    if (!editing) return;
    const changes = Object.fromEntries(fields.flatMap(key => {
      const next = values[key]?.trim() || "";
      return next === (memory[key]?.value || "") ? [] : [[key, next || null]];
    }));
    if (!Object.keys(changes).length) { setValues(undefined); return; }
    void submit(String(revision), async () => {
      await api(url + "/memory", { method: "PATCH", body: JSON.stringify({ revision, values: changes }) });
      setValues(undefined); refresh();
    });
  }

  return <details className="sim-memory" open={editable && active.length > 0}>
    <summary><NotebookPen size={15} />客户记忆 · {active.length} 项</summary>
    <p>{editing ? "清空字段并保存即可删除。" : "仅帮助理解后续追问，数量以本次确认为准。"}</p>
    {(editing ? fields : active).map(key => {
      const fact = memory[key];
      return <div key={key}>
        {editing ? <label>{labels[key]}<input maxLength={100} disabled={busy} value={values[key] ?? ""} onChange={e => setValues({ ...values, [key]: e.target.value })} /></label> :
          fact && <><span>{labels[key]}</span><strong>{fact.value}</strong><small>{fact.origin === "seller" ? "业务员核对" : "买家原文 · AI 提取"} · {new Date(fact.updated_at).toLocaleDateString("zh-CN")}</small></>}
      </div>;
    })}
    {editing ? <footer><button className="sales-secondary" onClick={() => setValues(undefined)} disabled={busy}>取消</button><button className="sales-primary" onClick={save} disabled={busy}>保存记忆</button></footer> : editable ?
      <button className="sales-secondary" onClick={() => setValues(Object.fromEntries(active.map(key => [key, memory[key]?.value]))) }>核对与修改</button> : <small>回复后可手动补充或更正。</small>}
    {error && <p role="alert" className="sim-error">{error}</p>}
  </details>;
}
