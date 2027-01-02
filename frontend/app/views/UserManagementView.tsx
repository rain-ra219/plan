"use client";

import {
  Check,
  ChevronDown,
  KeyRound,
  Loader2,
  Pencil,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Trash2,
  UserRound,
  X
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useState } from "react";

import { api } from "../lib/api";

const departments: Record<string,string> = {commerce:"电商",finance:"财务",hr:"人事","":"基础权限"};
type AuthUser = { department: string; id: string; username: string; role: "admin" | "user" };
type ManagedUser = {
  department: string;
  id: string;
  username: string;
  role: "admin" | "user";
  enabled: boolean;
  lastLoginAt?: string | null;
  createdAt: string;
  updatedAt: string;
  knowledgeBaseIds: string[];
};
type ChatOption = { id: string; name: string; model?: string; purpose?: string };
type PublicChatSettings = {
  modelProfileId: string;
  knowledgeBases: ChatOption[];
  models: ChatOption[];
};
type UserForm = { department: string; id: string; username: string; password: string; role: "admin" | "user"; enabled: boolean; knowledgeBaseIds: string[] };

const emptyForm: UserForm = { department: "", id: "", username: "", password: "", role: "user", enabled: true, knowledgeBaseIds: [] };

function formatDate(value?: string | null): string {
  if (!value) return "尚未登录";
  return new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

export function UserManagementView() {
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const isHR = currentUser?.department === "hr";
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [settings, setSettings] = useState<PublicChatSettings | null>(null);
  const [search, setSearch] = useState("");
  const [form, setForm] = useState<UserForm | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [notice, setNotice] = useState("");

  const filteredUsers = useMemo(() => {
    const keyword = search.trim().toLowerCase();
    return keyword ? users.filter((item) => `${item.username} ${item.role} ${departments[item.department]}`.toLowerCase().includes(keyword)) : users;
  }, [search, users]);

  const load = async () => {
    const me = await api<AuthUser>("/api/auth/me");
    if (me.role !== "admin" && me.department !== "hr") {
      window.location.replace("/admin");
      return;
    }
    const [userRows, chatSettings] = await Promise.all([
      api<ManagedUser[]>("/api/admin/users"),
      me.role === "admin" ? api<PublicChatSettings>("/api/admin/public-chat-settings") : null
    ]);
    setCurrentUser(me);
    setUsers(userRows);
    setSettings(chatSettings);
  };

  useEffect(() => {
    load().catch((error) => setNotice(error instanceof Error ? error.message : "加载失败")).finally(() => setLoading(false));
  }, []);

  const openEdit = (user: ManagedUser) => {
    setForm({ department:user.department, id: user.id, username: user.username, password: "", role: user.role, enabled: user.enabled, knowledgeBaseIds: user.knowledgeBaseIds });
  };

  const knowledgeBaseNames = (user: ManagedUser): string => {
    if (user.role === "admin") return "后台全部可用";
    const names = settings?.knowledgeBases
      .filter((item) => user.knowledgeBaseIds.includes(item.id))
      .map((item) => item.name) || [];
    return names.length ? names.join("、") : "未分配";
  };

  const saveUser = async (event: FormEvent) => {
    event.preventDefault();
    if (!form || saving) return;
    setSaving(true);
    setNotice("");
    try {
      const body = JSON.stringify({
        username: form.username,
        password: form.password || (form.id ? undefined : ""),
        department:form.department,
        role: form.role,
        enabled: form.enabled,
        knowledgeBaseIds: isHR ? undefined : form.role === "user" ? form.knowledgeBaseIds : []
      });
      await api(form.id ? `/api/admin/users/${form.id}` : "/api/admin/users", {
        method: form.id ? "PUT" : "POST",
        body
      });
      setForm(null);
      await load();
      setNotice(form.id ? "用户信息已更新" : "用户已创建");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "保存失败");
    } finally {
      setSaving(false);
    }
  };

  const toggleUser = async (user: ManagedUser) => {
    try {
      await api(`/api/admin/users/${user.id}`, { method: "PUT", body: JSON.stringify({ enabled: !user.enabled }) });
      await load();
      setNotice(user.enabled ? "账号已停用" : "账号已启用");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "操作失败");
    }
  };

  const removeUser = async (user: ManagedUser) => {
    if (!window.confirm(`确定删除用户“${user.username}”吗？其历史对话也将被删除。`)) return;
    try {
      await api(`/api/admin/users/${user.id}`, { method: "DELETE" });
      await load();
      setNotice("用户已删除");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "删除失败");
    }
  };

  const saveSettings = async () => {
    if (!settings || settingsSaving) return;
    setSettingsSaving(true);
    try {
      const result = await api<PublicChatSettings>("/api/admin/public-chat-settings", {
        method: "PUT",
        body: JSON.stringify({ modelProfileId: settings.modelProfileId })
      });
      setSettings(result);
      setNotice("用户端回答模型已保存");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "配置保存失败");
    } finally {
      setSettingsSaving(false);
    }
  };

  return (
    <>
      <section className="admin-users-main embedded">
        <header className="admin-page-header">
          <div><h1>用户与访问权限</h1><p>{isHR ? "管理员工账号、工具权限组及登录状态。更换权限组会清除原知识库授权。" : "新账号默认加入权限组对应的部门。后续调岗请前往组织管理，修改权限组仅影响工具和知识库。"}</p></div>
          <button className="button primary" onClick={() => setForm(emptyForm)}><Plus size={16} />新建用户</button>
        </header>

        {notice ? <div className="admin-inline-notice"><span>{notice}</span><button onClick={() => setNotice("")}><X size={14} /></button></div> : null}

        {currentUser?.role === "admin" && <details className="admin-settings-card fold-form"><summary>员工回答模型 · {settings?.models.find(m=>m.id===settings.modelProfileId)?.name||"未选择"}</summary>
          <div className="settings-card-title"><span><Settings2 size={18} /></span><div><h2>用户端回答模型</h2><p>员工不会看到或选择模型，系统统一使用以下限额模型。</p></div></div>
          <div className="settings-fields">
            <label><span>回答模型（建议使用限额 Key）</span><div className="select-wrap"><select value={settings?.modelProfileId || ""} onChange={(event) => setSettings((current) => current ? { ...current, modelProfileId: event.target.value } : current)}><option value="">请选择模型</option>{settings?.models.map((item) => <option key={item.id} value={item.id}>{item.name} · {item.model}</option>)}</select><ChevronDown size={15} /></div></label>
            <button className="button secondary" onClick={saveSettings} disabled={settingsSaving || !settings?.modelProfileId}>{settingsSaving ? <Loader2 className="spin" size={15} /> : <Check size={15} />}保存模型</button>
          </div>
        </details>}

        <section className="users-table-card">
          <div className="users-table-toolbar">
            <div><h2>账号列表</h2><span>共 {users.length} 个账号</span></div>
            <label><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜索用户名或角色" /></label>
          </div>
          <div className="users-table-wrap">
            <table className="users-table">
              <thead><tr><th>用户</th><th>工具权限组 / 角色</th>{!isHR && <th>可访问知识库</th>}<th>状态</th><th>最近登录</th><th>创建时间</th><th>操作</th></tr></thead>
              <tbody>
                {filteredUsers.map((user) => (
                  <tr key={user.id}>
                    <td><div className="table-user"><span>{user.username.slice(0, 1).toUpperCase()}</span><div><strong>{user.username}</strong><small>{user.id === currentUser?.id ? "当前账号" : user.id}</small></div></div></td>
                    <td><span className={`role-badge ${user.role}`}>{user.role === "admin" ? <ShieldCheck size={13} /> : <UserRound size={13} />}{user.role === "admin" ? "管理员" : departments[user.department]}</span></td>
                    {!isHR && <td><span className={user.role === "user" && !user.knowledgeBaseIds.length ? "knowledge-access-summary empty" : "knowledge-access-summary"} title={knowledgeBaseNames(user)}>{knowledgeBaseNames(user)}</span></td>}
                    <td><button className={user.enabled ? "status-toggle on" : "status-toggle"} onClick={() => toggleUser(user)} disabled={user.id === currentUser?.id}><i /><span>{user.enabled ? "已启用" : "已停用"}</span></button></td>
                    <td>{formatDate(user.lastLoginAt)}</td>
                    <td>{formatDate(user.createdAt)}</td>
                    <td><div className="table-actions"><button disabled={isHR && currentUser?.id === user.id} onClick={() => openEdit(user)} title="编辑"><Pencil size={15} /></button><button className="danger" onClick={() => removeUser(user)} disabled={user.id === currentUser?.id} title="删除"><Trash2 size={15} /></button></div></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {loading ? <div className="table-loading"><Loader2 className="spin" size={18} />加载用户</div> : null}
            {!loading && !filteredUsers.length ? <div className="table-loading">没有匹配的用户</div> : null}
          </div>
        </section>
      </section>

      {form ? (
        <div className="modal-backdrop" onMouseDown={() => setForm(null)}>
          <form className="user-modal" onSubmit={saveUser} onMouseDown={(event) => event.stopPropagation()}>
            <header><div><span><KeyRound size={18} /></span><div><h2>{form.id ? "编辑用户" : "创建用户"}</h2><p>{form.id ? "修改账号信息，密码留空表示不重置。" : "创建后即可使用该账号登录知识问答端。"}</p></div></div><button type="button" onClick={() => setForm(null)}><X size={17} /></button></header>
            <label><span>用户名</span><input value={form.username} onChange={(event) => setForm({ ...form, username: event.target.value })} placeholder="2–40 个字符" autoComplete="off" autoFocus /></label>
            <label><span>{form.id ? "重置密码（可选）" : "初始密码"}</span><input value={form.password} onChange={(event) => setForm({ ...form, password: event.target.value })} type="password" placeholder="至少 8 个字符" autoComplete="new-password" /></label>
            {form.role === "user" && <label><span>工具权限组</span>
              <select required={isHR} value={form.department} onChange={event => setForm({...form,department:event.target.value,knowledgeBaseIds:[]})}>
                <option value="" disabled={isHR}>{isHR?"请选择工具权限组":"基础权限"}</option>
                {Object.entries(departments).filter(([id])=>id).map(([id,label]) => <option key={id} value={id}>{label}</option>)}
              </select>
            </label>}
            {form.role === "user" && !isHR ? (
              <fieldset className="knowledge-access-field">
                <legend>可阅读知识库</legend>
                <p>员工登录后自动检索已授权知识库，不会看到选择入口。</p>
                <div className="knowledge-access-options">
                  {settings?.knowledgeBases.map((item) => {
                    const checked = form.knowledgeBaseIds.includes(item.id);
                    return (
                      <label key={item.id} className={checked ? "selected" : ""}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => setForm({
                            ...form,
                            knowledgeBaseIds: checked
                              ? form.knowledgeBaseIds.filter((id) => id !== item.id)
                              : [...form.knowledgeBaseIds, item.id]
                          })}
                        />
                        <span>{item.name}</span>
                      </label>
                    );
                  })}
                  {!settings?.knowledgeBases.length ? <span className="knowledge-access-empty">尚未创建知识库</span> : null}
                </div>
              </fieldset>
            ) : null}
            {form.id ? <label className="enabled-check"><input type="checkbox" checked={form.enabled} onChange={(event) => setForm({ ...form, enabled: event.target.checked })} /><span>启用此账号</span></label> : null}
            <footer><button className="button secondary" type="button" onClick={() => setForm(null)}>取消</button><button className="button primary" type="submit" disabled={saving || !form.username.trim() || (!form.id && form.password.length < 8)}>{saving ? <Loader2 className="spin" size={15} /> : <Check size={15} />}{form.id ? "保存修改" : "创建用户"}</button></footer>
          </form>
        </div>
      ) : null}
    </>
  );
}
