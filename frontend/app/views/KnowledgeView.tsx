import { DocumentReview } from "../components/DocumentReview";
import { Folder, FolderOpen, ChevronDown, Library, Eye, FileText, Loader2, Plus, Trash2, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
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
  level?:number;
  access?:string;
  review_state: "legacy" | "stale" | "pending" | "failed" | "running" | "indexed" | "published";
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
  const [adding,setAdding]=useState(false);
  const [uploading,setUploading]=useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [chunkSettings, setChunkSettings] = useState<ChunkSettings>({
    chunk_strategy: "fixed_size",
    chunk_size: 800,
    chunk_overlap: 120
  });
  const [level,setLevel]=useState(0);
  const [review,setReview]=useState<KnowledgeDocument|null>(null);
  const [busy, setBusy] = useState("");
  const [previewDocument, setPreviewDocument] = useState<KnowledgeDocument | null>(null);

  const selected = useMemo(() => bases.find((item) => item.id === selectedId) ?? null, [bases, selectedId]);
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const currentBase = useRef(selectedId);
  const documentRequest = useRef(0);
  const needsReview = (doc: KnowledgeDocument) => ["legacy", "stale", "pending", "failed"].includes(doc.review_state);
  const pending = documents.filter(needsReview);
  const legacy = pending.filter(doc => doc.review_state === "legacy");
  const visible = documents.filter(doc => {
    if (!doc.filename.toLowerCase().includes(search.trim().toLowerCase())) return false;
    if (filter === "attention") return needsReview(doc);
    return filter === "all" || doc.review_state === filter;
  });
  const position = visible.findIndex(doc => doc.id === review?.id);
  const next = visible.slice(position + 1).find(needsReview);
  const processing = documents.some((item) => item.status === "queued" || item.status === "processing");

  const loadBases = async () => {
    const payload = await api<KnowledgeBase[]>("/api/knowledge-bases");
    setBases(payload);
    setSelectedId((current) => current || payload[0]?.id || "");
  };

  const loadDocuments = async (knowledgeBaseId = selectedId) => {
    if (knowledgeBaseId !== currentBase.current) return;
    const request = ++documentRequest.current;
    if (!knowledgeBaseId) {
      setDocuments([]);
      return;
    }
    const docs = await api<KnowledgeDocument[]>(`/api/knowledge-bases/${knowledgeBaseId}/documents`);
    if (request === documentRequest.current) setDocuments(docs);
  };

  useEffect(() => {
    loadBases().catch((error) => setNotice(error instanceof Error ? error.message : "知识库加载失败"));
  }, []);

  useEffect(() => {
    currentBase.current = selectedId;
    setUploading(false);
    setDocuments([]);
    setFilter("all");
    setSearch("");
    setReview(null);
    setPreviewDocument(null);
    setFile(null);
    setLevel(0);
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
      setAdding(false);setName("");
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
    if (!selectedId || !file) return setNotice("请选择知识库和待上传文件");
    if(level!==1&&level!==2)return setNotice("请核对资料等级，三级和四级资料禁止上传");
    setBusy("upload");
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("level", String(level));
      body.append("chunk_strategy", chunkSettings.chunk_strategy);
      body.append("chunk_size", String(chunkSettings.chunk_size));
      body.append("chunk_overlap", String(chunkSettings.chunk_overlap));
      const result = await api<{ created: boolean }>(`/api/knowledge-bases/${selectedId}/documents`, {
        method: "POST",
        body
      });
      setUploading(false);setFile(null);setLevel(0);setSearch("");setFilter("all");
      await Promise.all([loadBases(), loadDocuments(selectedId)]);
      setNotice(result.created ? "文档待审核，尚未调用模型" : "相同文档已经存在");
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
        <div className="panel-head"><h2><Library size={18}/> 知识库 <span>{bases.length}</span></h2>
          {!readOnly&&<button className="button secondary fit" aria-expanded={adding} onClick={()=>setAdding(!adding)}>{adding?"取消":<><Plus size={15}/>新建</>}</button>}</div>
        {!readOnly && adding ? (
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
              {item.id===selectedId?<FolderOpen size={19}/>:<Folder size={19}/>}<strong>{item.name}</strong>
              <span>{item.ready_count}/{item.document_count} 文档 · {item.chunk_count} 片段</span>
            </button>
          ))}
        </div>
      </section>

      <section className="panel kb-files">
        <div className="panel-head">
          <div><h2>{selected?.name || "请选择知识库"}</h2><span>{selected?.description}</span></div>
          {selected && !readOnly ? <div className="action-row"><button className="button primary fit" aria-expanded={uploading} onClick={()=>setUploading(!uploading)}><Upload size={16}/>{uploading?"收起上传":"上传资料"}</button><button className="icon-button" title="删除知识库" aria-label="删除知识库" onClick={removeBase} disabled={busy === "delete-base"}><Trash2 size={16} /></button></div> : null}
        </div>
        {selected ? (
          <>
            <div className="kb-metrics">{[["全部文档",selected.document_count],["已建索引",selected.ready_count],["知识片段",selected.chunk_count]].map(([key,n])=><div key={key}>{key}<strong>{n}</strong></div>)}</div>
            {!readOnly ? (
              <div className="kb-upload" hidden={!uploading}>
                <label>资料等级　<select value={level} onChange={e=>setLevel(Number(e.target.value))}>
                  <option value={0}>请先确认资料等级</option><option value={1}>一级 · 公开资料</option><option value={2}>二级 · 内部普通资料</option>
                  <option disabled>三级经营数据、四级敏感资料禁止上传</option>
                </select></label>
                <p>仅上传获准存放的 PDF、DOCX、TXT、CSV 或 XLSX。表格限 5 MB，首行列名，编号和日期请转文本，数字按原值读取，不支持公式或隐藏行列。审核通过后才会调用模型。</p>
                <div className="knowledge-upload-row">
                  <label className="file-picker">
                    <Upload size={18} />
                    <span>{file?.name || "选择文档（30 MB）或表格（5 MB）"}</span>
                    <input key={selectedId} type="file" accept=".pdf,.docx,.txt,.csv,.xlsx,text/plain" onChange={(event) => {setFile(event.target.files?.[0] ?? null);event.target.value=""}} />
                  </label>
                  <button className="button primary fit" onClick={uploadDocument} disabled={!level || !file || busy === "upload"}>
                    {busy === "upload" ? <Loader2 className="spin" size={16} /> : <Upload size={16} />}上传待审
                  </button>
                </div>
                <details><summary>切块设置 · {strategyLabel(chunkSettings.chunk_strategy)} {chunkSettings.chunk_size}/{chunkSettings.chunk_overlap} <ChevronDown size={14}/></summary><KnowledgeChunkSettings value={chunkSettings} onChange={setChunkSettings} disabled={busy === "upload"} /></details>
              </div>
            ) : null}
            {!readOnly && documents.length > 0 && (
              <section aria-label="审核管理" className="kb-review">
                <div style={{display:"flex",gap:10,alignItems:"center",flexWrap:"wrap"}}>
                  <strong>待处理 {pending.length} 份</strong>
                  <select aria-label="按审核状态筛选" value={filter} onChange={e=>setFilter(e.target.value)}>
                    <option value="all">全部资料（{documents.length}）</option>
                    <option value="attention">需要处理（{pending.length}）</option>
                    <option value="legacy">历史待补审（{legacy.length}）</option>
                    <option value="stale">版本或模型变化</option>
                    <option value="failed">索引失败</option>
                    <option value="indexed">仅批准索引</option>
                    <option value="published">已批准内部问答</option>
                  </select>
                  <input type="search" aria-label="按文件名查找" placeholder="查找文件名" value={search} onChange={e=>setSearch(e.target.value)}/>
                  {next && <button className="button secondary fit" onClick={()=>setReview(next)}>逐份审核</button>}
                </div>
                {legacy.length > 0 && <p>有 {legacy.length} 份历史资料未补审。请逐份核对原文和模型服务。同一版本审核通过后，仍有访问权限的员工可刷新历史列表。</p>}
              </section>
            )}
            <div className="document-list">
              {visible.map((document) => (
                <article className="document-row" key={document.id}>
                  <span className="kb-type" data-ext={document.filename.split(".").pop()?.toLowerCase()}><FileText size={19} /></span>
                  <div>
                    <strong title={document.filename}>{document.filename}</strong>
                    <span>{document.level===1?"一级公开":document.level===2?"二级内部":"未分级"} · {document.access}</span>
                    <span>{formatBytes(document.size_bytes)} · {document.chunk_count} 片段 · {strategyLabel(document.chunk_strategy)} {document.chunk_size}/{document.chunk_overlap}</span>
                    {document.error_message ? <em>{document.error_message}</em> : null}
                  </div>
                  <span className={`status ${statusClass(document.status)}`}>{statusLabel(document.status)}</span>
                  <div className="document-actions">
                    {!readOnly&&<button className="button secondary fit" onClick={()=>setReview(document)}>审核与授权</button>}
                    {document.status === "ready" ? <button className="button secondary fit" onClick={() => setPreviewDocument(document)}><Eye size={15} />查看切块</button> : null}
                    {!readOnly ? <button className="icon-button" onClick={() => removeDocument(document)} disabled={busy === document.id} title="删除文档"><Trash2 size={16} /></button> : null}
                  </div>
                </article>
              ))}
              {documents.length > 0 && !visible.length && <div className="empty-line">无匹配资料，请调整筛选条件</div>}
              {!documents.length ? <div className="empty-line">尚未上传文档</div> : null}
            </div>
          </>
        ) : <div className="empty-line">请先新建知识库</div>}
        </section>
      </div>
      {review&&!readOnly&&<DocumentReview key={review.id} doc={review} next={next ? ()=>setReview(next) : undefined} close={()=>setReview(null)} done={async message=>{setReview(null);setNotice(message);await Promise.all([loadBases(),loadDocuments()])}}/>}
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
  return ({ review:"待审核", queued: "排队中", processing: "解析中", ready: "已建索引", failed: "失败" } as Record<string, string>)[status] ?? status;
}

function statusClass(status: string) {
  return ({ review:"pending", queued: "pending", processing: "running", ready: "success", failed: "failed" } as Record<string, string>)[status] ?? "unknown";
}

function strategyLabel(strategy: string) {
  return strategy === "structure_aware" ? "按段落" : "固定长度";
}

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}
