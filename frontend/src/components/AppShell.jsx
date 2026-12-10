import React, { useCallback, useEffect, useState } from "react";
import {
  Database,
  LogOut,
  MessageSquare,
  Moon,
  Plus,
  Sun,
  Trash2,
} from "lucide-react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { useTheme } from "../theme.jsx";
import Chat from "./Chat.jsx";
import DatasourceManager from "./DatasourceManager.jsx";
import Logo from "./Logo.jsx";

const DEFAULT_DS = { id: null, name: "Demo CSV", key: "default" };

export default function AppShell() {
  const { user, logout } = useAuth();
  const { theme, toggle } = useTheme();

  const [view, setView] = useState("chat"); // chat | datasources
  const [chats, setChats] = useState([]);
  const [activeChatId, setActiveChatId] = useState(null);
  const [datasources, setDatasources] = useState([]);
  const [activeDs, setActiveDs] = useState(DEFAULT_DS);
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [demoBusy, setDemoBusy] = useState(false);

  const refreshChats = useCallback(async () => {
    try {
      const r = await api.listChats();
      setChats(r.chats || []);
    } catch (e) {
      setError(e.message);
    }
  }, []);

  const refreshDatasources = useCallback(async () => {
    try {
      const r = await api.listDatasources();
      setDatasources(r.datasources || []);
    } catch {
      /* ignore */
    }
  }, []);

  const refreshStatus = useCallback(async (key) => {
    try {
      setStatus(await api.status(key));
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    refreshChats();
    refreshDatasources();
  }, [refreshChats, refreshDatasources]);

  useEffect(() => {
    refreshStatus(activeDs.key);
  }, [activeDs, refreshStatus]);

  const newChat = async () => {
    setActiveChatId(null);
    setView("chat");
  };

  const ensureChat = useCallback(async () => {
    const chat = await api.createChat({
      title: "New chat",
      datasource_id: activeDs.id,
    });
    setActiveChatId(chat.id);
    refreshChats();
    return chat.id;
  }, [activeDs, refreshChats]);

  const openChat = (id) => {
    setActiveChatId(id);
    setView("chat");
  };

  const deleteChat = async (id, e) => {
    e.stopPropagation();
    await api.deleteChat(id);
    if (activeChatId === id) setActiveChatId(null);
    refreshChats();
  };

  const loadDemo = async () => {
    setDemoBusy(true);
    setError("");
    try {
      await api.ingestDemo();
      setActiveDs(DEFAULT_DS);
      await refreshStatus("default");
    } catch (e) {
      setError(e.message);
    } finally {
      setDemoBusy(false);
    }
  };

  const uploadFiles = async (files) => {
    setDemoBusy(true);
    setError("");
    try {
      await api.upload(files);
      setActiveDs(DEFAULT_DS);
      await refreshStatus("default");
    } catch (e) {
      setError(e.message);
    } finally {
      setDemoBusy(false);
    }
  };

  const onDatasourcePicked = (e) => {
    const val = e.target.value;
    if (val === "default") return setActiveDs(DEFAULT_DS);
    const ds = datasources.find((d) => String(d.id) === val);
    if (ds) setActiveDs({ id: ds.id, name: ds.name, key: String(ds.id) });
  };

  const initials = (user?.display_name || user?.email || "?").slice(0, 2).toUpperCase();

  return (
    <div className="shell">
      <aside className="nav">
        <div className="nav-brand">
          <Logo size={34} className="brand-logo" />
          <span className="title">Agentic Analyst</span>
        </div>

        <button className="btn primary new-chat" onClick={newChat}>
          <Plus size={16} strokeWidth={2.4} /> New chat
        </button>

        <button
          className={`nav-item ${view === "datasources" ? "active" : ""}`}
          onClick={() => setView("datasources")}
        >
          <Database size={17} className="ico" /> Datasources
        </button>

        <div className="nav-section">History</div>
        <div className="nav-chats">
          {chats.length === 0 && <p className="muted small" style={{ padding: "4px 10px" }}>No chats yet.</p>}
          {chats.map((c) => (
            <button
              key={c.id}
              className={`chat-row ${activeChatId === c.id && view === "chat" ? "active" : ""}`}
              onClick={() => openChat(c.id)}
            >
              <MessageSquare size={15} className="ico" />
              <span className="chat-title">{c.title}</span>
              <span className="chat-del" onClick={(e) => deleteChat(c.id, e)} title="Delete">
                <Trash2 size={14} />
              </span>
            </button>
          ))}
        </div>

        <div className="nav-footer">
          <button className="nav-item" onClick={toggle}>
            {theme === "dark" ? <Sun size={17} className="ico" /> : <Moon size={17} className="ico" />}
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </button>
          <div className="profile">
            <span className="avatar">{initials}</span>
            <div className="pinfo">
              <div className="pname">{user?.display_name || user?.email}</div>
              <div className="prole">{user?.role}</div>
            </div>
            <button className="logout" onClick={logout} title="Sign out">
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <h1>{view === "datasources" ? "Datasources" : "Chat with AI"}</h1>
          <div className="spacer" />
          <select
            className="ds-chip"
            value={activeDs.key}
            onChange={onDatasourcePicked}
            title="Active datasource"
          >
            <option value="default">Demo CSV</option>
            {datasources.map((d) => (
              <option key={d.id} value={String(d.id)}>
                {d.name} ({d.kind})
              </option>
            ))}
          </select>
          <span className={`ds-chip ${status?.ready ? "" : "off"}`}>
            <span className="dot" /> {status?.ready ? "Data loaded" : "No data"}
          </span>
        </div>

        {error && <div className="banner error">{error}</div>}

        {view === "chat" ? (
          <Chat
            chatId={activeChatId}
            datasourceId={activeDs.key}
            userName={user?.display_name || user?.email?.split("@")[0]}
            onEnsureChat={ensureChat}
            onChanged={refreshChats}
          />
        ) : (
          <DatasourceManager
            demoBusy={demoBusy}
            onLoadDemo={loadDemo}
            onUpload={uploadFiles}
            onIngested={() => {
              refreshDatasources();
            }}
          />
        )}
      </main>
    </div>
  );
}
