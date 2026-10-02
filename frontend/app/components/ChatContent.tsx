import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

export type ToolField = { name: string; label: string; type: string; required: boolean; enum?: unknown[] };

export function ChatContent({ content, messageId }: { content: string; messageId: string }) {
  // Raw HTML is disabled; external images are suppressed to avoid tracking.
  const linked = content.replace(/\[(\d+)\](?!\()/g, (_, n) => `[${n}](#source-${messageId}-${n})`);
  return <div className="answer-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={{
    img: () => null,
    a: ({ href, children }) => <a href={href} target={href?.startsWith("#") ? undefined : "_blank"} rel="noopener noreferrer" onClick={() => {
      if (href?.startsWith("#source-")) {
        const target = document.getElementById(href.slice(1));
        if (target instanceof HTMLDetailsElement) target.open = true;
      }
    }}>{children}</a>
  }}>{linked}</ReactMarkdown></div>;
}

export function ToolInputForm({ fields, disabled, onSubmit, onCancel }: {
  fields: ToolField[]; disabled: boolean;
  onSubmit: (values: Record<string, unknown>) => void;
  onCancel: () => void;
}) {
  const [values, setValues] = useState<Record<string, unknown>>({});
  return <form className="tool-input-form" onSubmit={(event) => { event.preventDefault(); onSubmit(values); }}>
    {fields.map((field) => <label className="field" key={field.name}>
      <span>{field.label}{field.required ? " *" : ""}</span>
      {field.enum?.length ? <select required={field.required} disabled={disabled} value={String(values[field.name] ?? "")} onChange={(event) => {
        const selected = field.enum?.find((value) => String(value) === event.target.value);
        setValues({ ...values, [field.name]: selected });
      }}><option value="">请选择</option>{field.enum.map((value) => <option key={String(value)} value={String(value)}>{String(value)}</option>)}</select>
        : field.type === "boolean" ? <select required={field.required} disabled={disabled} value={values[field.name] === undefined ? "" : String(values[field.name])} onChange={(event) => setValues({ ...values, [field.name]: event.target.value === "true" })}><option value="">请选择</option><option value="true">是</option><option value="false">否</option></select>
        : <input maxLength={1000} required={field.required} disabled={disabled} type={["number", "integer"].includes(field.type) ? "number" : "text"} step={field.type === "integer" ? 1 : "any"} onChange={(event) => setValues({ ...values, [field.name]: field.type === "string" ? event.target.value : Number(event.target.value) })} />}
    </label>)}
    <div className="action-row"><button className="button primary" type="submit" disabled={disabled}>继续查询</button><button className="button secondary" type="button" disabled={disabled} onClick={onCancel}>取消查询</button></div>
  </form>;
}
