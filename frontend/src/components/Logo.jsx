import React from "react";

// Agentic Analyst mark. Renders the shared /logo.svg asset (served from
// public/) so the component, favicon and exported logo stay a single source of
// truth. Scales cleanly from favicon to hero size.
export default function Logo({ size = 34, className = "" }) {
  return (
    <img
      src="/logo.svg"
      width={size}
      height={size}
      className={className}
      alt="Agentic Analyst"
      draggable={false}
    />
  );
}
