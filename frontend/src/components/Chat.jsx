import React, { useState, useRef, useEffect, useCallback } from "react";
import {
  ArrowUp,
  Activity,
  Gauge,
  LineChart,
  PieChart,
  Radar,
  Trophy,
} from "lucide-react";
import { api } from "../api.js";
import Message from "./Message.jsx";
import Logo from "./Logo.jsx";

const CARDS = [
  { Icon: PieChart, title: "Product mix", desc: "Share of products in each category - pie / donut.",
    q: "How many products are there in each category?" },
  { Icon: LineChart, title: "Orders trend", desc: "Orders placed each month - line chart.",
    q: "How many orders were placed in each month?" },
  { Icon: Radar, title: "Department radar", desc: "Headcount, average salary and project budget per department.",
    q: "For each department, show the number of employees, average salary and total project budget." },
  { Icon: Trophy, title: "Top products", desc: "Revenue by product - ranked bars / pie-of-pie.",
    q: "What is the total revenue for each product?" },
  { Icon: Gauge, title: "Salary KPI", desc: "A single headline number - gauge.",
    q: "What is the average employee salary?" },
  { Icon: Activity, title: "Project teams", desc: "Which employees work on each project, and their role.",
    q: "Which employees are working on each project, and what is their role?" },
];

function toDisplay(messages) {
  return messages.map((m) =>
    m.role === "user"
      ? { role: "user", text: m.content }
      : {
          role: "assistant",
          result: m.result || { status: "answered", answer: m.content, rows: [], columns: [] },
        }
  );
}

export default function Chat({ chatId, datasourceId, userName, onEnsureChat, onChanged }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const endRef = useRef(null);
  // When we create a chat on first send, skip the reload its id-change triggers
  // so the optimistic user/assistant messages aren't wiped by the empty server state.
  const skipNextLoad = useRef(false);

  useEffect(() => {
    let active = true;
    (async () => {
      if (skipNextLoad.current) {
        skipNextLoad.current = false;
        return;
      }
      if (!chatId) {
        setMessages([]);
        return;
      }
      try {
        const chat = await api.getChat(chatId);
        if (active) setMessages(toDisplay(chat.messages || []));
      } catch {
        if (active) setMessages([]);
      }
    })();
    return () => {
      active = false;
    };
  }, [chatId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  const send = useCallback(
    async (text) => {
      const question = (text ?? input).trim();
      if (!question || loading) return;
      setInput("");
      setMessages((m) => [...m, { role: "user", text: question }]);
      setLoading(true);
      try {
        let id = chatId;
        if (!id) {
          skipNextLoad.current = true;
          id = await onEnsureChat();
        }
        const res = await api.sendMessage(id, question);
        setMessages((m) => [...m, { role: "assistant", result: res.result }]);
        onChanged?.();
      } catch (e) {
        setMessages((m) => [
          ...m,
          { role: "assistant", result: { status: "error", answer: "Request failed: " + e.message, rows: [], columns: [] } },
        ]);
      } finally {
        setLoading(false);
      }
    },
    [input, loading, chatId, onEnsureChat, onChanged]
  );

  const empty = messages.length === 0;

  return (
    <div className="chat">
      <div className="messages">
        {empty && !loading && (
          <div className="welcome">
            <Logo size={88} className="logo-hero" />
            <h2>Welcome, {userName || "there"}</h2>
            <p className="sub">
              Ask a question about your data and let the agent take over. It picks the right
              tables, writes SQL, runs it, and explains the result.
            </p>
            <div className="cards">
              {CARDS.map(({ Icon, title, desc, q }) => (
                <button key={title} className="card-action" onClick={() => send(q)}>
                  <span className="ca-ico"><Icon size={18} strokeWidth={2} /></span>
                  <span className="ca-title">{title}</span>
                  <span className="ca-desc">{desc}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m, i) =>
          m.role === "user" ? (
            <div key={i} className="msg user">
              <div className="bubble">{m.text}</div>
            </div>
          ) : (
            <Message key={i} result={m.result} />
          )
        )}

        {loading && (
          <div className="msg assistant">
            <div className="bubble thinking">
              <span className="spinner" /> Thinking…
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <div className="field">
          <input
            value={input}
            disabled={loading}
            placeholder="Write your message…"
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="send" disabled={loading || !input.trim()} title="Send">
            <ArrowUp size={18} strokeWidth={2.4} />
          </button>
        </div>
      </form>
    </div>
  );
}
