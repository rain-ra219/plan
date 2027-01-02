import { Download, Loader2, Play } from "lucide-react";
import { useState } from "react";
import { api } from "../lib/api";
import { StatusBadge } from "../components/StatusBadge";

export function UploadView({
  setNotice,
  setBusy,
  busy,
  refreshAll,
  readOnly = false
}: {
  setNotice: (value: string) => void;
  setBusy: (value: string) => void;
  busy: string;
  refreshAll: () => Promise<void>;
  readOnly?: boolean;
}) {
  const [filename, setFilename] = useState("");
  const [content, setContent] = useState("");
  const [result, setResult] = useState<Record<string, unknown> | null>(null);

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    setFilename(file.name);
    setContent(await file.text());
    setResult(null);
  };

  const runWorkflow = async () => {
    if (!content) {
      setNotice("请选择 CSV 文件");
      return;
    }
    setBusy("run-workflow");
    try {
      const payload = await api<Record<string, unknown>>("/api/workflows/lead-import/run", {
        method: "POST",
        body: JSON.stringify({ filename, content })
      });
      setResult(payload);
      await refreshAll();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "工作流运行失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>数据清洗</h2>
        <StatusBadge status={content ? "ready" : "waiting"} />
      </div>
      {readOnly ? <div className="readonly-note">演示账号可以查看 CSV 工作流设计与示例文件，但不能上传或写入业务数据。</div> : null}
      <ol className="import-steps">{["核对字段","选择 CSV","查看清洗结果"].map((label,i)=><li key={label} aria-current={(result?2:content?1:0)===i?"step":undefined}><b>{i+1}</b>{label}</li>)}</ol>
      <div className="upload-guide">
        <div>
          <strong>先确认 CSV 字段</strong>
          <span>支持 UTF-8 CSV；建议包含来源平台、询盘时间、客户名称、联系人、联系方式、商品标题、咨询内容和数量。</span>
        </div>
        <a className="button secondary fit" href="/templates/lead-import-template.csv" download>
          <Download size={16} />
          下载示例 CSV
        </a>
      </div>
      <div className="upload-zone">
        <input type="file" accept=".csv,text/csv" disabled={readOnly} onChange={(event) => handleFile(event.target.files?.[0])} />
        <div>
          <strong>{filename || "未选择文件"}</strong>
          <span>{content ? `${content.length} 个字符` : "等待上传 CSV"}</span>
        </div>
        <button className="button primary" onClick={runWorkflow} disabled={readOnly || !content || busy === "run-workflow"}>
          {busy === "run-workflow" ? <Loader2 className="spin" size={16} /> : <Play size={16} />}
          运行工作流
        </button>
      </div>
      {result ? (
        <div className="import-output"><h3>清洗结果</h3>{Object.entries(result).map(([key,value])=><div key={key}><strong>{key}</strong>{typeof value==="object"?<pre className="result-box">{JSON.stringify(value,null,2)}</pre>:<span>{String(value)}</span>}</div>)}</div>
      ) : null}
    </section>
  );
}
