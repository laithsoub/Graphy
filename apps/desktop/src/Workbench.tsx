import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  ArrowDownAZ,
  ArrowUpAZ,
  Ban,
  BetweenHorizontalEnd,
  BetweenHorizontalStart,
  BetweenVerticalStart,
  BookOpen,
  Calculator,
  ChartLine,
  ChartNoAxesCombined,
  ChartSpline,
  ChevronDown,
  ClipboardList,
  ClipboardPaste,
  ClipboardPen,
  Columns3,
  Copy,
  Eraser,
  FileOutput,
  FilePlus2,
  FileSpreadsheet,
  FileText,
  Filter,
  FlaskConical,
  FolderOpen,
  FunctionSquare,
  LayoutDashboard,
  LayoutGrid,
  Link2,
  MessageSquarePlus,
  NotebookPen,
  PanelLeft,
  PenLine,
  Plus,
  Presentation,
  Printer,
  Redo2,
  RefreshCw,
  Save,
  Scale,
  Scissors,
  Search,
  Settings,
  Sigma,
  SquareFunction,
  SquareStack,
  Table2,
  TableColumnsSplit,
  TableRowsSplit,
  Trash2,
  Undo2,
  WandSparkles,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import type { DAGNode } from "../../../contracts/types";
import { analysesFor, isDataNode, isDerivedDataNode, type PlotType } from "./model";
import { native } from "./bridge";
import { sendCommand as emit } from "./commands";
import { Big, Group, Pop, Small, Stack, stacks, tool, type Tool } from "./Ribbon";
import { Flow, tableOf } from "./Flow";
import { PlotPicker } from "./graphs/PlotPicker";
import { plotsFor } from "./graphs/drawings";
import { Feedback } from "./Feedback";
import type { DataToolTab } from "./DataToolsModal";
import logo from "../graphy.svg";

type Props = {
  nodes: DAGNode[];
  active?: DAGNode;
  select: (n: DAGNode) => void;
  title: string;
  status: string;
  rename: () => void;
  toggle: () => void;
  create: () => void;
  open: () => void;
  openTemplate: () => void;
  duplicateFamily?: () => void;
  save: () => void;
  saveAs?: () => void;
  importData: () => void;
  exportData: () => void;
  undo?: () => void;
  redo?: () => void;
  table: () => void;
  /** These act on the given table, whichever sheet is open. */
  graph: (table: string, type?: PlotType) => void;
  analyze: (table: string, op?: string) => void;
  tools: (tab: DataToolTab) => void;
  wand: () => void;
  plotFunction: () => void;
  settings: () => void;
  guide: () => void;
  help: () => void;
  info: () => void;
  layout: (graphs?: string[]) => void;
  remove: () => void;
  children: ReactNode;
};
const names: Record<string, string> = {
  data: "Data table",
  info: "Info sheet",
  result: "Results",
  graph: "Graph",
  layout: "Layout",
};
const sections = ["data", "info", "result", "graph", "layout"];
function family(nodes: DAGNode[], id: string) {
  const ids = new Set([id]);
  // Only follow upstream paths before descending, so sibling sheets stay in scope.
  for (const upstream of [true, false]) {
    let changed = true;
    while (changed) {
      changed = false;
      for (const n of nodes)
        for (const edge of n.inputs) {
          const from = upstream ? n.id : edge.source,
            to = upstream ? edge.source : n.id;
          if (ids.has(from) && !ids.has(to)) {
            ids.add(to);
            changed = true;
          }
        }
    }
  }
  return ids;
}

