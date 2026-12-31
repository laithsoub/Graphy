import { useSheetCommands } from "./commands";
import { useEffect, useRef, useState } from "react";
import {
  Plus,
  Trash2,
  X,
  ChevronLeft,
  ChevronRight,
  PanelsTopLeft,
  FileText,
} from "lucide-react";
import type { DAGNode, Info, Layout, Panel } from "../../../contracts/types";
import {
  isGraphNode,
  isDataNode,
  type Session,
  type GraphDataPayload,
} from "./model";
import { rpc, download, native } from "./bridge";
import { buildVectorScene, sceneToSvgString } from "./graphs/scene";
import { Publish } from "./Publish";

export type Change = (q: Record<string, unknown>) => Promise<boolean>;
type Base = { session: Session; change: Change };
export function SheetList({
  session,
  change,
  active,
  select,
}: Base & { active: string; select: (id: string) => void }) {
  return (
    <>
      {(["info", "layout"] as const).map((kind) => {
        const items = session.document.nodes.filter(
          (n) => n.payload.kind === kind,
        );
        const Icon = kind === "info" ? FileText : PanelsTopLeft;
        const label = kind === "info" ? "Info sheet" : "Layout";
        const payload: Info | Layout =
          kind === "info"
            ? { kind, notes: "", constants: {} }
            : {
                kind,
                width: 595,
                height: 842,
                pages: 1,
                panels: [],
                caption: "",
              };
        return (
          <section key={kind}>
            <button
              className="family"
              aria-label={"New " + label}
              title={"New " + label}
              onClick={() =>
                change({
                  op: "putSheet",
                  title: label + " " + (items.length + 1),
                  payload,
                })
              }
            >
              <Plus />
              <Icon />
              {label}s<span>{items.length}</span>
            </button>
            <div className="sheets">
              {items.map((n) => (
                <button
                  key={n.id}
                  className={n.id === active ? "active" : ""}
                  onClick={() => select(n.id)}
                >
                  <Icon />
                  <span className="truncate">{n.title}</span>
                </button>
              ))}
            </div>
          </section>
        );
      })}
    </>
  );
}

function Notes({ data, save }: { data: Info; save: (v: Info) => void }) {
  const [key, setKey] = useState(""),
    [value, setValue] = useState("");
  return (
    <div className="noteGrid">
      <label>
        Experiment notes
        <textarea
          key={data.notes}
          defaultValue={data.notes}
          placeholder="Methods, observations, sample conditions…"
          onBlur={(e) => {
            if (e.target.value !== data.notes)
              save({ ...data, notes: e.target.value });
          }}
        />
      </label>
      <div>
        <h2>Constants</h2>
        <p>Use a key such as {"{{Batch}}"} in a linked layout caption.</p>
        {Object.entries(data.constants).map(([k, v]) => (
          <div key={k} className="constantRow">
            <strong>{k}</strong>
            <input
              aria-label={k}
              key={v}
              defaultValue={v}
              onBlur={(e) => {
                if (e.target.value !== v)
                  save({
                    ...data,
                    constants: { ...data.constants, [k]: e.target.value },
                  });
              }}
            />
            <button
              aria-label={"Remove " + k}
              onClick={() => {
                const constants = { ...data.constants };
                delete constants[k];
                save({ ...data, constants });
              }}
            >
              <Trash2 />
            </button>
          </div>
        ))}
        <div className="constantRow">
          <input
            aria-label="Key"
            value={key}
            placeholder="Key"
            onChange={(e) => setKey(e.target.value)}
          />
          <input
            aria-label="Value"
            value={value}
            placeholder="Value"
            onChange={(e) => setValue(e.target.value)}
          />
          <button
            aria-label="Add constant"
            disabled={!key.trim() || key.trim() in data.constants}
            onClick={() => {
              save({
                ...data,
                constants: { ...data.constants, [key.trim()]: value },
              });
              setKey("");
              setValue("");
            }}
          >
            <Plus />
          </button>
        </div>
      </div>
    </div>
  );
}
const esc = (v: string) =>
  v.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
