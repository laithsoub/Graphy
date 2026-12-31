import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ArrowLeftRight,
  FilePlus2,
  FolderOpen,
  Save,
  Printer,
  Undo2,
  Redo2,
  Copy,
  Scissors,
  ClipboardPaste,
  Calculator,
  ChartNoAxesCombined,
  FileOutput,
  Sliders,
  MessageSquarePlus,
  PanelLeft,
  Search,
  Settings,
  FileSpreadsheet,
  Columns3,
  Filter,
  Table2,
  ZoomIn,
  ZoomOut,
  ChartSpline,
  Axis3D,
  Palette,
  Type,
  Presentation,
  FileText,
  LayoutGrid,
  Plus,
  RefreshCw,
  Link2,
  BookOpen,
  WandSparkles,
  NotebookPen,
  ChevronDown,
  X,
  SquareStack,
  ClipboardPen,
  ClipboardList,
  type LucideIcon,
} from "lucide-react";
import type { DAGNode } from "../../../contracts/types";
import { analysesFor, type Kind } from "./model";
import {
  Sigma,
  ChartScatter,
  ChartLine,
  FlaskConical,
  TableRowsSplit,
  TableColumnsSplit,
  LayoutDashboard,
  ChartArea,
} from "lucide-react";
import { native } from "./bridge";
import { sendCommand as emit } from "./commands";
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
  importData: () => void;
  exportData: () => void;
  undo?: () => void;
  redo?: () => void;
  table: () => void;
  graph: () => void;
  schema?: Kind;
  analyze: (op?: string) => void;
  tools: (tab: DataToolTab) => void;
  wand: () => void;
  settings: () => void;
  guide: () => void;
  help: () => void;
  info: () => void;
  layout: () => void;
  children: ReactNode;
};
type Tool = {
  label: string;
  key?: string;
  run?: () => unknown;
  icon: LucideIcon;
  cls?: string;
};
function tool(
  label: string,
  icon: LucideIcon,
  run?: () => unknown,
  key?: string,
  cls?: string,
): Tool {
  return { label, key, run, icon, cls };
}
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
  const prev = tool(
    "Previous sheet",
    ArrowLeft,
    current > 0 ? () => go(ordered[current - 1]) : undefined,
  );
  const next = tool(
    "Next sheet",
    ArrowRight,
    current >= 0 && current + 1 < ordered.length
      ? () => go(ordered[current + 1])
      : undefined,
  );
  const lookup = tool("Search sheets", Search, () => choose("Search sheets"));
  const links = tool(
    "Linked sheets",
    Link2,
    sheet ? () => choose("Linked sheets") : undefined,
  );
  const ping = tool(
    "Previous location",
    ArrowLeftRight,
    ordered.some((n) => n.id === previous)
      ? () => go(ordered.find((n) => n.id === previous))
      : undefined,
  );
  const newFile = tool("New project", FilePlus2, p.create),
    open = tool("Open", FolderOpen, p.open, "Ctrl+O"),
    openTemplate = tool("Open as template…", FolderOpen, p.openTemplate),
    save = tool("Save project", Save, p.save, "Ctrl+S", "save");
  const print = tool("Print current view", Printer, () => window.print());
  const importData = tool("Import data", FileSpreadsheet, p.importData);
  const undo = tool("Undo", Undo2, p.undo, "Ctrl+Z"),
    redo = tool("Redo", Redo2, p.redo, "Ctrl+Y");
  const cut = tool("Cut", Scissors, () => emit("cut"));
  const copy = tool(
    graph ? "Copy graph" : "Copy",
    Copy,
    () => emit("copy"),
    "Ctrl+C",
  );
  const paste = tool("Paste", ClipboardPaste, () => emit("paste"), "Ctrl+V");
  const transpose = tool("Paste transpose", Columns3, () => emit("transpose"));
  const special = tool("Paste special…", ClipboardPen, () =>
    emit("pasteSpecial"),
  );
  const z = [
    tool("Zoom in", ZoomIn, () => emit("in")),
    tool("Zoom out", ZoomOut, () => emit("out")),
    tool("Actual size", Search, () => emit("actual")),
  ];
  const analyze = tool(
    "Analyze",
    Calculator,
    p.analyze,
    undefined,
    "analyzeBtn",
  );
  const newGraph = tool(
    data ? "New graph" : "Graph from results",
    ChartNoAxesCombined,
    data ? p.graph : () => emit("resultGraph"),
    undefined,
    "graphBtn",
  );
  const tf = tool("Data tools", Sliders, () => p.tools("transform"));
  const processTool = tool("Process data (Green-Grid)", Sliders, () =>
    p.tools("process"),
  );
  const filter = tool("Filter rows", Filter, () => p.tools("filter"));
  const reshape = tool("Reshape options", Columns3, () => p.tools("reshape"));
  const pipeline = tool("Wand", WandSparkles, p.wand);
  const duplicateFam = tool("Duplicate family", SquareStack, p.duplicateFamily);
  const blankInfo = tool("New Info sheet", NotebookPen, p.info),
    newLayout = tool("New Layout", LayoutGrid, p.layout);
  const table = tool("New table", Table2, p.table);
  const configure = tool("Analysis parameters", Settings, () =>
      emit("configure"),
    ),
    recompute = tool("Recompute analysis", RefreshCw, () => emit("rerun"));
  const graphTools = [
    tool("Format graph", ChartSpline, () => emit("plot")),
    tool("Format axes", Axis3D, () => emit("axes")),
    tool("Data sets", Palette, () => emit("series")),
    tool("Annotations", Type, () => emit("annotations")),
    tool("Copy graph style", WandSparkles, () => emit("style")),
  ];
  const arrange = [
    tool("Arrange panels", LayoutGrid, () => emit("arrange")),
    tool("Duplicate panel", SquareStack, () => emit("duplicate")),
    tool("Add layout page", Plus, () => emit("addPage")),
  ];
  const exportFile = tool(
    "Export…",
    FileOutput,
    data ? p.exportData : () => emit("publish"),
  );
  const office = [
    tool(
      "Send to PowerPoint",
      Presentation,
      () => emit("powerpoint"),
      undefined,
      "ppt",
    ),
    tool("Send to Word", FileText, () => emit("word"), undefined, "word"),
  ];
  const settings = tool("Settings", Settings, p.settings);
  const guide = tool("User guide", BookOpen, p.guide, "F1");
  const feedbackTool = tool("Feedback", MessageSquarePlus, () => report(true));
  const navigator = tool("Toggle Navigator", PanelLeft, p.toggle);
  const exportable = data || (native && (graph || layout));
  const clipboard = data
    ? [cut, copy, paste, transpose, special]
    : graph && native
      ? [copy]
      : result
        ? [tool("Copy result values", Copy, () => emit("copyResult"))]
        : [];
  const tabs = [
    tool("Next results tab", ArrowRight, () => emit("nextTab")),
    tool("Previous results tab", ArrowLeft, () => emit("previousTab")),
  ];
  const methods = (data && p.schema ? analysesFor(p.schema) : []).map((a, i) => ({
    common: a.common,
    ...tool(
      a.title,
      [ChartLine, ChartSpline, ChartScatter, Sigma, FlaskConical, ChartArea][
        i % 6
      ],
      () => p.analyze(a.operation),
    ),
  }));
  const quick = methods.filter((m) => m.common).slice(0, 6);
  const selectRow = tool("Select row", TableRowsSplit, () => emit("row")),
    selectColumn = tool("Select column", TableColumnsSplit, () =>
      emit("column"),
    );
  const groups: Record<string, Tool[]> = {
    File: [
      newFile,
      open,
      openTemplate,
      save,
      print,
      ...(native ? [importData] : []),
      ...(exportable ? [exportFile] : []),
      ...((graph || layout) && native ? office : []),
      settings,
    ],
    Edit: [
      undo,
      redo,
      ...clipboard,
      ...(data
        ? [
            tool("Select all", Table2, () => emit("all"), "Ctrl+A"),
            selectRow,
            selectColumn,
            tool("Exclude or include", Filter, () => emit("exclude"), "Ctrl+E"),
            tool("Clear selection", X, () => emit("clear"), "Delete"),
          ]
        : []),
    ],
    View: [
      navigator,
      lookup,
      links,
      prev,
      next,
      ping,
      ...(result ? tabs : []),
      ...(data || graph ? z : []),
      ...["data", "result", "graph", "layout"].map((k) => {
        const n = ordered.find((n) => n.payload.kind === k);
        return tool(
          "Go to " + names[k],
          ArrowRight,
          n ? () => go(n) : undefined,
        );
      }),
    ],
    Insert: [
      table,
      blankInfo,
      ...(data || result ? [newGraph] : []),
      newLayout,
    ],
    Change: [
      tool("Project name…", ClipboardPen, p.rename),
      ...(data
        ? [tf, processTool, filter, reshape, pipeline, duplicateFam]
        : result
          ? [configure, recompute]
          : graph
            ? graphTools
            : []),
    ],
    Analyze: [
      ...(data
        ? [analyze, ...quick, tf, processTool, filter, reshape]
        : result
          ? [configure, recompute]
          : []),
      tool("Simulate data", ChartSpline, () => p.tools("simulate")),
    ],
    ...(layout ? { Arrange: arrange } : {}),
    Family: [
      links,
      ...(p.duplicateFamily ? [duplicateFam] : []),
      prev,
      next,
      ping,
    ],
    Window: [
      lookup,
      links,
      ...ordered.map((n) => tool(n.title, FileText, () => go(n))),
    ],
    Help: [
      guide,
      tool("Keyboard shortcuts", ClipboardList, p.help),
      feedbackTool,
      settings,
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
  const icon = (t: Tool, caption = false) => (
    <button
      type="button"
      className={t.cls}
      key={t.label}
      title={t.label + (t.key ? "  (" + t.key + ")" : "")}
      aria-label={t.label}
      disabled={!t.run}
      onClick={() => run(t)}
    >
      <t.icon />
      {caption && <span>{t.label}</span>}
    </button>
  );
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
          <div role="group" aria-label="File">
            <small>File</small>
            {[newFile, open, save, print].map((t) => icon(t))}
          </div>
          <div role="group" aria-label="Edit">
            <small>Edit</small>
            {[undo, redo, ...clipboard].map((t) => icon(t))}
          </div>
          {data ? (
            <>
              <div className="major" role="group" aria-label="Analyze">
                <small>Analyze</small>
                {icon(analyze, true)}
                {icon(tf, true)}
              </div>
              <div role="group" aria-label="Quick analysis">
                <small>Quick analysis</small>
                {quick.map((t) => icon(t))}
                {methods.length > quick.length && (
                  <select
                    className="methodPicker"
                    aria-label="All analyses"
                    title="Choose any compatible analysis"
                    value=""
                    onChange={(e) => {
                      const t = methods[Number(e.target.value)];
                      if (t) run(t);
                    }}
                  >
                    <option value="" disabled>
                      All methods…
                    </option>
                    {methods.map((t, i) => (
                      <option key={t.label} value={i}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <div role="group" aria-label="Change">
                <small>Change</small>
                {[
                  filter,
                  reshape,
                  pipeline,
                  selectRow,
                  selectColumn,
                  tool("Simulate new data", FlaskConical, () =>
                    p.tools("simulate"),
                  ),
                ].map((t) => icon(t))}
              </div>
              <div role="group" className="major" aria-label="Graphs">
                <small>Graphs</small>
                {icon(newGraph, true)}
              </div>
            </>
          ) : graph ? (
            <>
              <div role="group" aria-label="Change">
                <small>Change</small>
                {graphTools.map((t) => icon(t))}
              </div>
              <div id="graphFormatting" />
            </>
          ) : result ? (
            <>
              <div role="group" aria-label="Analysis">
                <small>Analysis</small>
                {[configure, recompute].map((t) => icon(t, true))}
              </div>
              <div role="group" aria-label="Results">
                <small>Results</small>
                {tabs.map((t) => icon(t))}
                {icon(newGraph)}
              </div>
            </>
          ) : layout ? (
            <div role="group" aria-label="Arrange">
              <small>Arrange</small>
              {arrange.map((t) => icon(t, true))}
            </div>
          ) : null}
          <div role="group" aria-label="Insert">
            <small>Insert</small>
            {[
              tool("Insert data table", Table2, p.table),
              tool("Insert info sheet", NotebookPen, p.info),
              tool("Insert layout", LayoutDashboard, p.layout),
            ].map((t) => icon(t))}
          </div>
          {(native || exportable) && (
            <div role="group" aria-label="Import and export">
              <small>{graph ? "Send" : "Files"}</small>
              {native && icon(importData)}
              {exportable && icon(exportFile)}
              {native && (graph || layout) && office.map((t) => icon(t))}
            </div>
          )}
          <div role="group" aria-label="View">
            <small>View</small>
            {[
              navigator,
              lookup,
              ...(data || graph ? z.slice(0, 2) : []),
              settings,
              guide,
            ].map((t) => icon(t))}
          </div>
        </div>
      </div>
      <div className="workArea">{p.children}</div>
      <div className="winStatus">
        {icon(prev)}
        {icon(next)}
        {icon(ping)}
        <button onClick={() => run(links)} title="Linked sheets">
          <Link2 />
          Family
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
