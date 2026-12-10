import React from "react";

export default function ResultTable({ columns, rows, truncated }) {
  return (
    <div className="result">
      <div className="result-scroll">
        <table>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{cell === null ? <span className="null">NULL</span> : String(cell)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="result-meta">
        {rows.length} row{rows.length === 1 ? "" : "s"}
        {truncated && " (truncated)"}
      </div>
    </div>
  );
}
