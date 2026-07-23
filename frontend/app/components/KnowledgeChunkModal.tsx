import { FileText, Loader2, RefreshCw, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { ChunkSettings, KnowledgeChunkSettings } from "./KnowledgeChunkSettings";


type KnowledgeChunk = {
  chunk_index: number;
  page: number;
  text: string;
  character_count: number;
};

type ChunkDocument = {
  id: string;
  filename: string;
  chunk_count: number;
  chunk_strategy: ChunkSettings["chunk_strategy"];
  chunk_size: number;
  chunk_overlap: number;
};


export function KnowledgeChunkModal({
  document,
  readOnly,
  onClose,
  onReindexed,
  setNotice
}: {
  document: ChunkDocument;
  readOnly: boolean;
  onClose: () => void;
  onReindexed: () => Promise<void>;
  setNotice: (value: string) => void;
}) {
  const [chunks, setChunks] = useState<KnowledgeChunk[]>([]);
  const [loading, setLoading] = useState(true);
  const [visibleCount, setVisibleCount] = useState(20);
  const [reindexing, setReindexing] = useState(false);
  const [settings, setSettings] = useState<ChunkSettings>({
    chunk_strategy: document.chunk_strategy,
    chunk_size: document.chunk_size,
    chunk_overlap: document.chunk_overlap
  });

  useEffect(() => {
    let active = true;
    setLoading(true);
    api<KnowledgeChunk[]>(`/api/knowledge-documents/${document.id}/chunks`)
      .then((payload) => {
        if (active) setChunks(payload);
      })
      .catch((error) => {
        if (active) {
          setNotice(error instanceof Error ? error.message : "片段加载失败");
          onClose();
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [document.id, onClose, setNotice]);

  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  const visibleChunks = chunks.slice(0, visibleCount);

  const reindex = async () => {
    if (!window.confirm("重新索引会再次调用 Embedding 模型，可能产生少量费用。确认继续吗？")) return;
    setReindexing(true);
    try {
      await api(`/api/knowledge-documents/${document.id}/reindex`, {
        method: "POST",
        body: JSON.stringify(settings)
      });
      setNotice("重新索引任务已进入队列");
      await onReindexed();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "重新索引失败");
    } finally {
      setReindexing(false);
    }
  };

  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <section className="chunk-modal" onMouseDown={(event) => event.stopPropagation()}>
        <header>
          <div>
            <span><FileText size={18} /></span>
            <div>
              <h2>{document.filename}</h2>
              <p>{loading ? "正在读取片段正文" : `共 ${chunks.length} 个片段 · 点击遮罩或按 Esc 关闭`}</p>
            </div>
          </div>
          <button type="button" onClick={onClose} title="关闭"><X size={18} /></button>
        </header>

        {loading ? (
          <div className="chunk-loading"><Loader2 className="spin" size={22} />正在读取片段正文</div>
        ) : (
          <>
            {!readOnly ? (
              <div className="chunk-reindex-panel">
                <KnowledgeChunkSettings value={settings} onChange={setSettings} disabled={reindexing} />
                <button className="button secondary fit" type="button" onClick={reindex} disabled={reindexing}>
                  {reindexing ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}重新索引
                </button>
                <small>修改参数后重新生成片段和向量；此操作会调用 Embedding 模型。</small>
              </div>
            ) : null}
            {chunks.length !== document.chunk_count ? (
              <div className="chunk-warning">文档记录为 {document.chunk_count} 个片段，当前读取到 {chunks.length} 个。</div>
            ) : null}
            <div className="chunk-list">
              {visibleChunks.map((chunk) => (
                <article className="chunk-card" key={chunk.chunk_index}>
                  <div>
                    <strong>片段 {chunk.chunk_index + 1}</strong>
                    <span>第 {chunk.page} 页 · {chunk.character_count} 字符</span>
                  </div>
                  <pre>{chunk.text}</pre>
                </article>
              ))}
              {!chunks.length ? <div className="empty-line">没有找到该文档的片段正文</div> : null}
            </div>
            {visibleCount < chunks.length ? (
              <footer>
                <span>已显示 {visibleChunks.length}/{chunks.length}</span>
                <button className="button secondary fit" type="button" onClick={() => setVisibleCount((value) => value + 50)}>继续加载</button>
              </footer>
            ) : null}
          </>
        )}
      </section>
    </div>
  );
}
