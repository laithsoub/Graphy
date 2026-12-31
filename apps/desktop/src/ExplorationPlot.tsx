import { useRef, useState } from "react";
import { Download } from "lucide-react";
import { download } from "./bridge";
import type { AnalysisCache } from "./model";

const plots: Record<string, [string, string, string]> = {
  "column.frequency": ["Frequency distribution", "Measurement", "Count"],
  "column.qq": ["Normal Q–Q plot", "Theoretical normal quantile", "Observed"],
  "column.agreement": [
    "Bland–Altman plot",
    "Mean of both methods",
    "Difference (A − B)",
  ],
  "variables.parallel": [
    "Parallel analysis",
    "Principal component",
    "Eigenvalue",
  ],
  "grouped.screen": [
    "Volcano plot",
    "Log₂ fold change (B/A)",
    "−log₁₀ adjusted P",
  ],
  "xy.nonlinear_regression": ["Residual plot", "X", "Observed − fitted"],
  "xy.calculus": ["Moving mean", "X", "Mean Y"],
};
const fmt = (n: number) => String(Number(n.toPrecision(4)));
type Point = { x: number; y: number; label: string; accent?: boolean };
type Curve = { label: string; points: Point[]; color: string; dash?: boolean };
export function ExplorationPlot({
  cache,
  tab,
  operation,
  stale,
}: {
  cache: AnalysisCache;
  tab: string;
  operation: string;
  stale: boolean;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [pick, set] = useState("");
  const [dimension, show] = useState("5");
  const [residualX, setResidualX] = useState("2");
  const residual = operation === "xy.nonlinear_regression";
  if (residual && tab !== "residuals") return null;
  const active = cache.tabs.find((t) => t.id === tab);
  const rows = active?.tables[0]?.rows;
  if (!plots[operation] || !rows?.length) return null;
  const [title, xTitle, yTitle] = plots[operation];
  const calculus = operation === "xy.calculus",
    hist = operation === "column.frequency",
    qq = operation === "column.qq",
    volcano = operation === "grouped.screen";
  const samples = new Map<string, string>();
  if (residual) for (const r of rows) samples.set(String(r[0]), String(r[0]));
  if (calculus || hist || qq)
    for (const r of rows) samples.set(String(r[0]), String(r[1]));
  const id = samples.has(pick) ? pick : samples.keys().next().value;
  const selected = id ? rows.filter((r) => r[0] === id) : rows;
  if (selected.length > 10000)
    return (
      <p>
        Use Copy TSV for the full series. Interactive plots support up to 10,000
        points per sample.
      </p>
    );
  const blue = "#165999",
    red = "#b5351b",
    teal = "#007662";
  let points: Point[] = [];
  const curves: Curve[] = [];
  let axis = yTitle;
  const rowPoints = (a: number, b: number): Point[] =>
    selected.map((r) => ({
      x: Number(r[a]),
      y: Number(r[b]),
      label: String(r[2] ?? ""),
    }));
  if (residual) {
    points = selected.map((r) => ({
      x: Number(r[Number(residualX)]),
      y: Number(r[5]),
      label: "Row " + r[1],
    }));
    curves.push({
      label: "Zero",
      points: [{ x: 0, y: 0, label: "" }],
      color: teal,
      dash: true,
    });
  }
  if (hist)
    points = selected.map((r) => ({
      x: (Number(r[2]) + Number(r[3])) / 2,
      y: Number(r[4]),
      label: fmt(Number(r[2])) + " to " + fmt(Number(r[3])),
    }));
  if (qq) {
    points = rowPoints(2, 3);
    curves.push({
      label: "Fitted normal",
      color: red,
      points: rowPoints(2, 4),
    });
  }
  if (calculus) {
    const idx = Number(dimension);
    if (idx === 5) points = rowPoints(3, 4);
    else axis = idx === 6 ? "dY/dX" : "Integral";
    curves.push({
      label: idx === 5 ? "Moving mean" : axis,
      color: teal,
      points: rowPoints(3, idx),
    });
  }
  if (operation === "variables.parallel") {
    curves.push(
      { label: "Observed", color: blue, points: rowPoints(0, 1) },
      {
        label: "Null 95th percentile",
        color: red,
        points: rowPoints(0, 3),
        dash: true,
      },
    );
    points = rowPoints(0, 1);
  }
  if (operation === "column.agreement") {
    points = selected.map((r) => ({
      x: Number(r[1]),
      y: Number(r[2]),
      label: String(r[0]),
    }));
    for (const idx of [3, 4, 5])
      curves.push({
        label: idx === 3 ? "Bias" : idx === 4 ? "Lower limit" : "Upper limit",
        points: [{ x: 0, y: Number(selected[0][idx]), label: "" }],
        color: idx === 3 ? teal : red,
        dash: idx !== 3,
      });
  }
  if (volcano) {
    points = selected
      .filter((r) => r[6] != null)
      .map((r) => ({
        x: Number(r[6]),
        y: -Math.log10(Math.max(Number(r[8]), 1e-300)),
        accent: r[9] === true,
        label: String(r[0]),
      }));
    const alpha = Number(active?.scalars.alpha);
    if (!points.length || !(alpha > 0 && alpha < 1)) return null;
    curves.push({
      label: "Threshold " + fmt(alpha),
      color: red,
      dash: true,
      points: [{ x: 0, y: -Math.log10(alpha), label: "" }],
    });
  }
  const all = [...points, ...curves.flatMap((c) => c.points)];
  if (
    !all.length ||
    all.some((p) => !Number.isFinite(p.x) || !Number.isFinite(p.y))
  )
    return null;
  const horizontal = residual || volcano || operation === "column.agreement";
  function domain(values: number[], zero = false) {
    const low = Math.min(...values),
      high = Math.max(...values),
      pad = (high - low || Math.abs(high) || 1) * 0.07;
    return [zero ? 0 : low - pad, high + pad];
  }
  const [xl, xh] = hist
    ? [Number(selected[0][2]), Number(selected.at(-1)![3])]
    : domain((horizontal ? points : all).map((p) => p.x));
  const [yl, yh] = domain(
    all.map((p) => p.y),
    hist || volcano || operation === "variables.parallel",
  );
  if (!(xh > xl && yh > yl)) return null;
  const x = (value: number) => 79 + ((value - xl) / (xh - xl)) * 506;
  const y = (value: number) => 254 - ((value - yl) / (yh - yl)) * 208;
  const bar = 506 / points.length;
  return (
    <section className="pcaFigure">
      <header className="flex items-center gap-2">
        <strong>{title}</strong>
        {samples.size > 0 && (
          <select
            aria-label="Plot sample"
            value={id}
            onChange={(e) => set(e.target.value)}
          >
            {Array.from(samples, ([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        )}
        {residual && (
          <select
            aria-label="Residual horizontal axis"
            value={residualX}
            onChange={(e) => setResidualX(e.target.value)}
          >
            <option value="2">X</option>
            <option value="4">Fitted Y</option>
          </select>
        )}
        {calculus && (
          <select
            aria-label="XY result"
            value={dimension}
            onChange={(e) => show(e.target.value)}
          >
            <option value="5">Moving mean</option>
            <option value="6">Derivative</option>
            <option value="7">Integral</option>
          </select>
        )}
        <button
          className="ml-auto"
          disabled={stale}
          onClick={() => {
            if (!ref.current) return;
            download(
              new XMLSerializer().serializeToString(ref.current),
              title + ".svg",
            );
          }}
        >
          <Download />
          SVG
        </button>
      </header>
      <svg
        role="img"
        aria-label={title}
        ref={ref}
        viewBox="0 0 620 310"
        width="620"
        height="310"
        fontSize="11"
        fontFamily="Arial, sans-serif"
        fill="#263951"
      >
        <rect width="620" height="310" fill="white" />
        <text x="79" y="16" fontWeight="bold">
          {title}
          {id ? " · " + samples.get(id)?.slice(0, 40) : ""}
        </text>
        {curves.map((c, i) => (
          <g key={i}>
            <line
              stroke={c.color}
              strokeWidth="2"
              x1={80 + i * 165}
              x2={99 + i * 165}
              y1="31"
              y2="31"
              strokeDasharray={c.dash ? "4 3" : undefined}
            />
            <text x={105 + i * 165} y="35">
              {c.label}
            </text>
          </g>
        ))}
        {Array.from({ length: 6 }, (_, i) => (
          <g key={i}>
            <path
              d={`M79 ${254 - i * 41.6}h506`}
              stroke="#e0e5eb"
              strokeWidth="1"
            />
            <text x="73" y={258 - i * 41.6} textAnchor="end">
              {fmt(yl + (i * (yh - yl)) / 5)}
            </text>
            <text x={79 + 101.2 * i} y="271" textAnchor="middle">
              {fmt(xl + (i * (xh - xl)) / 5)}
            </text>
          </g>
        ))}
        <path
          d="M79 46V254H585"
          stroke="#1b2b44"
          strokeWidth="1.25"
          fill="none"
        />
        <text x="332" y="296" textAnchor="middle">
          {residual && residualX === "4" ? "Fitted Y" : xTitle}
        </text>
        <text transform="translate(14 150) rotate(-90)" textAnchor="middle">
          {axis}
        </text>
        {curves.map((c) => (
          <polyline
            key={c.label}
            points={
              horizontal
                ? `79,${y(c.points[0].y)} 585,${y(c.points[0].y)}`
                : c.points.map((p) => x(p.x) + "," + y(p.y)).join(" ")
            }
            fill="none"
            stroke={c.color}
            strokeWidth="1.7"
            strokeDasharray={c.dash ? "5 3" : undefined}
          />
        ))}
        {points.map((p, i) => (
          <g key={i}>
            <title>
              {p.label} · {fmt(p.x)}, {fmt(p.y)}
            </title>
            {hist ? (
              <rect
                x={x(p.x) - bar / 2}
                y={y(p.y)}
                width={Math.max(0.5, bar - 0.7)}
                height={254 - y(p.y)}
                fill={blue}
              />
            ) : (
              <circle
                cx={x(p.x)}
                cy={y(p.y)}
                r={points.length > 500 ? 1.7 : 3}
                fill={p.accent ? red : blue}
                opacity=".82"
              />
            )}
          </g>
        ))}
      </svg>
    </section>
  );
}
