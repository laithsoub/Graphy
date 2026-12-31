import { useState } from "react";
import { Calculator, ChartNoAxesCombined, ChevronRight, LayoutGrid, Plus, Presentation, Table2, type LucideIcon } from "lucide-react";
import type { DAGNode } from "./model";
import { Pop, tool } from "./Ribbon";

/** Every sheet that depends on `id`, in project order. */
export function followers(nodes: DAGNode[], id: string): DAGNode[] {
  const found = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const n of nodes)
      if (!found.has(n.id) && n.inputs.some((i) => i.slot !== "info" && found.has(i.source))) {
        found.add(n.id);
        grew = true;
      }
  }
  return nodes.filter((n) => n.id !== id && found.has(n.id));
}

/** The data table a sheet comes from. */
export function tableOf(nodes: DAGNode[], sheet?: DAGNode): DAGNode | undefined {
  const seen = new Set<string>();
  let row = sheet ? [sheet] : [];
  while (row.length) {
    const table = row.find((n) => n.payload.kind === "data");
    if (table) return table;
    row.forEach((n) => seen.add(n.id));
    const next = new Set(row.flatMap((n) => n.inputs.filter((i) => i.slot !== "info").map((i) => i.source)));
    row = nodes.filter((n) => next.has(n.id) && !seen.has(n.id));
  }
}

type Props = {
  nodes: DAGNode[];
  sheet: DAGNode;
  select: (n: DAGNode) => void;
  analyze: () => void;
  graph: () => void;
  layout: (graphs: string[]) => void;
  /** Opens the Office dialog for a graph or layout. Absent outside the desktop app. */
  send?: (n: DAGNode) => void;
};
/** Where this sheet stands on the way from numbers to a slide, and what comes next. */
export function Flow({ nodes, sheet, select, analyze, graph, layout, send }: Props) {
  const table = tableOf(nodes, sheet);
  const [, redraw] = useState(0);
  if (!table) return null;
  const after = followers(nodes, table.id);
  // One entry for each analysis, not for each of its result tabs.
  const results = after
    .filter((n) => n.payload.kind === "analysis" && n.inputs.some((i) => i.source === table.id))
    .flatMap((a) => {
      const tabs = nodes.filter((n) => n.payload.kind === "result" && n.inputs.some((i) => i.source === a.id));
      const open = tabs.find((t) => t.id === sheet.id) ?? tabs[0];
      return open ? [{ node: open, title: a.title }] : [];
    });
  const of = (kind: string) =>
    after.filter((n) => n.payload.kind === kind).map((node) => ({ node, title: node.title }));
  const graphs = of("graph");
  const layouts = of("layout");
  const drawn = sheet.payload.kind === "graph" || sheet.payload.kind === "layout" ? sheet : (layouts.at(-1) ?? graphs.at(-1))?.node;
  const steps: { name: string; icon: LucideIcon; list: { node: DAGNode; title: string }[]; empty: string; add?: () => void; plus?: string }[] = [
    { name: "Data", icon: Table2, list: [{ node: table, title: table.title }], empty: "" },
    { name: "Results", icon: Calculator, list: results, empty: "Analyze", add: analyze, plus: "New analysis" },
    { name: "Graph", icon: ChartNoAxesCombined, list: graphs, empty: "Make a graph", add: graph, plus: "New graph" },
    {
      name: "Layout",
      icon: LayoutGrid,
      list: layouts,
      empty: "Arrange a page",
      add: graphs.length ? () => layout(graphs.map((g) => g.node.id)) : undefined,
      plus: "New layout",
    },
  ];
  // The first empty step is what most people want next.
  const next = steps.find((s) => !s.list.length && s.add)?.name;
  return (
    <nav className="flow" aria-label="Steps from data to slide" onClick={() => redraw((n) => n + 1)}>
      {steps.map((s, i) => {
        const here = s.list.find((x) => x.node.id === sheet.id);
        const shown = here ?? s.list.at(-1);
        return (
          <div key={s.name} className={"flowStep" + (here ? " here" : "") + (s.name === next ? " next" : "")}>
            {i > 0 && <ChevronRight className="arrow" />}
            {!shown ? (
              <button
                type="button"
                className="flowAdd"
                disabled={!s.add}
                aria-label={"Next step: " + s.empty}
                title={s.add ? s.empty : "Make a graph first"}
                onClick={s.add}
              >
                <Plus />
                {s.empty}
              </button>
            ) : (
              <>
                {s.list.length === 1 ? (
                  <button type="button" title={shown.title} aria-current={here ? "page" : undefined} onClick={() => select(shown.node)}>
                    <s.icon />
                    <span>{s.name}</span>
                  </button>
                ) : (
                  <Pop t={tool(`${s.name}: ${s.list.length} sheets`, s.icon, () => {}, { short: `${s.name} (${s.list.length})` })}>
                    {(close) => (
                      <div className="listPanel">
                        {s.list.map((x) => (
                          <button
                            key={x.node.id}
                            type="button"
                            aria-pressed={x.node.id === sheet.id}
                            onClick={() => {
                              close();
                              select(x.node);
                            }}
                          >
                            {x.title}
                          </button>
                        ))}
                      </div>
                    )}
                  </Pop>
                )}
                {s.plus && s.add && (
                  <button type="button" className="flowPlus" title={s.plus} aria-label={s.plus} onClick={s.add}>
                    <Plus />
                  </button>
                )}
              </>
            )}
          </div>
        );
      })}
      {send && (
        <div className="flowStep">
          <ChevronRight className="arrow" />
          <button type="button" className="flowAdd" disabled={!drawn} title={drawn ? "PowerPoint, Word or clipboard" : "Make a graph first"} onClick={() => drawn && send(drawn)}>
            <Presentation />
            Send to Office
          </button>
        </div>
      )}
    </nav>
  );
}
