import { useMemo } from "react";
import { ChartNoAxesCombined } from "lucide-react";
import type { GraphDataPayload } from "./model";
import { buildVectorScene } from "./graphs/scene";
import { Shape } from "./graphs/Shape";

type Props = {
  data: GraphDataPayload;
  view?: string;
  pick: (view: string) => void;
  /** Turns the picture into a graph sheet. Absent while the results are being calculated. */
  keep?: () => void;
};
/** The graph that suits a result, above its table. Hover a point to read it. */
export function ResultFigure({ data, view, pick, keep }: Props) {
  const scene = useMemo(() => buildVectorScene(data), [data]);
  const names = useMemo(() => new Map(scene.objects.map((o) => [o.id, o.label])), [scene]);
  const views = data.views ?? [];
  const { x, y, w, h } = scene.plotRect;
  return (
    <section className="resultFigure">
      <header>
        <strong>{data.figure}</strong>
        {views.length > 1 && (
          <select aria-label="What to draw" value={view ?? views[0].id} onChange={(e) => pick(e.target.value)}>
            {views.map((v) => (
              <option key={v.id} value={v.id}>
                {v.title}
              </option>
            ))}
          </select>
        )}
        <button type="button" disabled={!keep} title="Adds a graph sheet to format, arrange and send to Office" onClick={keep}>
          <ChartNoAxesCombined />
          Make this a graph
        </button>
      </header>
      <svg role="img" aria-label={data.figure} viewBox={`0 0 ${scene.widthPt} ${scene.heightPt}`} style={{ maxWidth: scene.widthPt * 1.05 }}>
        <clipPath id="figure-plot">
          <rect x={x} y={y} width={w} height={h} />
        </clipPath>
        {scene.primitives.map((p, i) => {
          const shape = <Shape key={i} p={p} clipPath={p.clip ? "url(#figure-plot)" : undefined} />;
          return "rowRef" in p && p.rowRef ? (
            <g key={i}>
              <title>{names.get(p.objectId!) ?? p.rowRef.seriesTitle}</title>
              {shape}
            </g>
          ) : (
            shape
          );
        })}
      </svg>
    </section>
  );
}
