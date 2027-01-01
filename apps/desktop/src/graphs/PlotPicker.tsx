import type { GraphKind, PlotType } from "../model";
import { PLOTS, plotsFor } from "./drawings";

const bar = (x: number, y: number, h: number, o = 1) => <rect key={`${x},${y}`} x={x} y={y} width={5} height={h} opacity={o} />;
const pictures: Record<PlotType, React.ReactNode> = {
  scatter: [[6, 18], [10, 13], [15, 15], [19, 8], [24, 10], [27, 5]].map(([x, y]) => <circle key={x} cx={x} cy={y} r={2} />),
  bar: [bar(5, 12, 12), bar(13, 6, 18), bar(21, 9, 15)],
  stackedBar: [bar(5, 14, 10), bar(5, 7, 6, 0.4), bar(13, 10, 14), bar(13, 4, 5, 0.4), bar(21, 16, 8), bar(21, 9, 6, 0.4)],
  box: (
    <g fill="none" stroke="currentColor" strokeWidth={1.6}>
      <path d="M9,3 V8 M9,18 V24 M5,8 H13 V18 H5 Z M5,13 H13 M23,5 V10 M23,17 V22 M19,10 H27 V17 H19 Z M19,13 H27" />
    </g>
  ),
  violin: <path d="M9,2 C10,8 14,10 14,15 C14,19 10,20 9,25 C8,20 4,19 4,15 C4,10 8,8 9,2 Z M23,4 C24,8 28,9 28,13 C28,17 24,20 23,24 C22,20 18,17 18,13 C18,9 22,8 23,4 Z" />,
  bubble: [<circle key={1} cx={9} cy={17} r={4} opacity={0.6} />, <circle key={2} cx={18} cy={9} r={6} opacity={0.6} />, <circle key={3} cx={26} cy={18} r={3} opacity={0.6} />],
  beforeAfter: (
    <g>
      <path d="M8,20 L24,8 M8,14 L24,12 M8,8 L24,4" fill="none" stroke="currentColor" strokeWidth={1.3} />
      {[[8, 20], [24, 8], [8, 14], [24, 12], [8, 8], [24, 4]].map(([x, y]) => <circle key={`${x},${y}`} cx={x} cy={y} r={2} />)}
    </g>
  ),
  area: (
    <g>
      <path d="M4,24 V17 L11,9 L18,13 L28,4 V24 Z" opacity={0.4} />
      <path d="M4,17 L11,9 L18,13 L28,4" fill="none" stroke="currentColor" strokeWidth={1.6} />
    </g>
  ),
  heatMap: [0, 1, 2].flatMap((r) => [0, 1, 2].map((c) => <rect key={`${r}${c}`} x={5 + c * 8} y={3 + r * 7.5} width={7} height={6.5} opacity={[0.2, 0.5, 1, 0.7, 0.3, 0.6, 1, 0.8, 0.25][r * 3 + c]} />)),
  forest: (
    <g fill="none" stroke="currentColor" strokeWidth={1.4}>
      <path d="M13,2 V25" strokeDasharray="2 2" opacity={0.5} />
      <path d="M8,6 H24 M4,13 H18 M14,20 H28" />
      {[[16, 6], [11, 13], [21, 20]].map(([x, y]) => <rect key={y} x={x - 2} y={y - 2} width={4} height={4} fill="currentColor" stroke="none" />)}
    </g>
  ),
  pie: (
    <g>
      <path d="M16,13.5 L16,3 A10.5,10.5 0 0,1 25,18.8 Z" />
      <path d="M16,13.5 L25,18.8 A10.5,10.5 0 1,1 16,3 Z" opacity={0.4} />
    </g>
  ),
  donut: (
    <g fill="none" stroke="currentColor" strokeWidth={5}>
      <path d="M16,5.5 A8,8 0 0,1 23,17.5" />
      <path d="M23,17.5 A8,8 0 1,1 16,5.5" opacity={0.4} />
    </g>
  ),
};

/** Graph types that suit a table, shown as pictures. */
export function PlotPicker({ kind, current, pick }: { kind: GraphKind; current?: PlotType; pick: (type: PlotType) => void }) {
  return (
    <div className="plotPicker" role="group" aria-label="Graph types">
      {plotsFor(kind, current).map((type) => (
        <button key={type} type="button" aria-pressed={type === current} title={PLOTS[type].hint} onClick={() => pick(type)}>
          <svg viewBox="0 0 32 27" fill="currentColor" aria-hidden="true">{pictures[type]}</svg>
          <span>{PLOTS[type].title}</span>
        </button>
      ))}
    </div>
  );
}
