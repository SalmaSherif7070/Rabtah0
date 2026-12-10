import React, { useState } from "react";
import ResultTable from "./ResultTable.jsx";
import Chart from "./Chart.jsx";

const STATUS_META = {
  answered: { label: "Answered", cls: "ok" },
  needs_clarification: { label: "Needs clarification", cls: "warn" },
  unanswerable: { label: "Not in dataset", cls: "muted-badge" },
  error: { label: "Error", cls: "err" },
};

const CHART_LABEL = {
  column: "Column",
  partitionedbar: "Bar",
  pie: "Pie",
  donut: "Donut",
  pieofpie: "Pie of pie",
  gauge: "Gauge",
  radar: "Radar",
  line: "Line",
};

export default function Message({ result }) {
  const [showSql, setShowSql] = useState(false);
  const [showTrace, setShowTrace] = useState(false);
  const meta = STATUS_META[result.status] || STATUS_META.error;
  const reached = result?.trace?.retrieved?.reached;

  const hasRows = result.rows?.length > 0;
  // Support multiple charts (result.charts); fall back to the single result.chart.
  const charts = (
    result.charts && result.charts.length ? result.charts : result.chart ? [result.chart] : []
  ).filter((c) => c && c.type !== "none");
  const hasChart = hasRows && charts.length > 0;
  // Default to the chart when one is available, otherwise the table.
  const [view, setView] = useState("chart");
  const [chartIdx, setChartIdx] = useState(0);
  const activeChart = charts[Math.min(chartIdx, charts.length - 1)];

  return (
    <div className="msg assistant">
      <div className="bubble">
        <div className={`status-badge ${meta.cls}`}>{meta.label}</div>
        <div className="answer">{result.answer}</div>

        {hasRows && (
          <>
            {hasChart && (
              <div className="view-toggle">
                <button
                  className={view === "chart" ? "active" : ""}
                  onClick={() => setView("chart")}
                >
                  Chart
                </button>
                <button
                  className={view === "table" ? "active" : ""}
                  onClick={() => setView("table")}
                >
                  Table
                </button>
              </div>
            )}
            {hasChart && view === "chart" ? (
              <>
                {charts.length > 1 && (
                  <div className="chart-types">
                    {charts.map((c, i) => (
                      <button
                        key={`${c.type}-${i}`}
                        className={i === chartIdx ? "active" : ""}
                        onClick={() => setChartIdx(i)}
                        title={c.reason || ""}
                      >
                        {CHART_LABEL[c.type] || c.type}
                      </button>
                    ))}
                  </div>
                )}
                <Chart spec={activeChart} columns={result.columns} rows={result.rows} />
              </>
            ) : (
              <ResultTable columns={result.columns} rows={result.rows} truncated={result.truncated} />
            )}
          </>
        )}

        <div className="msg-tools">
          {result.sql && (
            <button className="link" onClick={() => setShowSql((v) => !v)}>
              {showSql ? "Hide SQL" : "View SQL"}
            </button>
          )}
          {result.trace && Object.keys(result.trace).length > 0 && (
            <button className="link" onClick={() => setShowTrace((v) => !v)}>
              {showTrace ? "Hide reasoning" : "View reasoning"}
            </button>
          )}
        </div>

        {showSql && result.sql && (
          <pre className="sql">
            <code>{result.sql}</code>
          </pre>
        )}

        {showTrace && (
          <div className="trace">
            {result.trace?.selected_tables && (
              <p>
                <b>Selected tables:</b> {result.trace.selected_tables.join(", ") || "none"}
              </p>
            )}
            {reached && (
              <p>
                <b>Graph traversal reached:</b> {reached.join(", ")}
              </p>
            )}
            {result.trace?.attempts?.length > 0 && (
              <p>
                <b>SQL attempts:</b> {result.trace.attempts.length}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
