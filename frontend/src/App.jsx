import React from "react";
import { useAuth } from "./auth.jsx";
import LoginPage from "./components/LoginPage.jsx";
import AppShell from "./components/AppShell.jsx";

export default function App() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="spin-wrap">
        <span className="spinner" />
      </div>
    );
  }

  return user ? <AppShell /> : <LoginPage />;
}
