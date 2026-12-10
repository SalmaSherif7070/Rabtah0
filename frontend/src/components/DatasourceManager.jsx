import React, { useEffect, useRef, useState } from "react";
import { Database, Plus } from "lucide-react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";

// Fields rendered per datasource kind.
const FIELDS = {
  sqlite: [["path", "Path to .db file", "text"]],
  postgres: [
    ["host", "Host", "text"],
    ["port", "Port", "number"],
    ["database", "Database", "text"],
    ["user", "User", "text"],
    ["password", "Password", "password"],
    ["schema", "Schema (optional)", "text"],
  ],
  mysql: [
    ["host", "Host", "text"],
    ["port", "Port", "number"],
    ["database", "Database", "text"],
    ["user", "User", "text"],
    ["password", "Password", "password"],
  ],
  trino: [
    ["host", "Host", "text"],
    ["port", "Port", "number"],
    ["user", "User", "text"],
    ["catalog", "Catalog", "text"],
    ["schema", "Schema", "text"],
    ["password", "Password (optional)", "password"],
  ],
  clickhouse: [
    ["host", "Host", "text"],
    ["port", "Port", "number"],
    ["database", "Database", "text"],
    ["user", "User", "text"],
    ["password", "Password", "password"],
  ],
};
const KINDS = Object.keys(FIELDS);

export default function DatasourceManager({ onIngested, onLoadDemo, onUpload, demoBusy }) {
  const { user } = useAuth();
  const canEdit = user?.role === "admin" || user?.role === "analyst";
  const [list, setList] = useState([]);
  const [showModal, setShowModal] = useState(false);
  const [busyId, setBusyId] = useState(null);
  const [notice, setNotice] = useState(null);
  const fileRef = useRef(null);

  const refresh = async () => {
    try {
      const r = await api.listDatasources();
      setList(r.datasources || []);
    } catch (e) {
      setNotice({ kind: "err", text: e.message });
    }
  };
  useEffect(() => {
    refresh();
  }, []);

  const act = async (id, fn, okText) => {
    setBusyId(id);
    setNotice(null);
    try {
      const res = await fn();
      setNotice({ kind: "ok", text: okText(res) });
      await refresh();
      return res;
    } catch (e) {
      setNotice({ kind: "err", text: e.message });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="panel">
      <h2>Datasources</h2>
      <p className="lead">Connect the agent to CSVs or a live database.</p>

      {notice && <div className={`notice ${notice.kind}`}>{notice.text}</div>}

      {/* CSV / demo */}
      <div className="ds-card" style={{ marginBottom: 18 }}>
        <div className="ds-head">
          <span className="ds-kind">csv</span>
          <span className="ds-name">Bundled CSV knowledge base</span>
        </div>
        <div className="ds-meta">The default demo dataset (HR + e-commerce) or your own CSV files.</div>
        {canEdit && (
          <div className="row-actions">
            <button className="btn primary sm" disabled={demoBusy} onClick={onLoadDemo}>
              {demoBusy ? "Working…" : "Load demo data"}
            </button>
            <button className="btn sm" disabled={demoBusy} onClick={() => fileRef.current?.click()}>
              Upload CSVs
            </button>
            <input
              ref={fileRef}
              type="file"
              accept=".csv"
              multiple
              hidden
              onChange={(e) => {
                const files = Array.from(e.target.files || []);
                if (files.length) onUpload(files);
                e.target.value = "";
              }}
            />
          </div>
        )}
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
        <Database size={17} className="section-ico" />
        <h2 style={{ fontSize: 15 }}>Database connections</h2>
        <div style={{ flex: 1 }} />
        {canEdit && (
          <button className="btn primary sm with-ico" onClick={() => setShowModal(true)}>
            <Plus size={15} strokeWidth={2.4} /> Add connection
          </button>
        )}
      </div>

      <div className="panel-grid">
        {list.length === 0 && <p className="muted small">No database connections yet.</p>}
        {list.map((ds) => (
          <div key={ds.id} className="ds-card">
            <div className="ds-head">
              <span className="ds-kind">{ds.kind}</span>
              <span className="ds-name">{ds.name}</span>
              <span className={`ds-status ${ds.status}`}>{ds.status}</span>
            </div>
            <div className="ds-meta">
              {ds.config.host && `${ds.config.host}${ds.config.port ? ":" + ds.config.port : ""} · `}
              {ds.config.database ||
                (ds.config.path ? ds.config.path.split(/[\\/]/).pop() : "") ||
                ds.config.catalog ||
                ""}
              {ds.report?.tables && ` · ${Object.keys(ds.report.tables).length} tables`}
            </div>
            {canEdit && (
              <div className="row-actions">
                <button
                  className="btn sm"
                  disabled={busyId === ds.id}
                  onClick={() => act(ds.id, () => api.testDatasource(ds.id), (r) =>
                    r.ok ? "Connection OK." : `Failed: ${r.detail}`
                  )}
                >
                  Test
                </button>
                <button
                  className="btn primary sm"
                  disabled={busyId === ds.id}
                  onClick={async () => {
                    const r = await act(
                      ds.id,
                      () => api.ingestDatasource(ds.id),
                      () => "Ingested & graph built."
                    );
                    if (r) onIngested?.(ds);
                  }}
                >
                  {busyId === ds.id ? "Working…" : "Ingest"}
                </button>
                <button
                  className="btn sm danger"
                  disabled={busyId === ds.id}
                  onClick={() => act(ds.id, () => api.deleteDatasource(ds.id), () => "Deleted.")}
                >
                  Delete
                </button>
              </div>
            )}
          </div>
        ))}
      </div>

      {showModal && (
        <CreateModal
          onClose={() => setShowModal(false)}
          onCreated={async () => {
            setShowModal(false);
            await refresh();
          }}
          setNotice={setNotice}
        />
      )}
    </div>
  );
}

function CreateModal({ onClose, onCreated, setNotice }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState("postgres");
  const [config, setConfig] = useState({});
  const [busy, setBusy] = useState(false);

  const setField = (k, v) => setConfig((c) => ({ ...c, [k]: v }));

  const create = async () => {
    setBusy(true);
    try {
      const cfg = { ...config };
      if (cfg.port) cfg.port = Number(cfg.port);
      await api.createDatasource({ name: name || `${kind} connection`, kind, config: cfg });
      onCreated();
    } catch (e) {
      setNotice({ kind: "err", text: e.message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>Add connection</h3>
        <p className="muted small">Credentials are stored on the server for this datasource.</p>
        <div className="field-group">
          <label>
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="My warehouse" />
          </label>
          <label>
            Type
            <select value={kind} onChange={(e) => { setKind(e.target.value); setConfig({}); }}>
              {KINDS.map((k) => (
                <option key={k} value={k}>{k}</option>
              ))}
            </select>
          </label>
          <div className="grid-2">
            {FIELDS[kind].map(([key, label, type]) => (
              <label key={key} style={key === "path" ? { gridColumn: "1 / -1" } : undefined}>
                {label}
                <input
                  type={type}
                  value={config[key] ?? ""}
                  onChange={(e) => setField(key, e.target.value)}
                />
              </label>
            ))}
          </div>
        </div>
        <div className="modal-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={busy} onClick={create}>
            {busy ? "Creating…" : "Create"}
          </button>
        </div>
      </div>
    </div>
  );
}
