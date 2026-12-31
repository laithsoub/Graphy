import type { SVGAttributes } from "react";
import type { VectorPrimitive } from "./scene";

/** One piece of a graph on screen. Exports use `sceneToSvgString`. */
export function Shape({ p, ...rest }: { p: VectorPrimitive } & SVGAttributes<SVGElement>) {
  if (p.kind === "text")
    return (
      <text
        x={p.x}
        y={p.y}
        fontFamily={p.fontFamily}
        fontSize={p.fontSize}
        fontWeight={p.fontWeight}
        fontStyle={p.italic ? "italic" : undefined}
        fill={p.fill}
        textAnchor={p.anchor ?? "start"}
        dominantBaseline={p.baseline ?? "alphabetic"}
        transform={p.rotateDeg ? `rotate(${p.rotateDeg} ${p.x} ${p.y})` : undefined}
        {...(rest as SVGAttributes<SVGTextElement>)}
      >
        {p.text}
      </text>
    );
  const ink = {
    stroke: p.stroke ?? "none",
    strokeWidth: p.strokeWidth,
    strokeDasharray: "strokeDasharray" in p ? p.strokeDasharray : undefined,
  };
  if (p.kind === "line")
    return <line x1={p.x1} y1={p.y1} x2={p.x2} y2={p.y2} strokeOpacity={p.strokeOpacity} {...ink} {...(rest as object)} />;
  const paint = { fill: p.fill ?? "none", fillOpacity: p.fillOpacity, ...ink, ...(rest as object) };
  if (p.kind === "rect") return <rect x={p.x} y={p.y} width={p.w} height={p.h} rx={p.rx} {...paint} />;
  if (p.kind === "circle") return <circle cx={p.cx} cy={p.cy} r={p.r} {...paint} />;
  if (p.kind === "polygon") return <polygon points={p.points.map((q) => q.join(",")).join(" ")} {...paint} />;
  return <path d={p.d} strokeOpacity={p.strokeOpacity} {...paint} />;
}