export function Workbench(p: Props) {
  const [menu, openMenu] = useState(""),
    [picker, find] = useState(""),
    [query, search] = useState(""),
    [feedback, report] = useState(false);
  const [previous, remember] = useState(""),
    last = useRef(p.active?.id);
  const bar = useRef<HTMLDivElement>(null);
  const sheet = p.active,
    kind = sheet?.payload.kind || "",
    data = kind === "data",
    graph = kind === "graph",
    layout = kind === "layout",
    result = kind === "result";
  const ordered = sections.flatMap((kind) =>
    p.nodes.filter((n) => n.payload.kind === kind),
  );
  const current = ordered.findIndex((n) => n.id === sheet?.id);
  useEffect(() => {
    if (last.current !== sheet?.id) {
      remember(last.current ?? "");
      last.current = sheet?.id;
    }
  }, [sheet?.id]);
  const go = (node?: DAGNode) => {
    if (node) {
      find("");
      p.select(node);
    }
  };
  const choose = (mode: string) => {
    find(mode);
    search("");
  };
  const table = tableOf(p.nodes, sheet);
  const source = table && isDataNode(table) ? table : undefined;
  const schema = source?.payload.table.schema.kind;
  const locked = data && source ? isDerivedDataNode(source) : false;
  // Tools that change cells rest while a calculated table is open.
  const cell = (run: () => unknown) => (locked ? undefined : run);
  const analyzeNow = source && ((op?: string) => p.analyze(source.id, op));

  const prev = tool("Previous sheet", ArrowLeft, current > 0 ? () => go(ordered[current - 1]) : undefined);
  const next = tool(
    "Next sheet",
    ArrowRight,
    current >= 0 && current + 1 < ordered.length ? () => go(ordered[current + 1]) : undefined,
  );
  const lookup = tool("Find a sheet", Search, () => choose("Search sheets"));
  const links = tool("Linked sheets", Link2, sheet ? () => choose("Linked sheets") : undefined);
  const back = ordered.find((n) => n.id === previous);
  const ping = tool("Back to the last sheet", ArrowLeftRight, back && (() => go(back)));
  const newFile = tool("New project", FilePlus2, p.create);
  const open = tool("Open", FolderOpen, p.open, { key: "Ctrl+O" });
  const save = tool("Save project", Save, p.save, { key: "Ctrl+S", cls: "save" });
  const print = tool("Print current view", Printer, () => window.print());
  const undo = tool("Undo", Undo2, p.undo, { key: "Ctrl+Z" });
  const redo = tool("Redo", Redo2, p.redo, { key: "Ctrl+Y" });
  const importData = tool("Import data", FileSpreadsheet, p.importData, { short: "Import", hint: "CSV, Excel and Prism files" });
  const cut = tool("Cut", Scissors, cell(() => emit("cut")));
  const copy = tool(graph ? "Copy graph" : layout ? "Copy page" : "Copy", Copy, () => emit("copy"), {
    key: "Ctrl+C",
    hint: graph || layout ? "Paste it into Office, then double-click it to edit." : undefined,
  });
  const paste = tool("Paste", ClipboardPaste, cell(() => emit("paste")), { key: "Ctrl+V" });
  const transpose = tool("Paste transposed", Columns3, cell(() => emit("transpose")), {
    short: "Transposed",
    hint: "Rows become columns",
  });
  const special = tool("Paste special…", ClipboardPen, cell(() => emit("pasteSpecial")));
  const zoom = [
    tool("Zoom in", ZoomIn, () => emit("in")),
    tool("Zoom out", ZoomOut, () => emit("out")),
    tool("Actual size", Search, () => emit("actual")),
  ];
  const rows = [
    tool("Insert row above", BetweenHorizontalStart, cell(() => emit("insertRow")), { short: "Insert above" }),
    tool("Insert row below", BetweenHorizontalEnd, cell(() => emit("insertRowBelow")), { short: "Insert below" }),
    tool("Delete selected rows", TableRowsSplit, cell(() => emit("deleteRows")), { short: "Delete" }),
  ];
  const addRows = tool("Add 20 rows at the end", ArrowDownToLine, cell(() => emit("addRows")));
  const single = schema === "partsOfWhole";
  const sets = [
    tool("Insert data set", BetweenVerticalStart, single ? undefined : cell(() => emit("insertDataSet")), {
      short: "Insert",
      hint: "Adds one before the selected data set.",
    }),
    tool("Rename data set", PenLine, () => emit("renameDataSet"), { short: "Rename" }),
    tool("Delete selected data sets", TableColumnsSplit, single ? undefined : cell(() => emit("deleteDataSet")), {
      short: "Delete",
    }),
  ];
  const addSet = tool("Insert data set after", BetweenVerticalStart, single ? undefined : cell(() => emit("insertDataSetRight")));
  const cells = [
    tool("Exclude or include", Ban, cell(() => emit("exclude")), {
      short: "Exclude",
      key: "Ctrl+E",
      hint: "Excluded values stay visible but are not used.",
    }),
    tool("Sort smallest first", ArrowDownAZ, cell(() => emit("sortUp")), { short: "Sort up", hint: "Sorts rows by the selected column." }),
    tool("Sort largest first", ArrowUpAZ, cell(() => emit("sortDown")), { short: "Sort down", hint: "Sorts rows by the selected column." }),
    tool("Find and replace", Search, () => emit("find"), { short: "Find", key: "Ctrl+F" }),
    tool("Clear selection", Eraser, cell(() => emit("clear")), { short: "Clear", key: "Delete" }),
    ...(schema === "multipleVariables"
      ? [tool("Calculated column", SquareFunction, cell(() => emit("calculate")), { short: "Formula" })]
      : []),
  ];
  const select = [
    tool("Select all", Table2, () => emit("all"), { key: "Ctrl+A" }),
    tool("Select row", TableRowsSplit, () => emit("row")),
    tool("Select column", TableColumnsSplit, () => emit("column")),
  ];
  const prepare = [
    tool("Transform values", Sigma, () => p.tools("transform"), { short: "Transform", hint: "Logarithm, square root, your own formula" }),
    tool("Normalize, convert, transpose…", Scale, () => p.tools("process"), {
      short: "Normalize…",
      hint: "Also unit conversion, fractions of the total, row means and thinning out rows",
    }),
    tool("Filter rows", Filter, () => p.tools("filter"), { short: "Filter" }),
    tool("Change table shape", Columns3, () => p.tools("reshape"), { short: "Reshape", hint: "Between wide and long tables" }),
  ];
  const simulate = tool("Simulate new data", FlaskConical, () => p.tools("simulate"), { short: "Simulate", hint: "A new table of made-up values" });
  const plotFunction = tool("Plot a function", FunctionSquare, p.plotFunction, { short: "Function", hint: "Draws y = f(x)" });
  const analyze = tool("Analyze", Calculator, analyzeNow && (() => analyzeNow()), {
    cls: "analyzeBtn",
    hint: "Choose from every analysis for this table.",
  });
  const methods = (schema ? analysesFor(schema) : []).map((a, i) => ({
    common: a.common,
    ...tool(a.title, [ChartLine, ChartSpline, Sigma, FlaskConical][i % 4], analyzeNow && (() => analyzeNow(a.operation)), {
      hint: a.summary,
    }),
  }));
  const quick = methods.filter((m) => m.common).slice(0, 6);
  const newGraph = tool(
    "New graph",
    ChartNoAxesCombined,
    result ? () => emit("resultGraph") : source && (() => p.graph(source.id)),
    { cls: "graphBtn" },
  );
  const wand = tool("Repeat this analysis on another table", WandSparkles, data ? p.wand : undefined);
  const duplicate = tool("Duplicate with empty data", SquareStack, p.duplicateFamily, {
    hint: "Copies the table with its analyses and graphs, ready for new numbers.",
  });
  const configure = tool("Change settings", Settings, () => emit("configure"));
  const resultTools = [
    tool("Recompute", RefreshCw, () => emit("rerun")),
    tool("Go to the data", Table2, source && (() => go(source))),
    tool("Delete this analysis", Trash2, p.remove, { short: "Delete" }),
  ];
  const resultFiles = [
    tool("Copy result tables", Copy, () => emit("copyResult"), { short: "Copy tables" }),
    tool("Save result tables as CSV", FileOutput, () => emit("saveResult"), { short: "Save as CSV" }),
  ];
  const tabs = [
    tool("Next results tab", ArrowRight, () => emit("nextTab"), { short: "Next tab" }),
    tool("Previous results tab", ArrowLeft, () => emit("previousTab"), { short: "Previous tab" }),
  ];
  const arrange = [
    tool("Arrange panels", LayoutGrid, () => emit("arrange"), { hint: "Lines up every graph on this page." }),
    tool("Duplicate panel", SquareStack, () => emit("duplicate")),
    tool("Add a page", Plus, () => emit("addPage")),
  ];
  const exportFile = tool("Export to a file…", FileOutput, data ? p.exportData : native ? () => emit("publish") : () => emit("svg"), {
    short: "Export",
    hint: data ? "CSV, Excel and Prism" : "PDF, PNG, TIFF, SVG and EMF",
  });
  const office = [
    tool("Send to PowerPoint", Presentation, () => emit("powerpoint"), {
      short: "PowerPoint",
      cls: "ppt",
      hint: "Double-click it there to edit it in Graphy.",
    }),
    tool("Send to Word", FileText, () => emit("word"), {
      short: "Word",
      cls: "word",
      hint: "Double-click it there to edit it in Graphy.",
    }),
  ];
  const officeMore = tool("More ways to send…", Presentation, () => emit("office"), { short: "More…", hint: "As a Prism object or a picture" });
  const drawn = graph || layout;
  const insert = [
    tool("New data table", Table2, p.table, { short: "Data table" }),
    tool("New info sheet", NotebookPen, p.info, { short: "Info sheet" }),
    tool("New layout", LayoutDashboard, () => p.layout(), { short: "Layout" }),
  ];
  const feedbackTool = tool("Feedback", MessageSquarePlus, () => report(true));
  const settings = tool("Settings", Settings, p.settings);
  const remove = tool("Delete this sheet", Trash2, sheet && p.remove);
  const drawTools = (["text", "line", "arrow", "rectangle", "ellipse", "bracket"] as const).map((k) =>
    tool("Draw " + k, PenLine, () => emit("draw", k)),
  );
  const groups: Record<string, Tool[]> = {
    File: [
      newFile,
      open,
      tool("Open as template…", FolderOpen, p.openTemplate),
      save,
      ...(p.saveAs ? [tool("Save as…", Save, p.saveAs, { key: "Ctrl+Shift+S" })] : []),
      ...(native ? [importData] : []),
      ...(data || drawn ? [exportFile] : result ? resultFiles.slice(1) : []),
      ...(drawn && native ? [...office, officeMore] : []),
      print,
      tool("Rename project…", ClipboardPen, p.rename),
      settings,
    ],
    Edit: [
      undo,
      redo,
      ...(data ? [cut, copy, paste, transpose, special] : drawn && native ? [copy] : result ? resultFiles.slice(0, 1) : []),
      ...(data ? [...select, ...cells] : []),
      remove,
    ],
    View: [
      tool("Show or hide the sheet list", PanelLeft, p.toggle),
      lookup,
      links,
      prev,
      next,
      ping,
      ...(result ? tabs : []),
      ...(data || graph ? zoom : []),
    ],
    Insert: [
      ...insert,
      newGraph,
      ...(data ? [...rows.slice(0, 2), addRows, sets[0], addSet] : []),
      ...(graph ? drawTools : []),
      simulate,
      plotFunction,
    ],
    Change: data
      ? [...prepare, ...sets.slice(1), rows[2], wand, duplicate]
      : result
        ? [configure, ...resultTools]
        : graph
          ? [
              tool("Titles and size", ChartSpline, () => emit("plot")),
              tool("Axes", ChartLine, () => emit("axes")),
              tool("Data sets", Columns3, () => emit("series")),
              tool("Results on the graph", Sigma, () => emit("annotations")),
              tool("Add P values", Sigma, () => emit("pValues")),
              tool("Copy style to other graphs", WandSparkles, () => emit("style")),
            ]
          : layout
            ? arrange
            : [],
    Analyze: [analyze, ...methods],
    Window: [lookup, links, ...ordered.map((n) => tool(n.title, FileText, () => go(n)))],
    Help: [
      tool("User guide", BookOpen, p.guide, { key: "F1" }),
      tool("Keyboard shortcuts", ClipboardList, p.help),
      feedbackTool,
    ],
  };
  const run = (t: Tool) => {
    openMenu("");
    t.run?.();
  };
  const menuNames = Object.keys(groups);
  useEffect(() => {
    const outside = (e: Event) => {
      if (!bar.current?.contains(e.target as Node)) openMenu("");
    };
    const key = (e: KeyboardEvent) => {
      if (feedback || e.isComposing) return;
      const take = () => {
        e.preventDefault();
        e.stopImmediatePropagation();
      };
      if (picker) {
        if (e.key === "Escape") {
          take();
          find("");
        }
        return;
      }
      if (document.querySelector(".shade,.tourCard[role=dialog],dialog[open]"))
        return;
      if (e.key === "Escape" && menu) {
        take();
        openMenu("");
        return;
      }
      if (
        menu &&
        ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)
      ) {
        take();
        const buttons = Array.from(
          bar.current!.querySelectorAll<HTMLButtonElement>(
            ".menuPopup button:not(:disabled)",
          ),
        );
        if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
          openMenu(
            menuNames[
              (menuNames.indexOf(menu) +
                (e.key === "ArrowLeft" ? -1 : 1) +
                menuNames.length) %
                menuNames.length
            ],
          );
        } else
          buttons[
            (buttons.indexOf(document.activeElement as HTMLButtonElement) +
              (e.key === "ArrowDown" ? 1 : -1) +
              buttons.length) %
              buttons.length
          ]?.focus();
        return;
      }
    };
    window.addEventListener("keydown", key, true);
    document.addEventListener("pointerdown", outside, true);
    return () => {
      window.removeEventListener("keydown", key, true);
      document.removeEventListener("pointerdown", outside, true);
    };
  });
  const linked =
    picker === "Linked sheets" && sheet ? family(p.nodes, sheet.id) : null;
  const choices = ordered.filter(
    (n) =>
      (!linked || linked.has(n.id)) &&
      (names[n.payload.kind] + " " + n.title)
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  return (
    <>
      <div className="winTop" ref={bar}>
        <div className="menuLine">
          <img src={logo} alt="Graphy" />
          <div role="menubar" aria-label="Application menu">
            {menuNames.map((name) => (
              <div key={name}>
                <button
                  role="menuitem"
                  aria-haspopup="menu"
                  aria-expanded={name === menu}
                  onMouseEnter={() => menu && openMenu(name)}
                  onClick={() => openMenu(name === menu ? "" : name)}
                >
                  {name}
                </button>
                {menu === name && (
                  <div className="menuPopup" role="menu" aria-label={name}>
                    {groups[name].map((t, i) => (
                      <button
                        role="menuitem"
                        key={i}
                        disabled={!t.run}
                        onClick={() => run(t)}
                      >
                        <t.icon />
                        <span>{t.label}</span>
                        <kbd>{t.key}</kbd>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
          <button className="project" title="Rename project" onClick={p.rename}>
            {p.title} · Graphy
          </button>
          <button
            className="feedbackTrigger"
            data-no-capture
            onClick={() => run(feedbackTool)}
            title="Report feedback on this window"
          >
            <MessageSquarePlus />
            Feedback
          </button>
        </div>
        <div
          role="toolbar"
          aria-label="Project and sheet tools"
          className="ribbon"
        >
          <Group title="Project">
            {[[newFile, open, save], [undo, redo, print]].map((list, i) => (
              <Stack key={i}>
                {list.map((t) => (
                  <Small key={t.label} t={t} bare />
                ))}
              </Stack>
            ))}
            {data && stacks([...(native ? [importData] : []), exportFile])}
          </Group>
          {data ? (
            <>
              <Group title="Clipboard">
                <Big t={paste} />
                {stacks([cut, copy, transpose])}
              </Group>
              <Group title="Rows">{stacks(rows)}</Group>
              <Group title={schema === "multipleVariables" ? "Variables" : "Data sets"}>{stacks(sets)}</Group>
              <Group title="Cells">{stacks(cells)}</Group>
              <Group title="Prepare">{stacks([...prepare, simulate, plotFunction])}</Group>
              <Group title="Next">
                <Big t={analyze} />
                <Big t={newGraph} />
                {schema && plotsFor(schema).length > 1 && (
                  <Pop big t={tool("Choose a graph type", ChartNoAxesCombined, newGraph.run, { short: "", cls: "slim" })}>
                    {(close) => (
                      <PlotPicker
                        kind={schema}
                        pick={(type) => {
                          close();
                          p.graph(source!.id, type);
                        }}
                      />
                    )}
                  </Pop>
                )}
              </Group>
              <div className="quick" role="group" aria-label="Common analyses">
                <small>Common analyses</small>
                {stacks(quick)}
              </div>
            </>
          ) : graph ? (
            <div id="graphFormatting" />
          ) : result ? (
            <>
              <Group title="This analysis">
                <Big t={configure} />
                {stacks(resultTools)}
              </Group>
              <Group title="Results">
                {stacks(resultFiles)}
                {stacks(tabs)}
              </Group>
              <Group title="Next">
                <Big t={newGraph} />
                <Big t={tool("Analyze again", Calculator, analyze.run, { cls: "analyzeBtn", hint: "Another analysis of the same table" })} />
              </Group>
            </>
          ) : layout ? (
            <Group title="Page">{stacks(arrange)}</Group>
          ) : null}
          {!data && !graph && <Group title="Insert">{stacks(insert)}</Group>}
          {drawn && (
            <Group title={native ? "Send" : "Files"}>
              {native && office.map((t) => <Big key={t.label} t={t} />)}
              {stacks(native ? [copy, exportFile, officeMore] : [exportFile])}
            </Group>
          )}
        </div>
      </div>
      {sheet && (
        <Flow
          nodes={p.nodes}
          sheet={sheet}
          select={go}
          analyze={() => source && p.analyze(source.id)}
          graph={() => source && p.graph(source.id)}
          layout={p.layout}
          send={
            native
              ? (n) => {
                  if (n.id === sheet.id) return emit("office");
                  go(n);
                  setTimeout(() => emit("office"), 700);
                }
              : undefined
          }
        />
      )}
      <div className="workArea">{p.children}</div>
      <div className="winStatus">
        {[prev, next, ping].map((t) => (
          <Small key={t.label} t={t} bare />
        ))}
        <button onClick={() => run(links)} title="Linked sheets">
          <Link2 />
          Linked
          <ChevronDown />
        </button>
        <span className="currentSheet">
          {sheet ? names[kind] + "   /   " + sheet.title : "No active sheet"}
        </span>
        <span className="ml-auto">{p.status}</span>
      </div>
      {picker && (
        <div
          className="shade"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) find("");
          }}
        >
          <form
            className="sheetSearch"
            role="dialog"
            aria-label={picker}
            onSubmit={(e) => {
              e.preventDefault();
              go(choices[0]);
            }}
          >
            <div className="flex items-center">
              <h2>{picker}</h2>
              <button
                className="ml-auto"
                type="button"
                aria-label="Close search"
                onClick={() => find("")}
              >
                <X />
              </button>
            </div>
            <input
              autoFocus
              aria-label="Find a sheet"
              value={query}
              onChange={(e) => search(e.target.value)}
              placeholder="Filter by sheet name or type"
            />
            <div>
              {choices.map((n) => (
                <button
                  type="button"
                  key={n.id}
                  aria-current={sheet === n}
                  onClick={() => go(n)}
                >
                  <span>{names[n.payload.kind]}</span>
                  {n.title}
                </button>
              ))}
              {!choices.length && <p>No matching sheets.</p>}
            </div>
          </form>
        </div>
      )}
      {feedback && (
        <Feedback
          sheet={names[kind] ?? "Workspace"}
          close={() => report(false)}
        />
      )}
    </>
  );
}