type Figure = { width: number; height: number; svg: string };
function pageSvg(
  layout: Layout,
  page: number,
  figures: Record<string, Figure>,
  caption: string,
) {
  const content = layout.panels
    .map((p, i) => {
      if (p.page !== page) return "";
      const fig = figures[p.graph];
      if (!fig) return "";
      const s = Math.min(p.width / fig.width, (p.height - 15) / fig.height);
      const svg = fig.svg
        .slice(
          fig.svg.indexOf(">", fig.svg.indexOf("<svg")) + 1,
          fig.svg.lastIndexOf("</svg>"),
        )
        .replaceAll('id="plot-clip"', 'id="clip' + i + '"')
        .replaceAll(
          'clip-path="url(#plot-clip)"',
          'clip-path="url(#clip' + i + ')"',
        );
      return `<g transform="translate(${p.x} ${p.y})"><text x="0" y="12" font-weight="bold" font-size="12">${esc(p.label)}</text><g transform="translate(${(p.width - s * fig.width) / 2} ${15 + (p.height - 15 - s * fig.height) / 2}) scale(${s})">${svg}</g></g>`;
    })
    .join("");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${layout.width}pt" height="${layout.height}pt" viewBox="0 0 ${layout.width} ${layout.height}" font-family="Arial"><rect width="${layout.width}" height="${layout.height}" fill="#ffffff"/>${content}<text x="20" y="${layout.height - 20}" font-size="11">${esc(caption)}</text></svg>`;
}
const clamp = (v: number, lo: number, hi: number) =>
  Math.min(hi, Math.max(lo, v));
