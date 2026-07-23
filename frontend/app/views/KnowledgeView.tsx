import { Eye, FileText, Loader2, Plus, Trash2, Upload } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { KnowledgeChunkModal } from "../components/KnowledgeChunkModal";
import { ChunkSettings, KnowledgeChunkSettings } from "../components/KnowledgeChunkSettings";
import { api } from "../lib/api";


type KnowledgeBase = {
  id: string;
  name: string;
  description: string;
  document_count: number;
  ready_count: number;
  chunk_count: number;
};

type KnowledgeDocument = {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  status: string;
  chunk_count: number;
  chunk_strategy: ChunkSettings["chunk_strategy"];
  chunk_size: number;
  chunk_overlap: number;
  error_message?: string | null;
  created_at: string;
};


export function KnowledgeView({ setNotice, readOnly = false }: { setNotice: (value: string) => void; readOnly?: boolean }) {
  const [bases, setBases] = useState<KnowledgeBase[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [chunkSettings, setChunkSettings] = useState<ChunkSettings>({
    chunk_strategy: "fixed_size",
    chunk_size: 800,
    chunk_overlap: 120
  });
  const [busy, setBusy] = useState("");
  const [previewDocument, setPreviewDocument] = useState<KnowledgeDocument | null>(null);

  const selected = useMemo(() => bases.find((item) => item.id === selectedId) ?? null, [bases, selectedId]);
  const processing = documents.some((item) => item.status === "queued" || item.status === "processing");

  const loadBases = async () => {
    const payload = await api<KnowledgeBase[]>("/api/knowledge-bases");
    setBases(payload);
    setSelectedId((current) => current || payload[0]?.id || "");
  };

  const loadDocuments = async (knowledgeBaseId = selectedId) => {
    if (!knowledgeBaseId) {
      setDocuments([]);
      return;
    }
    setDocuments(await api<KnowledgeDocument[]>(`/api/knowledge-bases/${knowledgeBaseId}/documents`));
  };

  useEffect(() => {
    loadBases().catch((error) => setNotice(error instanceof Error ? error.message : "知识库加载失败"));
  }, []);

  useEffect(() => {
    loadDocuments().catch((error) => setNotice(error instanceof Error ? error.message : "文档加载失败"));
  }, [selectedId]);

  useEffect(() => {
    if (!processing || !selectedId) return;
    const timer = window.setInterval(() => {
      void Promise.all([loadBases(), loadDocuments(selectedId)]).catch((error) =>
        setNotice(error instanceof Error ? error.message : "文档状态刷新失败")
      );
    }, 3000);
    return () => window.clearInterval(timer);
  }, [processing, selectedId]);

  const createBase = async () => {
    if (!name.trim()) return setNotice("请填写知识库名称");
    setBusy("create");
    try {
      const created = await api<KnowledgeBase>("/api/knowledge-bases", {
        method: "POST",
        body: JSON.stringify({ name, description })
      });
      setName("");
      setDescription("");
      await loadBases();
      setSelectedId(created.id);
      setNotice("知识库已创建");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "知识库创建失败");
    } finally {
      setBusy("");
    }
  };

  const uploadDocument = async () => {
    if (!selectedId || !file) return setNotice("请选择知识库和PDF/Word文件");
    setBusy("upload");
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("chunk_strategy", chunkSettings.chunk_strategy);
      body.append("chunk_size", String(chunkSettings.chunk_size));
      body.append("chunk_overlap", String(chunkSettings.chunk_overlap));
      const result = await api<{ created: boolean }>(`/api/knowledge-bases/${selectedId}/documents`, {
        method: "POST",
        body
      });
      setFile(null);
      await Promise.all([loadBases(), loadDocuments(selectedId)]);
      setNotice(result.created ? "文档已进入处理队列" : "相同文档已经存在");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "文档上传失败");
    } finally {
      setBusy("");
    }
  };

  const removeDocument = async (document: KnowledgeDocument) => {
    if (!window.confirm(`删除文档：${document.filename}？`)) return;
    setBusy(document.id);
    try {
      await api(`/api/knowledge-documents/${document.id}`, { method: "DELETE" });
      await Promise.all([loadBases(), loadDocuments(selectedId)]);
      setNotice("文档已删除");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "文档删除失败");
    } finally {
      setBusy("");
    }
  };

  const removeBase = async () => {
    if (!selected || !window.confirm(`删除知识库“${selected.name}”及其全部文档？`)) return;
    setBusy("delete-base");
    try {
      await api(`/api/knowledge-bases/${selected.id}`, { method: "DELETE" });
      setSelectedId("");
      setDocuments([]);
      await loadBases();
      setNotice("知识库已删除");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "知识库删除失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <>
      <div className="knowledge-layout">
      <section className="panel knowledge-sidebar">
        <div className="panel-head"><h2>知识库</h2></div>
        {!readOnly ? (
          <div className="stack compact-stack">
            <input placeholder="知识库名称" value={name} onChange={(event) => setName(event.target.value)} />
            <input placeholder="用途说明（可选）" value={description} onChange={(event) => setDescription(event.target.value)} />
            <button className="button primary" onClick={createBase} disabled={busy === "create"}>
              {busy === "create" ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}新建知识库
            </button>
          </div>
        ) : null}
        <div className="knowledge-base-list">
          {bases.map((item) => (
            <button key={item.id} className={item.id === selectedId ? "knowledge-base-item active" : "knowledge-base-item"} onClick={() => setSelectedId(item.id)}>
              <strong>{item.name}</strong>
              <span>{item.ready_count}/{item.document_count} 文档 · {item.chunk_count} 片段</span>
            </button>
          ))}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <div><h2>{selected?.name || "请选择知识库"}</h2><span>{selected?.description}</span></div>
          {selected && !readOnly ? <button className="button danger fit" onClick={removeBase} disabled={busy === "delete-base"}><Trash2 size={16} />删除知识库</button> : null}
        </div>
        {selected ? (
          <>
            {!readOnly ? (
              <>
                <div className="knowledge-upload-row">
                  <label className="file-picker">
                    <Upload size={18} />
                    <span>{file?.name || "选择 PDF、Word 或 TXT（最大 30MB）"}</span>
                    <input type="file" accept=".pdf,.docx,.txt,text/plain" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
                  </label>
                  <button className="button primary fit" onClick={uploadDocument} disabled={!file || busy === "upload"}>
                    {busy === "upload" ? <Loader2 className="spin" size={16} /> : <Upload size={16} />}上传并处理
                  </button>
                </div>
                <KnowledgeChunkSettings value={chunkSettings} onChange={setChunkSettings} disabled={busy === "upload"} />
              </>
            ) : null}
            <div className="document-list">
              {documents.map((document) => (
                <article className="document-row" key={document.id}>
                  <FileText size={20} />
                  <div>
                    <strong>{document.filename}</strong>
                    <span>{formatBytes(document.size_bytes)} · {document.chunk_count} 片段 · {strategyLabel(document.chunk_strategy)} {document.chunk_size}/{document.chunk_overlap}</span>
                    {document.error_message ? <em>{document.error_message}</em> : null}
                  </div>
                  <span className={`status ${statusClass(document.status)}`}>{statusLabel(document.status)}</span>
                  <div className="document-actions">
                    {document.status === "ready" ? <button className="button secondary fit" onClick={() => setPreviewDocument(document)}><Eye size={15} />查看切块</button> : null}
                    {!readOnly ? <button className="icon-button" onClick={() => removeDocument(document)} disabled={busy === document.id} title="删除文档"><Trash2 size={16} /></button> : null}
                  </div>
                </article>
              ))}
              {!documents.length ? <div className="empty-line">尚未上传文档</div> : null}
            </div>
          </>
        ) : <div className="empty-line">请先新建知识库</div>}
        </section>
      </div>
      {previewDocument ? (
        <KnowledgeChunkModal
          document={previewDocument}
          readOnly={readOnly}
          onClose={() => setPreviewDocument(null)}
          onReindexed={async () => {
            setPreviewDocument(null);
            await Promise.all([loadBases(), loadDocuments(selectedId)]);
          }}
          setNotice={setNotice}
        />
      ) : null}
    </>
  );
}

function statusLabel(status: string) {
  return ({ queued: "排队中", processing: "解析中", ready: "已完成", failed: "失败" } as Record<string, string>)[status] ?? status;
}

function statusClass(status: string) {
  return ({ queued: "pending", processing: "running", ready: "success", failed: "failed" } as Record<string, string>)[status] ?? "unknown";
}

function strategyLabel(strategy: string) {
  return strategy === "structure_aware" ? "按段落" : "固定长度";
}

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}
