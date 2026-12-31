import { useEffect, useState } from "react";
import {
  List,
  ChartScatter,
  ChartSpline,
  Maximize,
  ChartLine,
  Grid2X2,
} from "lucide-react";
import type {
  GraphDataPayload,
  GraphDefinition,
  SeriesStyle,
  PlotType,
  ErrorBarMode,
  MarkerShape,
} from "../model";
import { seriesStyle } from "./GraphInspector";

type Props = {
  data: GraphDataPayload;
  ready: boolean;
  selected?: string | null;
  fit: () => void;
  change: (definition: GraphDefinition) => Promise<boolean>;
};
export function GraphRibbon({ data, ready, selected, fit, change }: Props) {
  const def = data.definition;
  const [target, pick] = useState(selected);
  useEffect(() => {
    if (selected) pick(selected);
  }, [selected]);
  const index = Math.max(
    0,
    data.series.findIndex((s) => s.id === target),
  );
  const series = data.series[index];
  const style = series && seriesStyle(def, series.id, index);
  const update = (patch: Partial<GraphDefinition>) =>
    void change({ ...def, ...patch });
  const updateSeries = (patch: Partial<SeriesStyle>) =>
    update({
      seriesStyles: {
        ...def.seriesStyles,
        [series.id]: { ...style, ...patch },
      },
    });
  const xy = data.schemaKind === "xy",
    survival = data.schemaKind === "survival",
    variables = data.schemaKind === "multipleVariables";
  const points = survival ? "Toggle censor ticks" : "Toggle data points";
  return (
    <>
      {!survival && !variables && (
        <div role="group" aria-label="Plot settings">
          <small>Plot</small>
          <select
            aria-label="Graph type"
            title="Change graph type"
            disabled={!ready}
            value={def.plotType}
            onChange={(e) => update({ plotType: e.target.value as PlotType })}
          >
            <option value="bar">Bar</option>
            <option value="stackedBar">Stacked bars</option>
            <option value="pie">Pie</option>
            <option value="box">Box &amp; whisker</option>
            <option value="violin">Violin</option>
            <option value="scatter">Scatter / XY</option>
            <option value="bubble">Bubble</option>
          </select>
          <select
            aria-label="Error bar style"
            title="Error bars"
            disabled={!ready}
            value={def.errorBars}
            onChange={(e) =>
              update({ errorBars: e.target.value as ErrorBarMode })
            }
          >
            <option value="none">No errors</option>
            <option value="sd">Mean ± SD</option>
            <option value="sem">Mean ± SEM</option>
            <option value="ci95">Mean ± 95% CI</option>
            <option value="range">Min–Max</option>
          </select>
        </div>
      )}
      {style && (
        <div
          role="group"
          className="seriesTools"
          aria-label="Symbols and lines"
        >
          <small>Symbols and lines</small>
          <select
            disabled={!ready}
            aria-label="Format data set"
            value={series.id}
            onChange={(e) => pick(e.target.value)}
          >
            {data.series.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
          <div>
            <input
              type="color"
              aria-label="Symbol color"
              title="Symbol color"
              disabled={!ready}
              value={style.color}
              onChange={(e) => updateSeries({ color: e.target.value })}
            />
            <select
              aria-label="Symbol shape"
              title="Symbol shape"
              disabled={!ready}
              value={style.shape}
              onChange={(e) =>
                updateSeries({ shape: e.target.value as MarkerShape })
              }
            >
              <option value="circle">●</option>
              <option value="square">■</option>
              <option value="triangle">▲</option>
              <option value="diamond">◆</option>
            </select>
            <select
              aria-label="Symbol size"
              title="Symbol size (pt)"
              disabled={!ready}
              value={style.sizePt}
              onChange={(e) => updateSeries({ sizePt: Number(e.target.value) })}
            >
              {[
                ...new Set([
                  style.sizePt,
                  ...Array.from({ length: 21 }, (_, i) => 2 + i / 2),
                ]),
              ]
                .sort((a, b) => a - b)
                .map((n) => (
                  <option key={n}>{n}</option>
                ))}
            </select>
            {xy && (
              <button
                title="Connect means"
                aria-pressed={style.showLine}
                disabled={!ready}
                onClick={() => updateSeries({ showLine: !style.showLine })}
              >
                <ChartLine />
              </button>
            )}
          </div>
        </div>
      )}
      <div role="group" aria-label="Text">
        <small>Text</small>
        <select
          title="Graph font"
          aria-label="Graph font"
          disabled={!ready}
          value={def.fontFamily}
          onChange={(e) => update({ fontFamily: e.target.value })}
        >
          {[
            ...new Set([
              "Inter",
              "Arial",
              "Calibri",
              "Cambria",
              "Georgia",
              "Times New Roman",
              "Verdana",
              def.fontFamily,
            ]),
          ].map((font) => (
            <option key={font}>{font}</option>
          ))}
        </select>
        <select
          title="Graph font size (pt)"
          disabled={!ready}
          aria-label="Graph font size"
          value={def.fontSizePt}
          onChange={(e) => update({ fontSizePt: Number(e.target.value) })}
        >
          {[
            ...new Set([
              def.fontSizePt,
              ...Array.from({ length: 35 }, (_, i) => 7 + i / 2),
            ]),
          ]
            .sort((a, b) => a - b)
            .map((n) => (
              <option key={n} value={n}>
                {n} pt
              </option>
            ))}
        </select>
      </div>
      <div role="group" aria-label="Show">
        <small>Show</small>
        <button
          title="Toggle legend"
          aria-label="Toggle legend"
          disabled={!ready}
          aria-pressed={def.showLegend}
          onClick={() => update({ showLegend: !def.showLegend })}
        >
          <List />
        </button>
        {!variables && (
          <button
            title={points}
            aria-label={points}
            disabled={!ready}
            aria-pressed={def.showPoints}
            onClick={() => update({ showPoints: !def.showPoints })}
          >
            <ChartScatter />
          </button>
        )}
        {xy && (
          <button
            title="Toggle linked regression curve"
            disabled={!ready}
            aria-pressed={def.showCurve}
            onClick={() => update({ showCurve: !def.showCurve })}
          >
            <ChartSpline />
          </button>
        )}
        <button
          title="Toggle horizontal grid"
          disabled={!ready}
          aria-pressed={def.yAxis.showGrid}
          onClick={() =>
            update({ yAxis: { ...def.yAxis, showGrid: !def.yAxis.showGrid } })
          }
        >
          <Grid2X2 />
        </button>
        <button title="Fit graph to window" onClick={fit}>
          <Maximize />
        </button>
      </div>
    </>
  );
}
