import { useRef, useState } from "react";
import { Download } from "lucide-react";
import { download } from "./bridge";
import type { AnalysisCache } from "./model";

type Props = { cache: AnalysisCache; operation: string };

type RocPoint = {
  fpr: number;
  tpr: number;
  cutoff: number | null;
  youden: number | null;
};

export function RocPlot({ cache, operation }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const [picked, setPicked] = useState("");

  const isLogistic = operation === "variables.logistic";
  const rocTab = cache.tabs.find((t) => t.id === (isLogistic ? "roc" : "curve"));
  const summaryTab = cache.tabs.find((t) => t.id === (isLogistic ? "roc" : "summary"));
  const rows = rocTab?.tables[0]?.rows;
  if (!rows?.length) return null;

  const points: RocPoint[] = rows
    .map((r) =>
      isLogistic
        ? {
            cutoff: r[0] == null ? null : Number(r[0]),
            fpr: Number(r[1]),
            tpr: Number(r[2]),
            youden: r[4] == null ? null : Number(r[4]),
          }
        : {
            cutoff: null,
            fpr: Number(r[1]),
            tpr: Number(r[2]),
            youden: Number(r[2]) / 100 - Number(r[1]) / 100,
          },
    )
    .filter((p) => Number.isFinite(p.fpr) && Number.isFinite(p.tpr));

  if (points.length < 2) return null;

  const scalars = (summaryTab?.scalars ?? {}) as Record<string, unknown>;
  const auc = typeof scalars.auc === "number" ? scalars.auc : null;
  const aucLo =
    typeof scalars.aucLower === "number"
      ? scalars.aucLower
      : typeof scalars.ciLower === "number"
        ? scalars.ciLower
        : null;
  const aucHi =
    typeof scalars.aucUpper === "number"
      ? scalars.aucUpper
      : typeof scalars.ciUpper === "number"
        ? scalars.ciUpper
        : null;
  const optCut =
    typeof scalars.optimalCutoff === "number" ? scalars.optimalCutoff : null;
  const optSens =
    typeof scalars.optimalSensitivity === "number"
      ? scalars.optimalSensitivity * 100
      : null;
  const optSpec =
    typeof scalars.optimalSpecificity === "number"
      ? scalars.optimalSpecificity * 100
      : null;

  // Square plot box inside 480x340 Office-friendly SVG canvas
  const left = 68;
  const top = 28;
  const side = 250;
  const x = (fpr: number) => left + (Math.max(0, Math.min(100, fpr)) / 100) * side;
  const y = (tpr: number) =>
    top + side - (Math.max(0, Math.min(100, tpr)) / 100) * side;

  const polyPoints = points.map((p) => `${x(p.fpr).toFixed(2)},${y(p.tpr).toFixed(2)}`);
  const areaPath =
    `M ${x(points[0].fpr).toFixed(2)} ${y(0).toFixed(2)} ` +
    points.map((p) => `L ${x(p.fpr).toFixed(2)} ${y(p.tpr).toFixed(2)}`).join(" ") +
    ` L ${x(points[points.length - 1].fpr).toFixed(2)} ${y(0).toFixed(2)} Z`;

  const step = Math.max(1, Math.ceil(points.length / 180));
  const title = "ROC curve";
  const aucLabel =
    auc !== null
      ? `AUC = ${auc.toFixed(4)}` +
        (aucLo !== null && aucHi !== null
          ? ` (95% CI ${aucLo.toFixed(3)}–${aucHi.toFixed(3)})`
          : "")
      : "";

  return (
    <section className="pcaFigure rocFigure">
      <header className="flex items-center gap-2">
        <strong>{title}</strong>
        <span aria-live="polite" className="truncate">
          {picked || aucLabel || "Select a point on the ROC curve for details"}
        </span>
        <button
          className="ml-auto"
          onClick={() => {
            if (!svg.current) return;
            const copy = svg.current.cloneNode(true) as SVGSVGElement;
            copy.setAttribute("width", "480");
            copy.setAttribute("height", "340");
            download(
              new XMLSerializer().serializeToString(copy),
              "ROC-curve.svg",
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
        viewBox="0 0 480 340"
        fontSize="11"
        fontFamily="Arial, sans-serif"
        fill="#334155"
      >
        <rect width="480" height="340" fill="#fff" />
        {[0, 25, 50, 75, 100].map((pct) => (
          <g key={pct}>
            <line
              x1={left}
              y1={y(pct)}
              x2={left + side}
              y2={y(pct)}
              stroke="#e2e8f0"
            />
            <line
              x1={x(pct)}
              y1={top}
              x2={x(pct)}
              y2={top + side}
              stroke="#e2e8f0"
            />
            <text x={left - 8} y={y(pct) + 4} textAnchor="end">
              {pct}
            </text>
            <text x={x(pct)} y={top + side + 16} textAnchor="middle">
              {pct}
            </text>
          </g>
        ))}
        <rect
          x={left}
          y={top}
          width={side}
          height={side}
          fill="none"
          stroke="#475569"
          strokeWidth="1.2"
        />
        <line
          x1={x(0)}
          y1={y(0)}
          x2={x(100)}
          y2={y(100)}
          stroke="#94a3b8"
          strokeWidth="1.2"
          strokeDasharray="5 4"
        />
        <path d={areaPath} fill="#0f766e" fillOpacity="0.1" />
        <polyline
          fill="none"
          stroke="#0f766e"
          strokeWidth="2.2"
          points={polyPoints.join(" ")}
        />
        {points.map((p, i) => {
          if (i % step !== 0 && i !== points.length - 1) return null;
          const desc =
            (p.cutoff != null ? `Cutoff ${p.cutoff.toPrecision(3)} · ` : "") +
            `Sens ${p.tpr.toFixed(1)}% · Spec ${(100 - p.fpr).toFixed(1)}%` +
            (p.youden != null ? ` · J = ${p.youden.toFixed(3)}` : "");
          return (
            <circle
              key={i}
              cx={x(p.fpr)}
              cy={y(p.tpr)}
              r="3"
              fill="#0f766e"
              stroke="#fff"
              strokeWidth="0.8"
              style={{ cursor: "pointer" }}
              onClick={() => setPicked(desc)}
              onMouseEnter={() => setPicked(desc)}
            >
              <title>{desc}</title>
            </circle>
          );
        })}
        {optSens !== null && optSpec !== null && (
          <g
            style={{ cursor: "pointer" }}
            onClick={() =>
              setPicked(
                `Youden optimum${optCut != null ? ` (${optCut.toPrecision(3)})` : ""}: Sens ${optSens.toFixed(1)}%, Spec ${optSpec.toFixed(1)}%`,
              )
            }
          >
            <circle
              cx={x(100 - optSpec)}
              cy={y(optSens)}
              r="5"
              fill="#d97706"
              stroke="#fff"
              strokeWidth="1.5"
            >
              <title>Optimal operating point (Youden J)</title>
            </circle>
          </g>
        )}
        <text
          x={left + side / 2}
          y={top + side + 38}
          textAnchor="middle"
          fontWeight="bold"
        >
          100% − Specificity (%)
        </text>
        <text
          x={22}
          y={top + side / 2}
          textAnchor="middle"
          fontWeight="bold"
          transform={`rotate(-90 22 ${top + side / 2})`}
        >
          Sensitivity (%)
        </text>
        {auc !== null && (
          <g transform={`translate(${left + side + 18}, ${top + 16})`}>
            <rect
              x="0"
              y="0"
              width="134"
              height={optCut != null ? 86 : 64}
              rx="6"
              fill="#f8fafc"
              stroke="#cbd5e1"
            />
            <text x="10" y="20" fontWeight="bold" fill="#0f172a">
              AUC = {auc.toFixed(4)}
            </text>
            {aucLo !== null && aucHi !== null && (
              <text x="10" y="38" fill="#475569">
                95% CI: {aucLo.toFixed(3)}–{aucHi.toFixed(3)}
              </text>
            )}
            <text x="10" y="55" fill="#64748b">
              Chance line: 0.500
            </text>
            {optCut != null && (
              <text x="10" y="74" fill="#b45309">
                Youden cutoff: {optCut.toPrecision(3)}
              </text>
            )}
          </g>
        )}
      </svg>
    </section>
  );
}
