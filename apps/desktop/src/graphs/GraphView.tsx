import { createPortal } from "react-dom";
import { GraphRibbon } from "./GraphRibbon";
import { useSheetCommands } from "../commands";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Clock,
  Crosshair,
  Download,
  Maximize2,
  Minus,
  PanelRight,
  Plus,
  Trash2,
  XCircle,
} from "lucide-react";
import { CopyDialog } from "../Sheets";
import { Publish } from "../Publish";
import { native, download, rpc } from "../bridge";
import type {
  GraphDataPayload,
  GraphDefinition,
  GraphNode,
  Input,
  Session,
} from "../model";
import { GraphInspector } from "./GraphInspector";
import {
  buildVectorScene,
  sceneToSvgString,
  type RowRef,
  type SelectableObject,
} from "./scene";

type Props = {
  node: GraphNode;
  session: Session;
  change: (input: Record<string, unknown>) => Promise<boolean>;
  onSelectNode: (id: string) => void;
  onJumpToCell: (tableId: string, row: number, col: number) => void;
  onDelete: (id: string, title: string) => void;
  onRename: (id: string, title: string) => void;
  notify: (msg: string) => void;
};

export function GraphView({
  node,
  session,
  change,
  onSelectNode,
  onJumpToCell,
  onDelete,
  onRename,
  notify,
}: Props) {
  const [data, setData] = useState<GraphDataPayload | null>(null);
  const [dialog, setDialog] = useState<"style" | "publish" | "office">();
  const [loadedKey, setLoadedKey] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [zoom, resize] = useState(100);
  const [autoFit, setAutoFit] = useState(true);
  const setZoom = (value: React.SetStateAction<number>) => {
    setAutoFit(false);
    resize(value);
  };
  const [showInspector, setShowInspector] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredRef, setHoveredRef] = useState<RowRef | null>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const nodeState = session.nodeStates?.[node.id];
  const refreshKey = `${node.id}:${session.document.revision}:${nodeState?.status ?? ""}:${nodeState?.generation ?? ""}`;

  useEffect(() => {
    let live = true;
    rpc<GraphDataPayload>({ op: "getGraphData", id: node.id })
      .then((res) => {
        if (live) {
          setData(res);
          setLoadedKey(refreshKey);
          setLoadErr("");
        }
      })
      .catch((e) => {
        if (live) setLoadErr(String(e));
      });
    return () => {
      live = false;
    };
  }, [refreshKey]);

  const scene = useMemo(
    () => (data ? buildVectorScene(data, data.definition) : null),
    [data],
  );

  const selectedObj: SelectableObject | null = useMemo(() => {
    if (!scene || !selectedId) return null;
    return scene.objects.find((o) => o.id === selectedId) ?? null;
  }, [scene, selectedId]);

  const handleUpdate = async (
    nextDef: GraphDefinition,
    nextInputs?: Input[],
  ): Promise<boolean> => {
    return change({
      op: "updateGraph",
      id: node.id,
      definition: nextDef,
      ...(nextInputs ? { inputs: nextInputs } : {}),
    });
  };

  const fitToViewport = () => setAutoFit(true);
  useEffect(() => {
    const stage = stageRef.current;
    if (!autoFit || !stage || !scene) return;
    function fit() {
      if (!stageRef.current || !scene) return;
      const availW = Math.max(1, stageRef.current.clientWidth - 76);
      const availH = Math.max(1, stageRef.current.clientHeight - 76);
      // 1 pt = 4/3 CSS px
      const pxW = scene.widthPt * (4 / 3);
      const pxH = scene.heightPt * (4 / 3);
      const best = Math.floor(Math.min(availW / pxW, availH / pxH) * 100);
      resize(Math.max(5, Math.min(150, best)));
    }
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(stage);
    return () => observer.disconnect();
  }, [autoFit, scene]);

  const ready =
    scene && !loadErr && loadedKey === refreshKey && data?.status === "clean";
  async function send(task: "copy" | "powerpoint" | "word") {
    if (!ready || !scene) {
      notify("Wait for the graph to finish updating.");
      return;
    }
    try {
      const msg = await rpc<string>({
        op: "tableTool",
        task,
        pages: [sceneToSvgString(scene)],
      });
      notify(msg);
    } catch (e) {
      notify(String(e));
    }
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (document.querySelector("dialog[open]")) return;
      if (e.key === "Escape") setDialog(undefined);
      if (
        !native ||
        dialog ||
        !e.ctrlKey ||
        e.key.toLowerCase() !== "c" ||
        document.querySelector('[role="dialog"]') ||
        window.getSelection()?.toString() ||
        (e.target instanceof HTMLElement &&
          e.target.closest("input,textarea,select,[contenteditable]"))
      )
        return;
      e.preventDefault();
      void send("copy");
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  function inspect(index: number) {
    setShowInspector(true);
    requestAnimationFrame(() =>
      document
        .querySelectorAll<HTMLButtonElement>(".inspTabs button")
        [index]?.click(),
    );
  }
  useSheetCommands({
    copy: () => send("copy"),
    powerpoint: () => send("powerpoint"),
    word: () => send("word"),
    style: () => setDialog("style"),
    publish: () =>
      ready
        ? setDialog("publish")
        : notify("Wait for a clean graph before exporting."),
    plot: () => inspect(0),
    axes: () => inspect(1),
    series: () => inspect(2),
    annotations: () => inspect(3),
    in: () => setZoom((z) => Math.min(300, z + 15)),
    out: () => setZoom((z) => Math.max(5, z - 15)),
    actual: () => setZoom(100),
  });
  const exportSvg = () => {
    if (!scene) return;
    const svg = sceneToSvgString(scene);
    download(svg, `${node.title || "Graph"}.svg`);
    notify("Exported vector SVG");
  };

  const status = data?.status ?? nodeState?.status ?? "clean";
  const scalePx = (zoom / 100) * (4 / 3);

  const portal = document.getElementById("graphFormatting");
  const def = data?.definition;
  return (
    <article className="graphWorkspace">
      {portal &&
        def &&
        data &&
        createPortal(
          <GraphRibbon
            data={data}
            ready={Boolean(ready)}
            selected={selectedObj?.seriesId}
            fit={fitToViewport}
            change={handleUpdate}
          />,
          portal,
        )}
      {dialog === "style" && (
        <CopyDialog
          session={session}
          node={node}
          change={change}
          close={() => setDialog(undefined)}
          notify={notify}
        />
      )}
      {dialog === "publish" && ready && scene && (
        <Publish
          pages={[sceneToSvgString(scene)]}
          title={node.title}
          close={() => setDialog(undefined)}
          notify={notify}
        />
      )}
      {dialog === "office" && (
        <div className="shade">
          <form
            role="dialog"
            aria-label="Office transfer"
            onSubmit={(e) => e.preventDefault()}
          >
            <div className="flex items-center">
              <h2>Office transfer</h2>
              <button
                type="button"
                className="ml-auto"
                onClick={() => setDialog(undefined)}
              >
                Close
              </button>
            </div>
            <p>
              Insert a vector picture into the active PowerPoint slide or Word
              document, or copy it to the clipboard. This format does not open
              in Prism on double-click.
            </p>
            <button
              onClick={() => {
                setDialog(undefined);
                void send("copy");
              }}
            >
              Copy graph · Ctrl+C
            </button>
            <button
              className="primary"
              onClick={() => {
                setDialog(undefined);
                void send("powerpoint");
              }}
            >
              Send to PowerPoint
            </button>
            <button
              type="button"
              onClick={() => {
                setDialog(undefined);
                void send("word");
              }}
            >
              Send to Word
            </button>
          </form>
        </div>
      )}
      <div className="titleRow flex items-center">
        <div className="min-w-0">
          <h1
            className="truncate"
            onDoubleClick={() => onRename(node.id, node.title)}
          >
            {node.title}
          </h1>
          <div className="resultSub flex items-center gap-2">
            {data && (
              <button
                className="linkChip"
                onClick={() => onSelectNode(data.sourceId)}
              >
                <ArrowLeft />
                Source: {data.sourceTitle}
              </button>
            )}
            <span className={`badge ${status}`}>
              {status === "clean" && <CheckCircle2 />}
              {(status === "dirty" || status === "running") && <Clock />}
              {(status === "failed" || status === "blocked") && <XCircle />}
              {status === "clean"
                ? "Up to date"
                : status === "blocked" || status === "failed"
                  ? "Upstream failed"
                  : "Updating…"}
            </span>
          </div>
        </div>

        <div className="ml-auto flex items-center gap-1">
          <div className="zoomGroup">
            <button
              type="button"
              aria-label="Zoom out graph"
              onClick={() => setZoom((z) => Math.max(5, z - 15))}
            >
              <Minus />
            </button>
            <span>{zoom}%</span>
            <button
              type="button"
              aria-label="Zoom in graph"
              onClick={() => setZoom((z) => Math.min(300, z + 15))}
            >
              <Plus />
            </button>
            <button
              type="button"
              title="Fit graph to view"
              aria-label="Fit graph"
              onClick={fitToViewport}
            >
              <Maximize2 />
            </button>
          </div>
          <button
            type="button"
            title="Copy style to other graphs"
            onClick={() => setDialog("style")}
          >
            Magic
          </button>
          {native && (
            <>
              <button disabled={!ready} onClick={() => setDialog("office")}>
                Office
              </button>
              <button disabled={!ready} onClick={() => setDialog("publish")}>
                Export
              </button>
            </>
          )}
          <button type="button" onClick={exportSvg} disabled={!ready}>
            <Download />
            SVG
          </button>
          <button
            type="button"
            aria-pressed={showInspector}
            onClick={() => setShowInspector((v) => !v)}
          >
            <PanelRight />
            Inspector
          </button>
          <button
            type="button"
            className="dangerGhost"
            onClick={() => onDelete(node.id, node.title)}
          >
            <Trash2 />
            Delete
          </button>
        </div>
      </div>

      <div className="sheet graphSheet">
        <div className="graphSplit">
          <div className="graphMain">
            <div
              ref={stageRef}
              className="graphStage"
              onClick={() => setSelectedId(null)}
              onWheel={(e) => {
                if (e.ctrlKey || e.metaKey) {
                  e.preventDefault();
                  setZoom((z) =>
                    Math.max(50, Math.min(300, z + (e.deltaY < 0 ? 10 : -10))),
                  );
                }
              }}
            >
              {loadErr && (
                <div className="callout error">
                  <XCircle />
                  <div>{loadErr}</div>
                </div>
              )}

              {scene && (
                <div className="graphPaper">
                  <svg
                    className="graphSvg"
                    role="img"
                    aria-label={data?.definition.title || node.title}
                    width={Math.round(scene.widthPt * scalePx)}
                    height={Math.round(scene.heightPt * scalePx)}
                    viewBox={`0 0 ${scene.widthPt} ${scene.heightPt}`}
                  >
                    <defs>
                      <clipPath id={`clip-${node.id}`}>
                        <rect
                          x={scene.plotRect.x}
                          y={scene.plotRect.y}
                          width={scene.plotRect.w}
                          height={scene.plotRect.h}
                        />
                      </clipPath>
                    </defs>

                    {scene.primitives.map((p, idx) => {
                      const clipPath = p.clip
                        ? `url(#clip-${node.id})`
                        : undefined;
                      const interactive = Boolean(p.objectId);
                      const rowRef = "rowRef" in p ? p.rowRef : undefined;
                      const commonProps = {
                        clipPath,
                        "data-object-id": p.objectId,
                        "data-object-kind": p.objectKind,
                        "data-row": rowRef ? String(rowRef.row) : undefined,
                        "data-col": rowRef ? String(rowRef.col) : undefined,
                        style: interactive
                          ? { cursor: rowRef ? "pointer" : "default" }
                          : undefined,
                        onClick: interactive
                          ? (e: React.MouseEvent) => {
                              e.stopPropagation();
                              setSelectedId(p.objectId!);
                            }
                          : undefined,
                        onDoubleClick: rowRef
                          ? (e: React.MouseEvent) => {
                              e.stopPropagation();
                              onJumpToCell(
                                rowRef.tableId,
                                rowRef.row,
                                rowRef.col,
                              );
                            }
                          : undefined,
                        onMouseEnter: rowRef
                          ? () => setHoveredRef(rowRef)
                          : undefined,
                        onMouseLeave: rowRef
                          ? () =>
                              setHoveredRef((cur) =>
                                cur === rowRef ? null : cur,
                              )
                          : undefined,
                      };

                      if (p.kind === "rect") {
                        return (
                          <rect
                            key={idx}
                            x={p.x}
                            y={p.y}
                            width={p.w}
                            height={p.h}
                            rx={p.rx}
                            fill={p.fill ?? "none"}
                            fillOpacity={p.fillOpacity}
                            stroke={p.stroke ?? "none"}
                            strokeWidth={p.strokeWidth}
                            strokeDasharray={p.strokeDasharray}
                            {...commonProps}
                          />
                        );
                      }
                      if (p.kind === "line") {
                        return (
                          <line
                            key={idx}
                            x1={p.x1}
                            y1={p.y1}
                            x2={p.x2}
                            y2={p.y2}
                            stroke={p.stroke}
                            strokeWidth={p.strokeWidth}
                            strokeOpacity={p.strokeOpacity}
                            strokeDasharray={p.strokeDasharray}
                            {...commonProps}
                          />
                        );
                      }
                      if (p.kind === "circle") {
                        return (
                          <circle
                            key={idx}
                            cx={p.cx}
                            cy={p.cy}
                            r={p.r}
                            fill={p.fill ?? "none"}
                            fillOpacity={p.fillOpacity}
                            stroke={p.stroke ?? "none"}
                            strokeWidth={p.strokeWidth}
                            {...commonProps}
                          />
                        );
                      }
                      if (p.kind === "polygon") {
                        return (
                          <polygon
                            key={idx}
                            points={p.points
                              .map(([x, y]) => `${x},${y}`)
                              .join(" ")}
                            fill={p.fill ?? "none"}
                            fillOpacity={p.fillOpacity}
                            stroke={p.stroke ?? "none"}
                            strokeWidth={p.strokeWidth}
                            {...commonProps}
                          />
                        );
                      }
                      if (p.kind === "path") {
                        return (
                          <path
                            key={idx}
                            d={p.d}
                            fill={p.fill ?? "none"}
                            fillOpacity={p.fillOpacity}
                            stroke={p.stroke ?? "none"}
                            strokeWidth={p.strokeWidth}
                            strokeOpacity={p.strokeOpacity}
                            strokeDasharray={p.strokeDasharray}
                            {...commonProps}
                          />
                        );
                      }
                      return (
                        <text
                          key={idx}
                          x={p.x}
                          y={p.y}
                          fontFamily={p.fontFamily}
                          fontSize={p.fontSize}
                          fontWeight={p.fontWeight}
                          fill={p.fill}
                          textAnchor={p.anchor ?? "start"}
                          dominantBaseline={p.baseline ?? "alphabetic"}
                          transform={
                            p.rotateDeg
                              ? `rotate(${p.rotateDeg} ${p.x} ${p.y})`
                              : undefined
                          }
                          {...commonProps}
                        >
                          {p.text}
                        </text>
                      );
                    })}

                    {/* Selection highlight ring */}
                    {selectedObj && (
                      <rect
                        className="selectionRing"
                        x={selectedObj.bbox.x - 2}
                        y={selectedObj.bbox.y - 2}
                        width={selectedObj.bbox.w + 4}
                        height={selectedObj.bbox.h + 4}
                        rx={3}
                        fill="none"
                        stroke="#087968"
                        strokeWidth={1.5}
                        strokeDasharray="4,2"
                        pointerEvents="none"
                      />
                    )}
                  </svg>
                </div>
              )}
            </div>

            <div className="graphStatusBar">
              {selectedObj?.rowRef ? (
                <div className="flex items-center gap-2 min-w-0">
                  <span className="truncate">
                    <strong>{selectedObj.label}</strong>
                  </span>
                  <button
                    type="button"
                    className="jumpBtn"
                    onClick={() =>
                      onJumpToCell(
                        selectedObj.rowRef!.tableId,
                        selectedObj.rowRef!.row,
                        selectedObj.rowRef!.col,
                      )
                    }
                  >
                    <Crosshair />
                    Jump to cell (Row {selectedObj.rowRef.row + 1}, Col{" "}
                    {selectedObj.rowRef.col + 1})
                  </button>
                </div>
              ) : hoveredRef ? (
                <span>
                  {hoveredRef.seriesTitle} · Row {hoveredRef.row + 1} ·{" "}
                  {hoveredRef.xLabel} → <strong>{hoveredRef.yValue}</strong>{" "}
                  {hoveredRef.excluded ? "(Excluded) · " : "· "}
                  Double-click point to jump to data row
                </span>
              ) : selectedObj ? (
                <span>Selected: {selectedObj.label}</span>
              ) : (
                <span>
                  Click any axis, series, hook, bracket, or point to inspect ·
                  Double-click a point to jump to its data row
                </span>
              )}

              <div className="ml-auto flex items-center gap-3">
                {scene && scene.warnings.length > 0 && (
                  <span className="warnNote" title={scene.warnings.join("\n")}>
                    <AlertTriangle />
                    {scene.warnings[0]}
                  </span>
                )}
                {scene && (
                  <span>
                    {scene.widthPt} × {scene.heightPt} pt · Vector SVG
                  </span>
                )}
              </div>
            </div>
          </div>

          {showInspector && data && (
            <GraphInspector
              data={data}
              selected={selectedObj}
              onUpdate={handleUpdate}
            />
          )}
        </div>
      </div>
    </article>
  );
}
