import { useRef, useState } from "react";
import { Download } from "lucide-react";
import { download } from "./bridge";
import type { AnalysisCache } from "./model";

type Props = { cache: AnalysisCache; tab: string };

export function PcaPlot({ cache, tab }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const [picked, setPicked] = useState("");
  const table = (id: string) => cache.tabs.find((t) => t.id === id)?.tables[0];
  const variance = table("variance")?.rows;
  const weights = table("loadings")?.rows;
  const scores = table("scores")?.rows;
  if (
    !variance?.length ||
    !weights?.length ||
    !scores?.length ||
    variance.length < 2
  )
    return null;
  const scree = tab === "variance";
  const biplot = tab === "scores";
  const title = scree
    ? "Scree plot"
    : biplot
      ? "Score and loading biplot"
      : "Loading plot";
  const summary = (i: number) =>
    "PC" + (i + 1) + " (" + Number(variance[i][2]).toFixed(1) + "%)";
  const fmt = (n: number) => String(Number(n.toPrecision(4)));
  const maxScore = biplot
    ? scores.reduce(
        (m, r) => Math.max(m, Math.abs(Number(r[2])), Math.abs(Number(r[3]))),
        0,
      )
    : 1;
  const limit = maxScore || 1;
  const scale = 112 / limit;
  const maxY = Math.max(...variance.map((r) => Number(r[2])), 1);
  const x = (i: number) => 62 + (i * 506) / (variance.length - 1);
  const y = (pct: number) => 243 - (pct * 206) / maxY;
  const selection = (label: string) => ({
    onClick: () => setPicked(label),
    onMouseEnter: () => setPicked(label),
    style: { cursor: "pointer" },
  });
  const pointLimit = 2000;
  const labelStep = Math.max(1, Math.ceil(variance.length / 10));
  return (
    <section className="pcaFigure">
      <header className="flex items-center gap-2">
        <strong>{title}</strong>
        <span aria-live="polite" className="truncate">
          {picked || "Select a mark for details"}
        </span>
        <button
          className="ml-auto"
          onClick={() => {
            if (!svg.current) return;
            const copy = svg.current.cloneNode(true) as SVGSVGElement;
            copy.setAttribute("width", "600");
            copy.setAttribute("height", "300");
            download(
              new XMLSerializer().serializeToString(copy),
              title + ".svg",
            );
          }}
        >
          <Download />
          SVG
        </button>
      </header>
      <svg
        ref={svg}
        role="img"
        aria-label={title}
        viewBox="0 0 600 300"
        fontSize="11"
        fontFamily="Arial, sans-serif"
        fill="#334155"
      >
        <rect width="600" height="300" fill="#fff" />
        {scree ? (
          <>
            <text x="54" y="17" fontWeight="bold">
              Explained variance (%)
            </text>
            {[0, 1, 2, 3, 4].map((i) => {
              const pct = (i * maxY) / 4;
              return (
                <g key={i}>
                  <path d={`M54 ${y(pct)} H580`} stroke="#d7e1eb" />
                  <text x="45" y={y(pct) + 4} textAnchor="end">
                    {pct.toFixed(1)}
                  </text>
                </g>
              );
            })}
            <polyline
              fill="none"
              stroke="#0f766e"
              strokeWidth="2"
              points={variance
                .map((r, i) => [x(i), y(Number(r[2]))].join(","))
                .join(" ")}
            />
            {variance.map((row, i) => (
              <g key={i} {...selection(summary(i))}>
                <circle
                  cx={x(i)}
                  cy={y(Number(row[2]))}
                  r="4"
                  fill="#0f766e"
                  stroke="#fff"
                >
                  <title>{summary(i)}</title>
                </circle>
                {i % labelStep === 0 && (
                  <text x={x(i)} y="264" textAnchor="middle">
                    {String(row[0])}
                  </text>
                )}
              </g>
            ))}
          </>
        ) : (
          <>
            <defs>
              <marker
                id="pcArrow"
                markerWidth="6"
                markerHeight="6"
                refX="5"
                refY="3"
                orient="auto"
              >
                <path d="M0,0 L6,3 L0,6 Z" fill="#b45309" />
              </marker>
            </defs>
            <g transform="translate(300 145)">
              <path d="M-220 0 H220 M0 -120 V120" stroke="#a1b3c2" />
              <text x="226" y="4">
                {summary(0)}
              </text>
              <text x="0" y="-128" textAnchor="middle">
                {summary(1)}
              </text>
              <text x="-112" y="15" textAnchor="middle">
                {fmt(-limit)}
              </text>
              <text x="112" y="15" textAnchor="middle">
                {fmt(limit)}
              </text>
              <text x="6" y="-109">
                {fmt(limit)}
              </text>
              <text x="6" y="115">
                {fmt(-limit)}
              </text>
              {biplot &&
                scores.slice(0, pointLimit).map((row, i) => {
                  const label =
                    String(row[1] || row[0]) +
                    " · " +
                    fmt(Number(row[2])) +
                    ", " +
                    fmt(Number(row[3]));
                  return (
                    <circle
                      key={i}
                      cx={scale * Number(row[2])}
                      cy={-scale * Number(row[3])}
                      r="4"
                      fill="#0f766e"
                      fillOpacity="0.74"
                      stroke="#fff"
                      {...selection(label)}
                    >
                      <title>{label}</title>
                    </circle>
                  );
                })}
              {weights.map((row, i) => {
                const [dx, dy] = [112 * Number(row[1]), -112 * Number(row[2])];
                const label =
                  String(row[0]) +
                  " · " +
                  fmt(Number(row[1])) +
                  ", " +
                  fmt(Number(row[2]));
                return (
                  <g key={i} {...selection(label)}>
                    <title>{label}</title>
                    <line
                      x2={dx}
                      y2={dy}
                      stroke="#b45309"
                      strokeWidth="1.6"
                      markerEnd="url(#pcArrow)"
                    />
                    {weights.length <= 12 && (
                      <text
                        x={dx + (dx >= 0 ? 6 : -6)}
                        y={dy - 4}
                        textAnchor={dx >= 0 ? "start" : "end"}
                        fill="#92400e"
                      >
                        {String(row[0]).slice(0, 23)}
                      </text>
                    )}
                  </g>
                );
              })}
            </g>
            <text x="300" y="292" textAnchor="middle">
              {biplot
                ? "Case scores · Component weights × " + fmt(limit)
                : "Component weights"}
            </text>
          </>
        )}
      </svg>
      {biplot && scores.length > pointLimit && (
        <p>
          Showing the first {pointLimit} cases. Copy the score table for every
          case.
        </p>
      )}
    </section>
  );
}