function Composer({
  session,
  data,
  save,
  notify,
  title,
}: Pick<Base, "session"> & {
  data: Layout;
  title: string;
  save: (d: Layout) => void;
  notify: (s: string) => void;
}) {
  const nodes = session.document.nodes;
  const graphs = nodes.filter(isGraphNode);
  const [loadedKey, setLoadedKey] = useState("");
  const [figures, setFigures] = useState<Record<string, Figure>>({});
  const [selected, pick] = useState(0),
    [current, turn] = useState(0),
    [pub, show] = useState(false);
  const page = Math.min(current, data.pages - 1);
  const [moving, move] = useState<Panel>();
  const drag = useRef<{
    x: number;
    y: number;
    scale: number;
    panel: Panel;
    i: number;
    resize: boolean;
  } | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const ids = Array.from(new Set(data.panels.map((p) => p.graph)));
  const status = ids
    .map((id) =>
      [
        id,
        session.nodeStates?.[id]?.status,
        session.nodeStates?.[id]?.generation,
      ].join("/"),
    )
    .join();
  const refreshKey = session.document.revision + ":" + status;
  useEffect(() => {
    let live = true;
    Promise.all(
      ids.map(async (id) => {
        const source = await rpc<GraphDataPayload>({ op: "getGraphData", id });
        const scene = buildVectorScene(source);
        return [
          id,
          {
            width: scene.widthPt,
            height: scene.heightPt,
            svg: sceneToSvgString(scene),
          },
        ] as const;
      }),
    )
      .then((v) => {
        if (live) {
          setFigures(Object.fromEntries(v));
          setLoadedKey(refreshKey);
        }
      })
      .catch((e) => {
        if (live) notify(String(e));
      });
    return () => {
      live = false;
    };
  }, [refreshKey]);
  const update = (patch: Partial<Layout>) => save({ ...data, ...patch });
  const panel =
    data.panels[selected]?.page === page ? data.panels[selected] : undefined;
  const patchPanel = (patch: Partial<Panel>) =>
    update({
      panels: data.panels.map((v, i) =>
        i === selected ? { ...v, ...patch } : v,
      ),
    });
  const info = nodes.find((n) => n.id === data.info)?.payload;
  const caption = data.caption.replace(/\{\{([^{}]+)\}\}/g, (all, k) =>
    info?.kind === "info" && Object.hasOwn(info.constants, k)
      ? info.constants[k]
      : all,
  );
  const preview = moving
    ? {
        ...data,
        panels: data.panels.map((p, i) => (i === selected ? moving : p)),
      }
    : data;
  const svg = pageSvg(preview, page, figures, caption);
  const ready =
    loadedKey === refreshKey &&
    ids.length > 0 &&
    ids.every(
      (id) => figures[id] && session.nodeStates?.[id]?.status === "clean",
    );
  function arrange(
    panels: Panel[],
    width = data.width,
    height = data.height,
    all = false,
  ) {
    const counts = Array.from(
        { length: data.pages },
        (_, i) => panels.filter((p) => p.page === i).length,
      ),
      seen = counts.map(() => 0);
    const grid = panels.map((p) => {
      if (!all && p.page !== page) return p;
      const n = counts[p.page],
        j = seen[p.page]++,
        cols = Math.min(
          n,
          Math.max(1, Math.round(Math.sqrt(((n * width) / height) * 1.35))),
        ),
        rows = Math.ceil(n / cols);
      const w = (width - 26) / cols,
        h = (height - 52) / rows;
      return {
        ...p,
        x: 18 + (j % cols) * w,
        y: 18 + Math.floor(j / cols) * h,
        width: w - 10,
        height: h - 10,
      };
    });
    update({ panels: grid, width, height });
  }
  function add(id: string) {
    const next = [
      ...data.panels,
      {
        graph: id,
        label: String.fromCharCode(65 + (data.panels.length % 26)),
        page,
        x: 0,
        y: 0,
        width: 100,
        height: 100,
      },
    ];
    arrange(next);
    pick(next.length - 1);
  }
  useSheetCommands({
    arrange: () => arrange(data.panels),
    duplicate: () =>
      panel ? add(panel.graph) : notify("Select a graph panel to duplicate."),
    addPage: () => {
      if (data.pages < 64) {
        update({ pages: data.pages + 1 });
        turn(data.pages);
      } else notify("This layout already has 64 pages.");
    },
    publish: () =>
      ready
        ? show(true)
        : notify("Add a graph and wait for it to update before export."),
  });
  return (
    <div className="composition">
      <div className="pageArea">
        <div className="pageBar">
          <button
            aria-label="Previous page"
            disabled={!page}
            onClick={() => turn(page - 1)}
          >
            <ChevronLeft />
          </button>
          <span>
            Page {page + 1} / {data.pages}
          </span>
          <button
            aria-label="Next page"
            disabled={page + 1 === data.pages}
            onClick={() => turn(page + 1)}
          >
            <ChevronRight />
          </button>
          <button
            onClick={() => {
              update({ pages: data.pages + 1 });
              turn(data.pages);
            }}
            disabled={data.pages >= 64}
          >
            + Page
          </button>
          <button
            disabled={data.pages === 1}
            onClick={() => {
              update({
                pages: data.pages - 1,
                panels: data.panels
                  .filter((p) => p.page !== page)
                  .map((p) => (p.page > page ? { ...p, page: p.page - 1 } : p)),
              });
              turn(Math.max(0, page - 1));
            }}
          >
            Remove page
          </button>
          <button
            className="ml-auto"
            disabled={!ready}
            onClick={() => download(svg, title + "-" + (page + 1) + ".svg")}
          >
            SVG
          </button>
          {native && (
            <button disabled={!ready} onClick={() => show(true)}>
              Export
            </button>
          )}
        </div>
        <div
          className="paper"
          ref={stage}
          style={{
            aspectRatio: data.width + "/" + data.height,
            width: "min(95%, " + data.width * 1.15 + "px)",
          }}
          onPointerMove={(e) => {
            const d = drag.current;
            if (!d) return;
            const p = d.panel,
              dx = Math.round((e.clientX - d.x) * d.scale),
              dy = Math.round((e.clientY - d.y) * d.scale);
            move(
              d.resize
                ? {
                    ...p,
                    width: clamp(p.width + dx, 30, data.width - p.x),
                    height: clamp(p.height + dy, 30, data.height - p.y),
                  }
                : {
                    ...p,
                    x: clamp(p.x + dx, 0, data.width - p.width),
                    y: clamp(p.y + dy, 0, data.height - p.height),
                  },
            );
          }}
          onPointerCancel={() => {
            move(undefined);
            drag.current = null;
          }}
          onPointerUp={() => {
            if (drag.current && moving) patchPanel(moving);
            move(undefined);
            drag.current = null;
          }}
        >
          <img
            draggable={false}
            src={"data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg)}
            alt={"Layout page " + (page + 1)}
          />
          {!data.panels.some((p) => p.page === page) && (
            <div className="emptyPaper">
              Add graphs from the panel on the right.
            </div>
          )}
          {preview.panels.map(
            (p, i) =>
              p.page === page && (
                <div
                  key={i}
                  role="button"
                  aria-label={"Panel " + p.label}
                  className={"panelBox " + (i === selected ? "chosen" : "")}
                  style={{
                    left: (p.x / data.width) * 100 + "%",
                    top: (p.y / data.height) * 100 + "%",
                    width: (p.width / data.width) * 100 + "%",
                    height: (p.height / data.height) * 100 + "%",
                  }}
                  onPointerDown={(e) => {
                    e.preventDefault();
                    pick(i);
                    e.currentTarget.setPointerCapture(e.pointerId);
                    drag.current = {
                      x: e.clientX,
                      y: e.clientY,
                      scale: data.width / stage.current!.clientWidth,
                      panel: p,
                      i,
                      resize: (e.target as HTMLElement).tagName === "I",
                    };
                  }}
                >
                  <i />
                </div>
              ),
          )}
        </div>
      </div>
      <div className="layoutControls">
        <h3>Page setup</h3>
        <select
          aria-label="Page size"
          value={data.width + "," + data.height}
          onChange={(e) => {
            const [w, h] = e.target.value.split(",").map(Number);
            arrange(data.panels, w, h, true);
          }}
        >
          <option value="595,842">A4 · Portrait</option>
          <option value="842,595">A4 · Landscape</option>
          <option value="612,792">US Letter</option>
          <option value="792,612">US Letter · Landscape</option>
          <option value="241,340">Journal · 85 mm</option>
          <option value="510,640">Journal · 180 mm</option>
        </select>
        <button onClick={() => arrange(data.panels)}>Arrange this page</button>
        <h3>Add a graph</h3>
        {!graphs.length && <p>First create a graph from a table or result.</p>}
        {graphs.map((g) => (
          <button key={g.id} onClick={() => add(g.id)}>
            <Plus />
            <span className="truncate">{g.title}</span>
          </button>
        ))}
        {panel && (
          <>
            <h3>Selected panel</h3>
            <label>
              Panel label
              <input
                key={panel.label + selected}
                defaultValue={panel.label}
                onBlur={(e) => {
                  if (panel.label !== e.target.value)
                    patchPanel({ label: e.target.value });
                }}
              />
            </label>
            <p>Drag a panel to move it. Drag the corner to resize.</p>
            <button
              className="dangerGhost"
              onClick={() =>
                update({ panels: data.panels.filter((_, i) => i !== selected) })
              }
            >
              Remove panel
            </button>
          </>
        )}
        <h3>Figure caption</h3>
        <select
          aria-label="Linked Info sheet"
          value={data.info ?? ""}
          onChange={(e) => update({ info: e.target.value || null })}
        >
          <option value="">No linked Info sheet</option>
          {nodes
            .filter((n) => n.payload.kind === "info")
            .map((n) => (
              <option key={n.id} value={n.id}>
                {n.title}
              </option>
            ))}
        </select>
        <input
          aria-label="Caption"
          key={data.caption}
          defaultValue={data.caption}
          placeholder="e.g. Batch {{Batch}}"
          onBlur={(e) => {
            if (data.caption !== e.target.value)
              update({ caption: e.target.value });
          }}
        />
        {info?.kind === "info" && <p>{caption}</p>}
      </div>
      {pub && ready && (
        <Publish
          pages={Array.from({ length: data.pages }, (_, i) =>
            pageSvg(data, i, figures, caption),
          )}
          title={title}
          close={() => show(false)}
          notify={notify}
        />
      )}
    </div>
  );
}
export function SheetEditor({
  node,
  change,
  session,
  notify,
}: Base & { node: DAGNode; notify: (s: string) => void }) {
  const save = (payload: Info | Layout) =>
    change({ op: "putSheet", id: node.id, title: node.title, payload });
  return (
    <article className="sheetEditor">
      <div className="titleRow flex items-center">
        <input
          aria-label="Sheet name"
          key={node.title}
          defaultValue={node.title}
          onBlur={(e) => {
            if (e.target.value !== node.title)
              change({ op: "rename", title: e.target.value, id: node.id });
          }}
        />
        <button
          className="ml-auto"
          aria-label="Delete sheet"
          onClick={() => change({ op: "delete", id: node.id })}
        >
          <Trash2 />
        </button>
      </div>
      {node.payload.kind === "info" ? (
        <Notes data={node.payload} save={save} />
      ) : node.payload.kind === "layout" ? (
        <Composer
          session={session}
          data={node.payload}
          title={node.title}
          notify={notify}
          save={save}
        />
      ) : null}
    </article>
  );
}
export function CopyDialog({
  node,
  session,
  change,
  close,
  notify,
}: Base & { node: DAGNode; close: () => void; notify: (msg: string) => void }) {
  const style = isGraphNode(node);
  const list = session.document.nodes.filter(
    (n) => n.id !== node.id && (style ? isGraphNode(n) : isDataNode(n)),
  );
  return (
    <div className="shade">
      <form
        role="dialog"
        aria-label="Copy settings"
        onSubmit={async (e) => {
          e.preventDefault();
          const ids = new FormData(e.currentTarget).getAll("targets");
          if (!ids.length) return;
          if (
            await change(
              style
                ? { op: "copyStyle", source: node.id, targets: ids }
                : { op: "copyPipeline", source: node.id, target: ids[0] },
            )
          ) {
            notify(
              style
                ? "Graph style applied"
                : "Copied pipeline and linked the new results",
            );
            close();
          }
        }}
      >
        <div className="flex items-center">
          <h2>{style ? "Magic · Copy style" : "Wand · Copy pipeline"}</h2>
          <button type="button" className="ml-auto" onClick={close}>
            <X />
          </button>
        </div>
        <p>
          {style
            ? "Choose graphs of the same table type. Apply fonts, colors, plot type, axes and dimensions while retaining each graph’s data and title."
            : "Copy analyses and graphs to a table with matching variable IDs and replicate structure. Results will be recomputed."}
        </p>
        {!list.length && (
          <p>Create another {style ? "graph" : "table"} first.</p>
        )}
        {list.map((n) => (
          <label key={n.id} className="checkRow">
            <input
              type={style ? "checkbox" : "radio"}
              name="targets"
              value={n.id}
            />
            {n.title}
          </label>
        ))}
        <button className="primary" disabled={!list.length}>
          {style ? "Apply style" : "Copy pipeline"}
        </button>
      </form>
    </div>
  );
}
