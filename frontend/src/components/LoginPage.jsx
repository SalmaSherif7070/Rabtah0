import React, { useState } from "react";
import { Moon, Sun } from "lucide-react";
import { useAuth } from "../auth.jsx";
import { useTheme } from "../theme.jsx";
import Logo from "./Logo.jsx";

const SEEDED = [
  { email: "admin@local", role: "admin" },
  { email: "analyst@local", role: "analyst" },
  { email: "viewer@local", role: "viewer" },
];

export default function LoginPage() {
  const { login } = useAuth();
  const { theme, toggle } = useTheme();
  const [email, setEmail] = useState("admin@local");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err.message || "Login failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-wrap">
      <div className="login-card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Logo size={56} className="logo-hero" />
          <button className="icon-btn" onClick={toggle} title="Toggle theme">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </div>
        <h1>Welcome back</h1>
        <p className="sub">Sign in to your agentic data workspace.</p>
        <form onSubmit={submit}>
          <input
            type="email"
            placeholder="Email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoFocus
          />
          <input
            type="password"
            placeholder="Password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {error && <div className="login-err">{error}</div>}
          <button className="btn primary" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <div className="seed-hint">
          Demo accounts (password = role + <code>123</code>, e.g. <code>admin123</code>):
          <div style={{ marginTop: 8, display: "flex", gap: 12, flexWrap: "wrap" }}>
            {SEEDED.map((s) => (
              <span
                key={s.email}
                className="pick"
                onClick={() => {
                  setEmail(s.email);
                  setPassword(`${s.role}123`);
                }}
              >
                {s.role}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
