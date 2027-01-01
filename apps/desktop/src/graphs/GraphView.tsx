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
  Maximize2,
  Minus,
  PanelRight,
  Plus,
  XCircle,
} from "lucide-react";
import { CopyDialog } from "../Sheets";
import { OfficeDialog, sendToOffice, type Destination } from "../Office";
import { Publish } from "../Publish";
import { native, rpc, saveText } from "../bridge";
import type {
  GraphDataPayload,
  GraphDefinition,
  GraphNode,
  Input,
  Session,
} from "../model";
import type { Drawing, DrawingKind } from "../model";
import { GraphInspector } from "./GraphInspector";
import { Shape } from "./Shape";
import { DrawingBar } from "./DrawingBar";
import { draw, moved, newDrawing, pValues } from "./drawings";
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
  onRename: (id: string, title: string) => void;
  notify: (msg: string) => void;
};

export function GraphView({
  node,
  session,
  change,
  onSelectNode,
  onJumpToCell,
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
  const svgRef = useRef<SVGSVGElement>(null);
  // Drawing tool in hand, and the drawing being made or moved until the graph has stored it.
  const [pen, setPen] = useState<DrawingKind>();
  const [live, setLive] = useState<Drawing>();
  const drag = useRef<{ x: number; y: number; from: Drawing; part: "new" | "all" | "start" | "end" } | null>(null);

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

  useEffect(() => setLive(undefined), [data]);
  const drawings = data?.definition.drawings ?? [];
  const chosen = drawings.find((d) => "drawing:" + d.id === selectedId);

  const selectedObj: SelectableObject | null = useMemo(() => {
    if (!scene || !selectedId) return null;
    return scene.objects.find((o) => o.id === selectedId) ?? null;
  }, [scene, selectedId]);

  const handleUpdate = async (
    nextDef: GraphDefinition,
    nextInputs?: Input[],
  ): Promise<boolean> => {
    // Shown at once, so that a quick second change builds on the first instead of undoing it.
    const before = data;
    setData((d) => d && { ...d, definition: nextDef });
    const saved = await change({
      op: "updateGraph",
      id: node.id,
      definition: nextDef,
      ...(nextInputs ? { inputs: nextInputs } : {}),
    });
    if (!saved) setData(before);
    return saved;
  };

  const setDrawings = (next: Drawing[]) =>
    data ? handleUpdate({ ...data.definition, drawings: next }) : Promise.resolve(false);
  const patchDrawing = (id: string, patch: Partial<Drawing>) =>
    void setDrawings(drawings.map((d) => (d.id === id ? { ...d, ...patch } : d)));
  function removeSelected() {
    if (!data || !selectedObj) return false;
    const def = data.definition;
    if (chosen) void setDrawings(drawings.filter((d) => d.id !== chosen.id));
    else if (selectedObj.bracketId) {
      const gone = def.brackets.find((b) => b.id === selectedObj.bracketId);
      void handleUpdate(
        { ...def, brackets: def.brackets.filter((b) => b !== gone) },
        data.inputs.filter((i) => !gone?.resultSlot || i.slot !== gone.resultSlot),
      );
    } else if (selectedObj.hookId) {
      const gone = def.scalarHooks.find((h) => h.id === selectedObj.hookId);
      void handleUpdate(
        { ...def, scalarHooks: def.scalarHooks.filter((h) => h !== gone) },
        data.inputs.filter((i) => i.slot !== gone?.slot),
      );
    } else if (selectedObj.kind === "guide") {
      if (selectedObj.guideId) void handleUpdate({ ...def, guides: def.guides?.filter((g) => g.id !== selectedObj.guideId) });
      else void handleUpdate({ ...def, showGuides: false });
    } else if (selectedObj.kind === "title") void handleUpdate({ ...def, title: "" });
    else if (selectedObj.kind === "legend") void handleUpdate({ ...def, showLegend: false });
    else return false;
    setSelectedId(null);
    return true;
  }
  /** Pointer position as fractions of the figure. */
  function spot(e: React.PointerEvent): [number, number] {
    const box = svgRef.current!.getBoundingClientRect();
    return [(e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height];
  }
  function grab(e: React.PointerEvent, from: Drawing, part: "new" | "all" | "start" | "end") {
    if (e.button !== 0) return;
    const [x, y] = spot(e);
    drag.current = { x, y, from, part };
    svgRef.current!.setPointerCapture(e.pointerId);
  }
  function dragTo(e: React.PointerEvent) {
    const d = drag.current;
    if (!d) return;
    const [x, y] = spot(e);
    if (d.part === "all") {
      if (Math.hypot(x - d.x, y - d.y) > 0.004 || live) setLive(moved(d.from, x - d.x, y - d.y));
      return;
    }
    const at = (v: number) => Math.min(1, Math.max(0, v));
    let [ex, ey] = [at(x), at(y)];
    const [ox, oy] = d.part === "start" ? [d.from.x2, d.from.y2] : [d.from.x1, d.from.y1];
    // Shift keeps lines straight and boxes square.
    if (e.shiftKey && scene) {
      const [w, h] = [scene.widthPt, scene.heightPt];
      const [dx, dy] = [(ex - ox) * w, (ey - oy) * h];
      if (d.from.kind === "rectangle" || d.from.kind === "ellipse") {
        const side = Math.min(Math.abs(dx), Math.abs(dy));
        ex = ox + (Math.sign(dx) * side) / w;
        ey = oy + (Math.sign(dy) * side) / h;
      } else if (Math.abs(dx) > Math.abs(dy)) ey = oy;
      else ex = ox;
    }
    setLive(d.part === "start" ? { ...d.from, x1: ex, y1: ey } : { ...d.from, x2: ex, y2: ey });
  }
  async function drop(e: React.PointerEvent) {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.part === "new") {
      const [x, y] = spot(e);
      const last = live ?? { ...d.from, x2: x, y2: y };
      const made = newDrawing(d.from.kind, [last.x1, last.y1], [last.x2, last.y2]);
      setPen(undefined);
      setLive(made);
      if (await setDrawings([...drawings, made])) setSelectedId("drawing:" + made.id);
      else setLive(undefined);
      return;
    }
    if (live && !(await setDrawings(drawings.map((x) => (x.id === live.id ? live : x))))) setLive(undefined);
  }
  function addPValues() {
    if (!data) return;
    const found = pValues(data);
    if (typeof found === "string") return notify(found);
    void handleUpdate(found.definition, found.inputs).then(
      (ok) => ok && notify(`Added ${found.count} comparison${found.count > 1 ? "s" : ""}. They follow the result.`),
    );
  }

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
  async function send(to: Destination) {
    if (!ready) {
      notify("Wait for the graph to finish updating.");
      return;
    }
    try {
      notify(await sendToOffice(session, node, to));
    } catch (e) {
      notify(String(e));
    }
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (document.querySelector("dialog[open]")) return;
      const typing =
        e.target instanceof HTMLElement &&
        e.target.closest("input,textarea,select,[contenteditable]");
      if (e.key === "Escape") {
        setDialog(undefined);
        setPen(undefined);
        if (!typing) setSelectedId(null);
      }
      if (!typing && !dialog && !document.querySelector('[role="dialog"]')) {
        if (e.key === "Delete" || e.key === "Backspace") {
          if (removeSelected()) e.preventDefault();
          return;
        }
        const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
        if (step && chosen && scene) {
          e.preventDefault();
          const by = e.shiftKey ? 10 : 1;
          const next = moved(chosen, (step[0] * by) / scene.widthPt, (step[1] * by) / scene.heightPt);
          patchDrawing(chosen.id, next);
          return;
        }
      }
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
      void send("clipboard");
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
    copy: () => send("clipboard"),
    office: () => (ready ? setDialog("office") : notify("Wait for the graph to finish updating.")),
    powerpoint: () => send("powerpoint"),
    word: () => send("word"),
    style: () => setDialog("style"),
    pValues: addPValues,
    draw: (kind) => {
      setSelectedId(null);
      setPen((p) => (p === kind ? undefined : (kind as DrawingKind)));
    },
    svg: () => exportSvg(),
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
  // A point of a result leads to its results sheet. One of a table leads to its cell.
  const jump = (ref: RowRef) =>
    data?.schemaKind === "result" ? onSelectNode(data.sourceId) : onJumpToCell(ref.tableId, ref.row, ref.col);
  const exportSvg = () => {
    if (!scene) return;
    const svg = sceneToSvgString(scene);
    saveText(svg, node.title || "Graph", "svg").then(
      (name) => name && notify(`Saved ${name}`),
      (e) => notify(String(e)),
    );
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
            pen={pen}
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
      {dialog === "office" && ready && (
        <OfficeDialog
          session={session}
          node={node}
          close={() => setDialog(undefined)}
          notify={notify}
        />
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
                  ? "Its data or result failed"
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
            aria-pressed={showInspector}
            onClick={() => setShowInspector((v) => !v)}
          >
            <PanelRight />
            Format
          </button>
        </div>
      </div>

      <div className="sheet graphSheet">
        <div className="graphSplit">
          <div className="graphMain">
            {chosen && (
              <DrawingBar
                key={chosen.id}
                drawing={chosen}
                change={(patch) => patchDrawing(chosen.id, patch)}
                copy={() => {
                  const twin = { ...moved(chosen, 0.03, 0.03), id: newDrawing("line", [0, 0], [1, 1]).id };
                  void setDrawings([...drawings, twin]).then(() => setSelectedId("drawing:" + twin.id));
                }}
                front={() => void setDrawings([...drawings.filter((d) => d !== chosen), chosen])}
                remove={removeSelected}
              />
            )}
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
                    ref={svgRef}
                    className={"graphSvg" + (pen ? " drawing" : "")}
                    onPointerDown={(e) => {
                      if (!pen) return;
                      e.preventDefault();
                      const [x, y] = spot(e);
                      grab(e, { ...newDrawing(pen, [x, y], [x, y]), x2: x, y2: y }, "new");
                    }}
                    onPointerMove={dragTo}
                    onPointerUp={(e) => void drop(e)}
                    onPointerCancel={() => {
                      drag.current = null;
                      setLive(undefined);
                    }}
                    onClick={(e) => {
                      // The click that ends a drawing must not clear its selection.
                      if (pen || live) e.stopPropagation();
                    }}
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
                      if (live && p.objectId === "drawing:" + live.id) return null;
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
                        style: pen
                          ? { pointerEvents: "none" as const }
                          : interactive
                            ? { cursor: p.objectKind === "drawing" ? "move" : "pointer" }
                            : undefined,
                        onPointerDown:
                          p.objectKind === "drawing"
                            ? (e: React.PointerEvent) => {
                                const target = drawings.find((d) => "drawing:" + d.id === p.objectId);
                                if (!target || pen) return;
                                e.preventDefault();
                                (document.activeElement as HTMLElement | null)?.blur?.();
                                setSelectedId(p.objectId!);
                                grab(e, target, "all");
                              }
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
                              jump(rowRef);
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

                      return <Shape key={idx} p={p} {...commonProps} />;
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
                    {live &&
                      draw(
                        { ...data!.definition, drawings: [live] },
                        scene.widthPt,
                        scene.heightPt,
                      ).primitives.map((p, i) => <Shape key={"live" + i} p={p} pointerEvents="none" />)}
                    {chosen &&
                      !live &&
                      !pen &&
                      chosen.kind !== "text" &&
                      (["start", "end"] as const).map((part) => (
                        <circle
                          key={part}
                          className="drawHandle"
                          data-handle={part}
                          cx={(part === "start" ? chosen.x1 : chosen.x2) * scene.widthPt}
                          cy={(part === "start" ? chosen.y1 : chosen.y2) * scene.heightPt}
                          r={4}
                          onPointerDown={(e) => {
                            e.stopPropagation();
                            grab(e, chosen, part);
                          }}
                          onClick={(e) => e.stopPropagation()}
                        />
                      ))}
                  </svg>
                </div>
              )}
            </div>

            <div className="graphStatusBar">
              {pen ? (
                <span>
                  {pen === "text"
                    ? "Click where the text should go."
                    : `Drag to draw. Hold Shift to keep it straight.`}{" "}
                  Esc to stop.
                </span>
              ) : selectedObj?.rowRef ? (
                <div className="flex items-center gap-2 min-w-0">
                  <span className="truncate">
                    <strong>{selectedObj.label}</strong>
                  </span>
                  <button
                    type="button"
                    className="jumpBtn"
                    onClick={() => jump(selectedObj.rowRef!)}
                  >
                    <Crosshair />
                    {data?.schemaKind === "result"
                      ? "Open the results"
                      : `Jump to cell (Row ${selectedObj.rowRef.row + 1}, Col ${selectedObj.rowRef.col + 1})`}
                  </button>
                </div>
              ) : hoveredRef ? (
                <span>
                  {data?.schemaKind === "result" ? (
                    scene?.objects.find((o) => o.rowRef === hoveredRef)?.label
                  ) : (
                    <>
                      {hoveredRef.seriesTitle} · Row {hoveredRef.row + 1} ·{" "}
                      {hoveredRef.xLabel} → <strong>{hoveredRef.yValue}</strong>{" "}
                      {hoveredRef.excluded ? "(Excluded) · " : "· "}
                      Double-click point to jump to data row
                    </>
                  )}
                </span>
              ) : selectedObj ? (
                <span>
                  {selectedObj.label}
                  {["drawing", "bracket", "hook", "title", "legend", "guide"].includes(selectedObj.kind) &&
                    " · Delete removes it"}
                </span>
              ) : (
                <span>
                  Click anything to format it. Double-click a point to see its row.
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
                    {scene.widthPt} × {scene.heightPt} pt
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
