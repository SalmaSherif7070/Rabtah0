// API helper. All requests go through the Vite proxy to the FastAPI backend and
// carry the JWT bearer token when logged in.

let _token = localStorage.getItem("token") || "";
export const setToken = (t) => {
  _token = t || "";
};

function authHeaders(extra = {}) {
  const h = { ...extra };
  if (_token) h.Authorization = `Bearer ${_token}`;
  return h;
}

async function handle(r) {
  if (r.status === 204) return null;
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    throw new Error(body.detail || body.message || `Request failed (${r.status})`);
  }
  return body;
}

const get = (url) => fetch(url, { headers: authHeaders() }).then(handle);
const post = (url, data) =>
  fetch(url, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(data ?? {}),
  }).then(handle);
const del = (url) => fetch(url, { method: "DELETE", headers: authHeaders() }).then(handle);

export const api = {
  // --- Auth ---
  login: (email, password) => {
    const form = new URLSearchParams();
    form.append("username", email);
    form.append("password", password);
    return fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: form,
    }).then(handle);
  },
  me: () => get("/api/auth/me"),

  // --- Status / data ---
  health: () => get("/api/health"),
  status: (dsId) => get(`/api/status${dsId ? `?datasource_id=${dsId}` : ""}`),
  tables: (dsId) => get(`/api/tables${dsId ? `?datasource_id=${dsId}` : ""}`),
  relationships: (dsId) =>
    get(`/api/relationships${dsId ? `?datasource_id=${dsId}` : ""}`),
  graph: (dsId) => get(`/api/graph${dsId ? `?datasource_id=${dsId}` : ""}`),

  ingestDemo: () => post("/api/ingest/demo"),
  upload: (files) => {
    const form = new FormData();
    for (const f of files) form.append("files", f);
    return fetch("/api/upload", {
      method: "POST",
      headers: authHeaders(),
      body: form,
    }).then(handle);
  },

  // --- Datasources ---
  listDatasources: () => get("/api/datasources"),
  createDatasource: (payload) => post("/api/datasources", payload),
  deleteDatasource: (id) => del(`/api/datasources/${id}`),
  testDatasource: (id) => post(`/api/datasources/${id}/test`),
  ingestDatasource: (id) => post(`/api/datasources/${id}/ingest`),

  // --- Chats ---
  listChats: () => get("/api/chats"),
  createChat: (payload) => post("/api/chats", payload),
  getChat: (id) => get(`/api/chats/${id}`),
  deleteChat: (id) => del(`/api/chats/${id}`),
  sendMessage: (id, question) => post(`/api/chats/${id}/message`, { question }),
};
