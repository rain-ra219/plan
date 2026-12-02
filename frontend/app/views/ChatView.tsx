import { BookOpen, Loader2, MessageSquarePlus, Send, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { refreshAfterChatSuccess } from "../lib/chatNavigation";
import { ChatContent, ToolField, ToolInputForm } from "../components/ChatContent";


type KnowledgeBase = { id: string; name: string; ready_count: number };
type ModelProfile = {
  id: string;
  name: string;
  purpose: string;
  model: string;
  providerMode: string;
  enabled: boolean;
  isDefault: boolean;
};
type ChatSession = { id: string; knowledge_base_id: string; knowledge_base_name?: string; title: string; message_count?: number };
type Source = {
  filename: string;
  page: number;
  text: string;
  rerank_score?: number;
  source_type?: "rag" | "mcp";
  tool_name?: string;
  status?: string;
  input_fields?: ToolField[];
};
type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: Source[];
  model_profile_id?: string;
  model_profile_name?: string;
  model_name?: string;
  created_at: string;
};
type ChatResponse = { session: ChatSession; user_message: ChatMessage; assistant_message: ChatMessage };


export function ChatView({ setNotice, readOnly = false }: { setNotice: (value: string) => void; readOnly?: boolean }) {
  const [bases, setBases] = useState<KnowledgeBase[]>([]);
  const [models, setModels] = useState<ModelProfile[]>([]);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [knowledgeBaseId, setKnowledgeBaseId] = useState("");
  const [modelProfileId, setModelProfileId] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [content, setContent] = useState("");
  const [sending, setSending] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const requestVersion = useRef(0);

  const selectedBase = useMemo(() => bases.find((item) => item.id === knowledgeBaseId), [bases, knowledgeBaseId]);
  const selectedModel = useMemo(() => models.find((item) => item.id === modelProfileId), [models, modelProfileId]);
  const visibleSessions = useMemo(
    () => sessions.filter((item) => item.knowledge_base_id === knowledgeBaseId),
    [sessions, knowledgeBaseId]
  );

  const loadNavigation = async () => {
    const [knowledgeBases, modelProfiles, chatSessions] = await Promise.all([
      api<KnowledgeBase[]>("/api/knowledge-bases"),
      api<ModelProfile[]>("/api/chat/models"),
      api<ChatSession[]>("/api/chat/sessions")
    ]);
    const availableModels = modelProfiles.filter((item) => item.model);
    setBases(knowledgeBases);
    setModels(availableModels);
    setSessions(chatSessions);
    setKnowledgeBaseId((current) => current || knowledgeBases[0]?.id || "");
    setModelProfileId((current) => {
      if (availableModels.some((item) => item.id === current)) return current;
      return availableModels.find((item) => item.purpose === "text")?.id
        || availableModels.find((item) => item.isDefault)?.id
        || availableModels[0]?.id
        || "";
    });
  };

  useEffect(() => {
    loadNavigation().catch((error) => setNotice(error instanceof Error ? error.message : "对话加载失败"));
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  const openSession = async (session: ChatSession) => {
    const version = ++requestVersion.current;
    setSending(false);
    setMessages([]);
    try {
      setSessionId(session.id);
      setKnowledgeBaseId(session.knowledge_base_id);
      const result = await api<ChatMessage[]>(`/api/chat/sessions/${session.id}/messages`);
      if (version === requestVersion.current) setMessages(result);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "对话记录加载失败");
    }
  };

  const newChat = () => {
    requestVersion.current++;
    setSending(false);
    setSessionId("");
    setMessages([]);
    setContent("");
  };

  const send = async (toolInputs?: Record<string, unknown>, cancelTool = false) => {
    if (!knowledgeBaseId) return setNotice("请先在知识库页面创建知识库");
    if (!modelProfileId) return setNotice("请先在配置中心启用一个 Chat 回答模型");
    if ((!content.trim() && !toolInputs && !cancelTool) || sending) return;
    const version = ++requestVersion.current;
    setSending(true);
    try {
      const result = await api<ChatResponse>("/api/chat/messages", {
        method: "POST",
        body: JSON.stringify({ knowledgeBaseId, modelProfileId, sessionId, content: cancelTool ? "取消工具查询" : toolInputs ? "已补充查询参数" : content, toolInputs, cancelTool })
      });
      if (version !== requestVersion.current) return;
      setSessionId(result.session.id);
      setMessages((current) => [...current, result.user_message, result.assistant_message]);
      setContent("");
      await refreshAfterChatSuccess(loadNavigation, (message) => {
        if (version === requestVersion.current) setNotice(message);
      });
    } catch (error) {
      if (version !== requestVersion.current) return;
      setNotice(error instanceof Error ? error.message : "模型回复失败");
    } finally {
      if (version === requestVersion.current) setSending(false);
    }
  };

  const removeSession = async (session: ChatSession) => {
    if (!window.confirm(`删除对话：${session.title}？`)) return;
    try {
      await api(`/api/chat/sessions/${session.id}`, { method: "DELETE" });
      if (session.id === sessionId) newChat();
      await loadNavigation();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "对话删除失败");
    }
  };

  return (
    <div className="chat-layout">
      <section className="panel chat-sidebar">
        <div className="chat-session-head">
          <div><strong>对话历史</strong><span>{visibleSessions.length} 个</span></div>
          <button className="icon-button" onClick={newChat} title="新对话"><MessageSquarePlus size={16} /></button>
        </div>
        <div className="chat-session-list">
          {visibleSessions.map((session) => (
            <div className={session.id === sessionId ? "chat-session active" : "chat-session"} key={session.id}>
              <button onClick={() => openSession(session)}><strong>{session.title}</strong><span>{session.knowledge_base_name} · {session.message_count || 0}条</span></button>
              {!readOnly ? <button className="icon-button" onClick={() => removeSession(session)} title="删除对话"><Trash2 size={14} /></button> : null}
            </div>
          ))}
          {!visibleSessions.length ? <div className="chat-session-empty">这个知识库还没有对话</div> : null}
        </div>
      </section>

      <section className="panel chat-panel">
        <div className="chat-toolbar">
          <div className="chat-toolbar-selects">
            <label className="chat-select-control">
              <span>知识库</span>
              <select value={knowledgeBaseId} onChange={(event) => { setKnowledgeBaseId(event.target.value); newChat(); }}>
                {bases.map((item) => <option value={item.id} key={item.id}>{item.name}（{item.ready_count}篇）</option>)}
              </select>
            </label>
            <label className="chat-select-control">
              <span>回答模型</span>
              <select value={modelProfileId} onChange={(event) => setModelProfileId(event.target.value)}>
                {models.length ? models.map((item) => (
                  <option value={item.id} key={item.id}>{item.name}</option>
                )) : <option value="">{readOnly ? "演示模型尚未配置" : "请先配置 Chat 模型"}</option>}
              </select>
            </label>
          </div>
          <button className="button secondary" onClick={newChat}><MessageSquarePlus size={15} />新对话</button>
        </div>
        <div className="chat-context-line">
          <strong>{selectedBase?.name || "知识库对话"}</strong>
          <span>Embedding召回 → Rerank精排 → {selectedModel?.model || "大模型"}</span>
        </div>
        <div className="chat-messages">
          {messages.map((message) => (
            <article className={`chat-message ${message.role}`} key={message.id}>
              <div className="chat-avatar">{message.role === "user" ? "我" : "AI"}</div>
              <div className="chat-message-body">
                <div className="chat-bubble"><ChatContent content={message.content} messageId={message.id} /></div>
                {message === messages[messages.length - 1] ? message.sources?.filter((source) => source.status === "input_required" && source.input_fields).map((source, index) => <ToolInputForm key={index} fields={source.input_fields!} disabled={sending} onSubmit={(values) => void send(values)} onCancel={() => void send(undefined, true)} />) : null}
                {message.role === "assistant" && message.model_profile_name ? (
                  <div className="chat-message-meta">由 {message.model_profile_name} · {message.model_name || "Chat 模型"} 回答</div>
                ) : null}
                {message.sources?.length ? (
                  <div className="chat-sources">
                    <strong><BookOpen size={14} />引用来源</strong>
                    {message.sources.map((source, index) => (
                      <details key={`${message.id}-${index}`} id={`source-${message.id}-${index + 1}`}>
                        <summary>
                          [{index + 1}] {source.filename}
                          {source.source_type === "mcp" ? " · 业务工具" : source.filename.toLowerCase().endsWith(".pdf") ? ` · 第${source.page}页` : " · 文本片段"}
                        </summary>
                        <p>{source.text}</p>
                      </details>
                    ))}
                  </div>
                ) : null}
              </div>
            </article>
          ))}
          {!messages.length ? <div className="empty-line">选择知识库后开始提问，回答会显示引用来源</div> : null}
          <div ref={messagesEndRef} />
        </div>
        <div className="chat-composer">
          <div className="chat-input-wrapper">
            <textarea maxLength={8000} value={content} onChange={(event) => setContent(event.target.value)} placeholder="基于当前知识库提问（Shift + Enter 换行）……" onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void send(); } }} />
            <button className="chat-send-button" title="发送" onClick={() => void send()} disabled={sending || !content.trim() || !modelProfileId}>{sending ? <Loader2 className="spin" size={16} /> : <Send size={16} />}</button>
          </div>
        </div>
      </section>
    </div>
  );
}
