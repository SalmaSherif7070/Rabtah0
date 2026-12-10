import React, { useLayoutEffect, useRef } from "react";
import * as am5 from "@amcharts/amcharts5";
import * as am5xy from "@amcharts/amcharts5/xy";
import * as am5percent from "@amcharts/amcharts5/percent";
import * as am5radar from "@amcharts/amcharts5/radar";
import am5themes_Animated from "@amcharts/amcharts5/themes/Animated";
import { useTheme } from "../theme.jsx";

// Warm terracotta palette derived from the brand logo.
const PALETTE = [0xd97757, 0xc86142, 0xe38b6d, 0xb04e32, 0xe8a87c, 0x9c4a2e, 0xf0b49a, 0x7a3b22];

// Read a CSS custom property as a 0xRRGGBB number for amCharts.
function cssColor(name, fallback) {
  const raw = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  if (!raw) return fallback;
  const m = raw.match(/^#?([0-9a-f]{6})$/i);
  return m ? parseInt(m[1], 16) : fallback;
}

const toNum = (v) => {
  const n = typeof v === "number" ? v : parseFloat(v);
  return Number.isFinite(n) ? n : 0;
};

// Turn columns + rows (list of lists) into an array of row objects.
function toObjects(columns, rows) {
  return rows.map((row) => {
    const o = {};
    columns.forEach((c, i) => (o[c] = row[i]));
    return o;
  });
}

function niceMax(value) {
  if (value <= 0) return 100;
  if (value <= 100 && value >= 1) return 100; // likely a percentage / score
  const mag = Math.pow(10, Math.floor(Math.log10(value)));
  return Math.ceil(value / mag) * mag;
}

/**
 * Renders a chart from a backend chart spec using amCharts 5.
 * spec: { type, category_field, value_fields, title }
 */
export default function Chart({ spec, columns, rows }) {
  const ref = useRef(null);
  const { theme } = useTheme();

  useLayoutEffect(() => {
    if (!ref.current || !spec || spec.type === "none") return;

    const textColor = cssColor("--text", 0xe6e8ee);
    const gridColor = cssColor("--border", 0x2a2f3a);
    const root = am5.Root.new(ref.current);
    root.setThemes([am5themes_Animated.new(root)]);
    root._logo?.dispose();
    root.interfaceColors.set("text", am5.color(textColor));
    root.interfaceColors.set("grid", am5.color(gridColor));

    const data = toObjects(columns, rows);
    const cat = spec.category_field;
    const values = spec.value_fields || [];
    const color = (i) => am5.color(PALETTE[i % PALETTE.length]);

    try {
      if (spec.type === "pie" || spec.type === "donut") {
        buildPie(root, data, cat, values[0], spec.type === "donut");
      } else if (spec.type === "pieofpie") {
        buildPieOfPie(root, data, cat, values[0]);
      } else if (spec.type === "partitionedbar") {
        buildPartitionedBar(root, data, cat, values, color);
      } else if (spec.type === "gauge") {
        buildGauge(root, data, values[0]);
      } else if (spec.type === "radar") {
        buildRadar(root, data, cat, values, color);
      } else if (spec.type === "line") {
        buildXY(root, data, cat, values, color, true);
      } else {
        buildXY(root, data, cat, values, color, false);
      }
    } catch (e) {
      // Charting is best-effort; never crash the message.
      // eslint-disable-next-line no-console
      console.error("Chart render failed", e);
    }

    return () => root.dispose();
  }, [spec, columns, rows, theme]);

  if (!spec || spec.type === "none") return null;

  return (
    <div className="chart">
      {spec.title && <div className="chart-title">{spec.title}</div>}
      <div className="chart-canvas" ref={ref} />
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Builders
// --------------------------------------------------------------------------- //
function buildXY(root, data, cat, values, color, isLine) {
  const chart = root.container.children.push(
    am5xy.XYChart.new(root, { panX: false, panY: false, layout: root.verticalLayout })
  );

  const categoryField = cat || "__idx";
  if (!cat) data = data.map((d, i) => ({ ...d, __idx: String(i + 1) }));

  const xRenderer = am5xy.AxisRendererX.new(root, { minGridDistance: 20 });
  xRenderer.labels.template.setAll({
    rotation: -45,
    centerY: am5.p50,
    centerX: am5.p100,
    paddingRight: 8,
    fontSize: 11,
  });
  const xAxis = chart.xAxes.push(
    am5xy.CategoryAxis.new(root, { categoryField, renderer: xRenderer })
  );
  xAxis.data.setAll(data);

  const yAxis = chart.yAxes.push(
    am5xy.ValueAxis.new(root, { renderer: am5xy.AxisRendererY.new(root, {}) })
  );

  values.forEach((field, i) => {
    const SeriesType = isLine ? am5xy.LineSeries : am5xy.ColumnSeries;
    const series = chart.series.push(
      SeriesType.new(root, {
        name: field,
        xAxis,
        yAxis,
        valueYField: field,
        categoryXField: categoryField,
        tooltip: am5.Tooltip.new(root, { labelText: "{name}: {valueY}" }),
      })
    );
    series.set("fill", color(i));
    series.set("stroke", color(i));
    if (isLine) {
      series.strokes.template.setAll({ strokeWidth: 2 });
      series.bullets.push(() =>
        am5.Bullet.new(root, {
          sprite: am5.Circle.new(root, { radius: 3, fill: color(i) }),
        })
      );
    } else {
      series.columns.template.setAll({ cornerRadiusTL: 3, cornerRadiusTR: 3, width: am5.percent(80) });
    }
    series.data.setAll(data);
    series.appear(800);
  });

  if (values.length > 1) {
    const legend = chart.children.push(am5.Legend.new(root, { centerX: am5.p50, x: am5.p50 }));
    legend.data.setAll(chart.series.values);
  }
  chart.set("cursor", am5xy.XYCursor.new(root, {}));
  chart.appear(800, 100);
}

function buildPie(root, data, cat, valueField, donut) {
  const chart = root.container.children.push(
    am5percent.PieChart.new(root, {
      layout: root.verticalLayout,
      innerRadius: donut ? am5.percent(50) : 0,
    })
  );

  const series = chart.series.push(
    am5percent.PieSeries.new(root, {
      categoryField: cat,
      valueField,
      alignLabels: false,
    })
  );
  series.labels.template.setAll({ text: "{category}", fontSize: 11, fill: am5.color(cssColor("--text", 0xe6e8ee)) });
  series.ticks.template.setAll({ stroke: am5.color(cssColor("--border", 0x2a2f3a)) });
  series.slices.template.setAll({ stroke: am5.color(cssColor("--surface", 0x171a21)), strokeWidth: 1 });

  if (donut) {
    // Pronounced radial gradient for the donut look (darker rim, lighter inner).
    series.slices.template.set(
      "fillGradient",
      am5.RadialGradient.new(root, { stops: [{ brighten: -0.75 }, { brighten: 0.35 }] })
    );
    series.slices.template.setAll({ strokeWidth: 2 });
  }
  series.get("colors").set("colors", PALETTE.map((c) => am5.color(c)));
  series.data.setAll(data);
  series.appear(800, 100);

  const legend = chart.children.push(
    am5.Legend.new(root, { centerX: am5.p50, x: am5.p50, marginTop: 10 })
  );
  legend.labels.template.setAll({ fontSize: 11 });
  legend.data.setAll(series.dataItems);
}

function buildRadar(root, data, cat, values, color) {
  // Axes = the numeric metrics; one polygon per category row.
  const metricData = values.map((field) => {
    const point = { metric: field };
    data.forEach((row) => {
      point[String(row[cat])] = toNum(row[field]);
    });
    return point;
  });
  const seriesNames = data.map((row) => String(row[cat]));

  const chart = root.container.children.push(
    am5radar.RadarChart.new(root, {
      panX: false,
      panY: false,
      layout: root.verticalLayout,
    })
  );

  const xAxis = chart.xAxes.push(
    am5xy.CategoryAxis.new(root, {
      categoryField: "metric",
      renderer: am5radar.AxisRendererCircular.new(root, {}),
    })
  );
  xAxis.get("renderer").labels.template.setAll({ fontSize: 11 });
  xAxis.data.setAll(metricData);

  chart.yAxes.push(
    am5xy.ValueAxis.new(root, { renderer: am5radar.AxisRendererRadial.new(root, {}) })
  );

  seriesNames.forEach((name, i) => {
    const series = chart.series.push(
      am5radar.RadarLineSeries.new(root, {
        name,
        categoryXField: "metric",
        valueYField: name,
        xAxis: chart.xAxes.getIndex(0),
        yAxis: chart.yAxes.getIndex(0),
        stroke: color(i),
        fill: color(i),
        tooltip: am5.Tooltip.new(root, { labelText: "{name}, {categoryX}: {valueY}" }),
      })
    );
    series.strokes.template.setAll({ strokeWidth: 2 });
    series.fills.template.setAll({ fillOpacity: 0.15, visible: true });
    series.bullets.push(() =>
      am5.Bullet.new(root, { sprite: am5.Circle.new(root, { radius: 3, fill: color(i) }) })
    );
    series.data.setAll(metricData);
    series.appear(800);
  });

  if (seriesNames.length > 1) {
    const legend = chart.children.push(am5.Legend.new(root, { centerX: am5.p50, x: am5.p50 }));
    legend.data.setAll(chart.series.values);
  }
  chart.appear(800, 100);
}

function buildPartitionedBar(root, data, cat, values, color) {
  const chart = root.container.children.push(
    am5xy.XYChart.new(root, { panX: false, panY: false, layout: root.verticalLayout })
  );

  const categoryField = cat || "__idx";
  if (!cat) data = data.map((d, i) => ({ ...d, __idx: String(i + 1) }));
  // Rank highest value at the top.
  const field = values[0];
  data = [...data].sort((a, b) => toNum(a[field]) - toNum(b[field]));

  const yRenderer = am5xy.AxisRendererY.new(root, { minGridDistance: 16 });
  yRenderer.labels.template.setAll({ fontSize: 11 });
  const yAxis = chart.yAxes.push(
    am5xy.CategoryAxis.new(root, { categoryField, renderer: yRenderer })
  );
  yAxis.data.setAll(data);

  const xAxis = chart.xAxes.push(
    am5xy.ValueAxis.new(root, { renderer: am5xy.AxisRendererX.new(root, {}) })
  );

  const series = chart.series.push(
    am5xy.ColumnSeries.new(root, {
      name: field,
      xAxis,
      yAxis,
      valueXField: field,
      categoryYField: categoryField,
      tooltip: am5.Tooltip.new(root, { labelText: "{categoryY}: {valueX}" }),
    })
  );
  series.columns.template.setAll({
    cornerRadiusTR: 4,
    cornerRadiusBR: 4,
    height: am5.percent(72),
    strokeOpacity: 0,
  });
  // Distinct color per partition (bar).
  series.columns.template.adapters.add("fill", (fill, target) => {
    const i = series.dataItems.indexOf(target.dataItem);
    return color(i < 0 ? 0 : i);
  });
  series.data.setAll(data);
  series.appear(800);
  chart.set("cursor", am5xy.XYCursor.new(root, { behavior: "none" }));
  chart.appear(800, 100);
}

// Interactive "pie of a pie" following the official amCharts 5 demo:
// https://www.amcharts.com/demos/pie-of-a-pie/
// A main pie is linked to a smaller sub-pie by dashed connector lines; clicking
// a slice rotates the main pie to face the sub-pie and breaks that slice out.
// Our flat data has no hierarchy, so the long tail is grouped into an "Others"
// slice whose members populate the sub-pie (pre-selected on load).
function buildPieOfPie(root, data, cat, valueField) {
  const stroke = am5.color(cssColor("--surface", 0x171a21));
  const text = am5.color(cssColor("--text", 0xe6e8ee));
  const colors = PALETTE.map((c) => am5.color(c));

  const sorted = [...data].sort((a, b) => toNum(b[valueField]) - toNum(a[valueField]));
  const TOP = 5;
  const main = sorted.slice(0, TOP);
  const others = sorted.slice(TOP);
  const othersTotal = others.reduce((s, r) => s + toNum(r[valueField]), 0);

  // Each main slice carries a subData breakdown; "Others" holds the long tail.
  const mainData = main.map((r) => ({
    category: String(r[cat]),
    value: toNum(r[valueField]),
    subData: [{ category: String(r[cat]), value: toNum(r[valueField]) }],
  }));
  if (others.length) {
    mainData.push({
      category: "Others",
      value: othersTotal,
      subData: others.map((r) => ({ category: String(r[cat]), value: toNum(r[valueField]) })),
    });
  }
  // Size of the fixed sub-pie data pool: the largest breakdown among the slices.
  const maxSub = mainData.reduce((m, d) => Math.max(m, d.subData.length), 1);

  // Vertical wrapper: the two pies (+ connector lines) on top, a legend below.
  // Labels are hidden on the slices (they overlap badly at this size); the
  // legend carries the category names instead.
  const wrapper = root.container.children.push(
    am5.Container.new(root, { width: am5.p100, height: am5.p100, layout: root.verticalLayout })
  );
  const container = wrapper.children.push(
    am5.Container.new(root, { width: am5.p100, height: am5.percent(80), layout: root.horizontalLayout })
  );

  // --- Main pie ---
  const chart = container.children.push(
    am5percent.PieChart.new(root, { tooltip: am5.Tooltip.new(root, {}) })
  );
  const series = chart.series.push(
    am5percent.PieSeries.new(root, { valueField: "value", categoryField: "category", alignLabels: false })
  );
  series.labels.template.set("forceHidden", true);   // avoid overlapping slice labels
  series.ticks.template.set("forceHidden", true);
  series.slices.template.setAll({
    stroke,
    strokeWidth: 1,
    toggleKey: "none",
    cursorOverStyle: "pointer",  // signal the slices are clickable
    tooltipText: "{category}: {value} ({valuePercentTotal.formatNumber('0.0')}%)",
  });
  series.get("colors").set("colors", colors);
  series.slices.template.events.on("click", (e) => selectSlice(e.target));

  // --- Sub pie ---
  const subChart = container.children.push(
    am5percent.PieChart.new(root, { radius: am5.percent(50), tooltip: am5.Tooltip.new(root, {}) })
  );
  const subSeries = subChart.series.push(
    am5percent.PieSeries.new(root, { valueField: "value", categoryField: "category", alignLabels: false })
  );
  subSeries.labels.template.set("forceHidden", true);
  subSeries.ticks.template.set("forceHidden", true);
  subSeries.slices.template.setAll({
    stroke,
    strokeWidth: 1,
    toggleKey: "none",
    tooltipText: "{category}: {value} ({valuePercentTotal.formatNumber('0.0')}%)",
  });
  subSeries.get("colors").set("colors", colors);
  // Pre-seed a fixed pool of placeholder items; selectSlice updates them in
  // place (show/hide + setIndex). This is what makes amCharts' connector lines
  // and the slice animation render reliably (per the official pie-of-a-pie demo).
  subSeries.data.setAll(Array.from({ length: maxSub }, () => ({ category: "", value: 0 })));

  // --- Dashed connector lines ---
  const line0 = container.children.push(
    am5.Line.new(root, { position: "absolute", stroke: text, strokeDasharray: [2, 2] })
  );
  const line1 = container.children.push(
    am5.Line.new(root, { position: "absolute", stroke: text, strokeDasharray: [2, 2] })
  );

  let selectedSlice;

  function updateLines() {
    if (!selectedSlice) return;
    const startAngle = selectedSlice.get("startAngle");
    const arc = selectedSlice.get("arc");
    const radius = selectedSlice.get("radius");
    const x00 = radius * am5.math.cos(startAngle);
    const y00 = radius * am5.math.sin(startAngle);
    const x10 = radius * am5.math.cos(startAngle + arc);
    const y10 = radius * am5.math.sin(startAngle + arc);

    const first = subSeries.slices.getIndex(0);
    const subRadius = first ? first.get("radius") : 0;

    line0.set("points", [series.toGlobal({ x: x00, y: y00 }), subSeries.toGlobal({ x: 0, y: -subRadius })]);
    line1.set("points", [series.toGlobal({ x: x10, y: y10 }), subSeries.toGlobal({ x: 0, y: subRadius })]);
  }

  series.on("startAngle", updateLines);
  container.events.on("boundschanged", () => root.events.once("frameended", updateLines));

  function selectSlice(slice) {
    selectedSlice = slice;
    const ctx = slice.dataItem && slice.dataItem.dataContext;
    if (ctx && ctx.subData) {
      // Update the fixed pool in place: fill from subData, hide the surplus.
      let i = 0;
      subSeries.data.each(() => {
        const obj = ctx.subData[i];
        const di = subSeries.dataItems[i];
        if (obj) {
          if (di && !di.get("visible")) di.show();
          subSeries.data.setIndex(i, obj);
        } else if (di) {
          di.hide();
        }
        i++;
      });
    }

    const middleAngle = slice.get("startAngle") + slice.get("arc") / 2;
    const firstAngle = series.dataItems[0].get("slice").get("startAngle");
    series.animate({ key: "startAngle", to: firstAngle - middleAngle, duration: 1000, easing: am5.ease.out(am5.ease.cubic) });
    series.animate({ key: "endAngle", to: firstAngle - middleAngle + 360, duration: 1000, easing: am5.ease.out(am5.ease.cubic) });
  }

  // --- Legend (display-only) carries the main-pie category names ---
  const legend = wrapper.children.push(
    am5.Legend.new(root, {
      centerX: am5.p50,
      x: am5.p50,
      marginTop: 6,
      height: am5.percent(18),
      layout: root.gridLayout,
      clickTarget: "none",  // display only; interaction happens on the pie slices
    })
  );
  legend.labels.template.setAll({ fill: text, fontSize: 11 });
  legend.valueLabels.template.set("forceHidden", true);

  series.data.setAll(mainData);
  // Pre-select the "Others" slice so the long tail is broken out on load.
  series.events.on("datavalidated", () => {
    legend.data.setAll(series.dataItems);
    const idx = others.length ? mainData.length - 1 : 0;
    const slice = series.slices.getIndex(idx);
    if (slice) selectSlice(slice);
    updateLines();
  });
  series.appear(800, 100);
}

function buildGauge(root, data, valueField) {
  const value = toNum(data[0]?.[valueField]);
  const max = niceMax(value);

  const chart = root.container.children.push(
    am5radar.RadarChart.new(root, {
      panX: false,
      panY: false,
      startAngle: 180,
      endAngle: 360,
    })
  );

  const axisRenderer = am5radar.AxisRendererCircular.new(root, { innerRadius: -40 });
  axisRenderer.grid.template.setAll({ forceHidden: true });
  axisRenderer.ticks.template.setAll({ visible: true, strokeOpacity: 0.4, length: 6 });
  axisRenderer.labels.template.setAll({ fontSize: 10, fill: am5.color(cssColor("--muted", 0x9aa3b2)), radius: 14 });

  const xAxis = chart.xAxes.push(
    am5xy.ValueAxis.new(root, {
      maxDeviation: 0,
      min: 0,
      max,
      strictMinMax: true,
      renderer: axisRenderer,
    })
  );

  // Solid fill from 0 to the value.
  const range = xAxis.createAxisRange(xAxis.makeDataItem({ value: 0, endValue: value }));
  range.get("axisFill").setAll({ visible: true, fill: am5.color(cssColor("--accent", 0x10b981)), fillOpacity: 0.9 });
  range.get("tick").setAll({ visible: false });

  chart.radarContainer.children.push(
    am5.Label.new(root, {
      centerX: am5.p50,
      centerY: am5.p50,
      fill: am5.color(cssColor("--text", 0xe6e8ee)),
      fontSize: 26,
      fontWeight: "600",
      text: value.toLocaleString(),
    })
  );
  chart.radarContainer.children.push(
    am5.Label.new(root, {
      centerX: am5.p50,
      centerY: am5.p50,
      dy: 26,
      fill: am5.color(cssColor("--muted", 0x9aa3b2)),
      fontSize: 12,
      text: valueField,
    })
  );
  chart.appear(800, 100);
}
