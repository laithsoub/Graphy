import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  ChevronDown,
  ChevronRight,
  Table2,
  Compass,
  ChartNoAxesCombined,
  Plus,
  Calculator,
  Keyboard,
  PenLine,
  Trash2,
  X,
  Check,
  ChartScatter,
  ChartColumn,
  ChartPie,
  Columns3Cog,
  ChartNoAxesGantt,
  Columns3,
  FlaskConical,
  GitBranch,
  Layers,
  LayoutGrid,
  NotebookPen,
  Settings,
  FolderOpen,
  Sparkles,
  CopyPlus,
} from "lucide-react";
import {
  sample,
  schema,
  kinds,
  isDataNode,
  isDerivedDataNode,
  isGraphNode,
  isResultNode,
  type AnalysisDefinition,
  type DAGNode,
  type DataNode,
  type GraphNode,
  type Kind,
  type ResultNode,
  type ResultQuery,
  type Scale,
  type Session,
  type ValueModeOption,
} from "./model";
import { native, rpc, base64, download, recovery, subscribeSession } from "./bridge";
import { SheetList, SheetEditor, CopyDialog, pageOf } from "./Sheets";
import { ExportTable, ImportData } from "./Publish";
import { EmbeddedBar, embeddedSheet, type Embedded } from "./Office";
import { listen } from "@tauri-apps/api/event";
import { Grid } from "./Grid";
import { VariableEditor, initialVariables } from "./VariableEditor";
import { FormulaEditor } from "./FormulaEditor";
import { AnalyzeModal } from "./AnalyzeModal";
import { DataToolsModal, type DataToolTab } from "./DataToolsModal";
import { ResultView } from "./ResultView";
import { GraphView } from "./graphs/GraphView";
import { firstLaunch, Tours, type TourMode } from "./Tours";
import { SettingsModal } from "./SettingsModal";
import logo from "../graphy.svg";
import "./styles.css";
import "./workbench.css";
import { Workbench } from "./Workbench";
import { FunctionDialog } from "./FunctionDialog";
import { ContextMenu, tool, type MenuItem } from "./Ribbon";

const analysisOf = (n: DAGNode) => n.inputs.find((i) => i.slot === "analysis")?.source;
function firstTabsOf(nodes: DAGNode[]) {
  const seen = new Set<string>();
  return nodes.filter(isResultNode).filter((n) => {
    const id = analysisOf(n) ?? n.id;
    return !seen.has(id) && !!seen.add(id);
  });
}

function buildFamilies(nodes: DAGNode[]) {
  const roots = nodes.filter((n) => isDataNode(n) && !isDerivedDataNode(n)) as DataNode[];
  const firstTabs = new Set<DAGNode>(firstTabsOf(nodes));
  const families = roots.map((root) => {
    const memberIds = new Set<string>([root.id]);
    let changed = true;
    while (changed) {
      changed = false;
      for (const n of nodes) {
        if (memberIds.has(n.id)) continue;
        if (n.payload.kind === "layout") {
          const graphInputs = n.inputs.filter((i) => i.slot !== "info");
          if (
            graphInputs.length > 0 &&
            graphInputs.every((i) => memberIds.has(i.source))
          ) {
            memberIds.add(n.id);
            changed = true;
          }
          continue;
        }
        if (
          n.inputs.some(
            (i) => i.slot !== "info" && memberIds.has(i.source),
          )
        ) {
          memberIds.add(n.id);
          changed = true;
        }
      }
    }
    const members = nodes.filter(
      (n) =>
        n.id !== root.id &&
        memberIds.has(n.id) &&
        n.payload.kind !== "analysis" &&
        (!isResultNode(n) || firstTabs.has(n)),
    );
    return { root, members };
  });
  const covered = new Set<string>();
  for (const n of nodes) if (isResultNode(n)) covered.add(n.id);
  for (const f of families) {
    covered.add(f.root.id);
    for (const m of f.members) covered.add(m.id);
  }
  const standalone = nodes.filter(
    (n) => !covered.has(n.id) && n.payload.kind !== "analysis",
  );
  return { families, standalone };
}

type Modal =
  | "create"
  | "rename"
  | "renameGraph"
  | "header"
  | "project"
  | "delete"
  | "deleteAnalysis"
  | "deleteGraph"
  | "new"
  | "help";

const titles: Record<Modal, string> = {
  create: "New data table",
  rename: "Rename table",
  renameGraph: "Rename sheet",
  header: "Rename column",
  project: "Rename project",
  delete: "Delete table?",
  deleteAnalysis: "Delete analysis?",
  deleteGraph: "Delete graph?",
  new: "New project",
  help: "Keyboard shortcuts",
};
const icons = {
  xy: ChartScatter,
  column: ChartColumn,
  grouped: Columns3,
  nested: Layers,
  contingency: Table2,
  survival: ChartNoAxesGantt,
  partsOfWhole: ChartPie,
  multipleVariables: Columns3Cog,
};
const help = [
  ["Guided tours", "F1"],
  ["Find and replace in a table", "Ctrl + F"],
  ["All commands for a cell or sheet", "Right-click"],
  ["Move selection", "Arrow keys"],
  ["Extend selection", "Shift + arrows"],
  ["Edit value", "F2 or double-click"],
  ["Rename column", "Double-click header"],
  ["Copy / paste TSV", "Ctrl + C / V"],
  ["Toggle exclusion", "Ctrl + E"],
  ["Clear cells", "Delete"],
  ["Undo / redo", "Ctrl + Z / Y"],
  ["Select all", "Ctrl + A"],
  ["Save / open project", "Ctrl + S / O"],
  ["Save under another name", "Ctrl + Shift + S"],
];

function App() {
  const [session, setSession] = useState<Session>();
  const [embedded, setEmbedded] = useState<Embedded>();
  const [active, setActive] = useState("");
  const [modal, setModal] = useState<Modal>();
  const [tools, setTools] = useState<"pipeline" | "import" | "export" | "function">();
  const [showSettings, setShowSettings] = useState(false);
  const [dataTools, setDataTools] = useState<{
    source?: DataNode;
    tab: DataToolTab;
  } | null>(null);
  const [formulaState, setFormulaState] = useState<{
    index: number;
    row: number;
    editing: boolean;
  }>();
  const [analyzeState, setAnalyzeState] = useState<{
    source: DataNode;
    preset?: string;
    editing?: {
      analysisId: string;
      title: string;
      definition: AnalysisDefinition;
    };
  } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<{
    id: string;
    title: string;
  } | null>(null);
  const [renameTarget, setRenameTarget] = useState<{
    id: string;
    title: string;
  } | null>(null);
  const [jumpTarget, setJumpTarget] = useState<{
    tableId: string;
    row: number;
    col: number;
    nonce: number;
  } | null>(null);
  const [variables, setVariables] = useState(initialVariables);
  const [kind, setKind] = useState<Kind>("xy");
  const [valueMode, setValueMode] = useState<ValueModeOption>("replicates");
  const [label, setLabel] = useState("");
  const [column, setColumn] = useState("");
  const [navMode, setNavMode] = useState<"sections" | "families">("sections");
  const [collapsedFamilies, setCollapsedFamilies] = useState<
    Record<string, boolean>
  >({});
  const [collapsed, setCollapsed] = useState(false);
  const [resultsCollapsed, setResultsCollapsed] = useState(false);
  const [graphsCollapsed, setGraphsCollapsed] = useState(false);
  const [tour, setTour] = useState<TourMode>(() =>
    firstLaunch() ? "welcome" : undefined,
  );
  function guides() {
    setHidden(false);
    setTour("menu");
  }
  const [hidden, setHidden] = useState(false);
  const [notice, setNotice] = useState("");
  const [status, setStatus] = useState("Local workspace");
  const [epoch, setEpoch] = useState(0);
  const file = useRef<HTMLInputElement>(null);
  const asTemplateRef = useRef(false);
  const timer = useRef<number>(0);
  const chain = useRef<Promise<unknown>>(Promise.resolve());

  const doc = session?.document;
  const dataNodes: DataNode[] = doc ? doc.nodes.filter(isDataNode) : [];
  const resultNodes: ResultNode[] = doc ? doc.nodes.filter(isResultNode) : [];
  // An analysis is one line in the sheet list. Its tabs are on the sheet itself.
  const firstTabs = firstTabsOf(doc?.nodes ?? []);
  const graphNodes: GraphNode[] = doc ? doc.nodes.filter(isGraphNode) : [];

  const selectedNode =
    doc?.nodes.find((n) => n.id === active && n.payload.kind !== "analysis") ??
    dataNodes[0] ??
    graphNodes[0] ??
    resultNodes[0] ??
    doc?.nodes.find((n) => n.payload.kind !== "analysis");

  const activeDataNode =
    selectedNode && isDataNode(selectedNode) ? selectedNode : undefined;
  const activeResultNode =
    selectedNode && isResultNode(selectedNode) ? selectedNode : undefined;
  const activeGraphNode =
    selectedNode && isGraphNode(selectedNode) ? selectedNode : undefined;
  const shape = activeDataNode?.payload.table.schema;
  const repeat =
    shape?.kind === "xy"
      ? shape.y[0].values
      : shape?.kind === "grouped" || shape?.kind === "nested"
        ? shape.groups[0].values
        : null;

  const hasLinkedDependents = Boolean(
    activeDataNode &&
    doc?.nodes.some((n) =>
      n.inputs.some((i) => i.source === activeDataNode.id),
    ),
  );

  function notify(t: string) {
    setNotice(t);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setNotice(""), 4200);
  }

  useEffect(() => {
    let unlisten: (() => void) | undefined;
    let live = true;
    let inDocument = false;
    async function first(): Promise<Session> {
      if (native) {
        const launch = await rpc<{ mode: string; document?: string | null }>({
          op: "startup",
        }).catch((e) => {
          notify(String(e));
          return { mode: "normal", document: undefined };
        });
        if (launch.mode === "embedded") {
          inDocument = true;
          setTour(undefined);
          setEmbedded({ document: launch.document ?? null });
          return rpc<Session>({ op: "state" });
        }
        if (launch.mode === "file") return rpc<Session>({ op: "state" });
      }
      const saved = await recovery().catch(() => undefined);
      try {
        return await rpc<Session>({ op: "open", text: saved || sample() });
      } catch (e) {
        if (!saved) throw e;
        notify(
          "Could not restore the last project. Open a saved file to recover it.",
        );
        return rpc<Session>({ op: "state" });
      }
    }
    async function start() {
      const result = await first();
      if (!live) return;
      setSession({ ...result, canUndo: false });
      // A document usually hands over its graph before this window has loaded.
      const node =
        (inDocument && embeddedSheet(result)) || result.document.nodes.find(isDataNode);
      setActive(node?.id ?? "");
      unlisten = await subscribeSession((nextState) => {
        if (live) setSession(nextState);
      });
    }
    // A document hands over its graph after this window has started.
    const opened = native
      ? listen<Embedded & { error?: string | null }>("embedded-open", (event) => {
          setEmbedded({ document: event.payload.document });
          if (event.payload.error) notify(event.payload.error);
          void rpc<Session>({ op: "state" }).then((state) => {
            if (!live) return;
            setSession(state);
            setActive(embeddedSheet(state)?.id ?? "");
          });
        }).catch(() => () => {})
      : undefined;
    void start().catch((e) => setNotice(String(e)));
    return () => {
      live = false;
      unlisten?.();
      void opened?.then((stop) => stop());
    };
  }, []);

  useEffect(() => {
    // A graph inside a document is stored there, not in the local workspace.
    if (!doc || doc.revision === "1" || embedded) return;
    let live = true;
    setStatus("Saving locally…");
    const t = setTimeout(() => {
      rpc<string>({ op: "save" })
        .then(recovery)
        .then(() => {
          if (live) setStatus("Saved locally");
        })
        .catch(() => {
          if (live) setStatus("Save a project file");
        });
    }, 500);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [doc?.revision]);

  function change(input: Record<string, unknown>, fail = notify) {
    const run = async () => {
      try {
        const result = await rpc<Session | null>(input);
        if (!result) return false;
        setSession(result);
        const nodes = result.document.nodes;
        const datas = nodes.filter(isDataNode);
        const results = nodes.filter(isResultNode);
        const graphs = nodes.filter(isGraphNode);
        const createdTable =
          input.op === "tableTool" ||
          input.op === "create" ||
          input.op === "processTable" ||
          input.op === "filterTable" ||
          input.op === "reshapeTable" ||
          input.op === "simulateData" ||
          (input.op === "transformTable" && !input.inPlace);
        if (input.op === "putSheet" && !input.id) {
          setActive(nodes.at(-1)?.id ?? "");
        } else if (input.op === "duplicateFamily") {
          const newestRaw = datas.filter((n) => !isDerivedDataNode(n)).at(-1);
          if (newestRaw) setActive(newestRaw.id);
          setCollapsed(false);
          setResultsCollapsed(false);
          setGraphsCollapsed(false);
          notify(
            input.clearData
              ? "Duplicated family with empty template table."
              : "Duplicated family with data.",
          );
        } else if (input.op === "copyPipeline") {
          setActive(String(input.target));
          setResultsCollapsed(false);
          setGraphsCollapsed(false);
        } else if (createdTable) {
          setActive(datas[datas.length - 1]?.id ?? "");
          setCollapsed(false);
        } else if (input.op === "createGraph" || input.op === "plotFunction") {
          const newestGraph = graphs[graphs.length - 1];
          if (newestGraph) {
            setActive(newestGraph.id);
            setGraphsCollapsed(false);
          }
        } else if (input.op === "createAnalysis") {
          const newestResult = results[results.length - 1];
          // Prefer the first tab of the newly created analysis
          const newestAnalysis = nodes
            .filter((n) => n.payload.kind === "analysis")
            .at(-1);
          const firstTab = newestAnalysis
            ? results.find((r) =>
                r.inputs.some(
                  (i) =>
                    i.slot === "analysis" && i.source === newestAnalysis.id,
                ),
              )
            : newestResult;
          if (firstTab) {
            setActive(firstTab.id);
            setResultsCollapsed(false);
          }
        } else if (["new", "open", "openFile"].includes(String(input.op))) {
          setActive(datas[0]?.id ?? graphs[0]?.id ?? results[0]?.id ?? "");
          setEpoch((v) => v + 1);
          if (input.asTemplate) notify("Opened project as blank template.");
          else if (nodes.some((n) => n.payload.kind === "info" && n.title === "Import notes"))
            notify("Prism file opened. See Import notes for what changed.");
        } else {
          setActive((old) =>
            nodes.some((n) => n.id === old && n.payload.kind !== "analysis")
              ? old
              : (datas[0]?.id ?? graphs[0]?.id ?? results[0]?.id ?? ""),
          );
        }
        return true;
      } catch (e) {
        fail(String(e));
        return false;
      }
    };
    const pending = chain.current.then(run);
    chain.current = pending;
    return pending;
  }

  async function save(as = false) {
    try {
      await chain.current;
      const name = doc?.title || "Project";
      if (native) {
        const saved = await rpc<string | null>({ op: "saveFile", as, name });
        if (saved) notify(`Saved ${saved}`);
        return;
      }
      download(await rpc<string>({ op: "save" }), name + ".graphy");
      notify("Project saved");
    } catch (e) {
      notify(String(e));
    }
  }

  function open(asTemplate = false) {
    if (native) void change({ op: "openFile", asTemplate });
    else {
      asTemplateRef.current = asTemplate;
      file.current?.click();
    }
  }

  function dialog(m: Modal, value = "") {
    if (m === "create") {
      setVariables(initialVariables());
      setValueMode("replicates");
    }
    setLabel(value);
    setModal(m);
  }

  function openConfigure(query: ResultQuery) {
    const src = query.sourceId
      ? dataNodes.find((n) => n.id === query.sourceId)
      : undefined;
    if (!src) {
      notify("Source data table not found.");
      return;
    }
    setAnalyzeState({
      source: src,
      editing: {
        analysisId: query.analysisId,
        title: query.analysisTitle,
        definition: query.definition,
      },
    });
  }

  function analyzeTable(table: string, preset?: string) {
    const source = dataNodes.find((n) => n.id === table);
    if (source) setAnalyzeState({ source, preset });
  }
  /** Asks first, unless the sheet holds nothing else. */
  function askDelete(n: DAGNode) {
    if (n.payload.kind === "data") {
      setActive(n.id);
      dialog("delete");
    } else if (n.payload.kind === "result") {
      const id = n.inputs.find((i) => i.slot === "analysis")?.source;
      const title = doc?.nodes.find((a) => a.id === id)?.title ?? n.title;
      if (id) {
        setDeleteTarget({ id, title });
        dialog("deleteAnalysis");
      }
    } else if (n.payload.kind === "graph") {
      setDeleteTarget({ id: n.id, title: n.title });
      dialog("deleteGraph");
    } else
      void change({ op: "delete", id: n.id }).then((ok) => ok && notify(`Deleted “${n.title}”. Undo brings it back.`));
  }
  const [sheetMenu, showSheetMenu] = useState<{ x: number; y: number; node: DAGNode }>();
  const isOpen = (n: DAGNode) =>
    selectedNode === n ||
    (n.payload.kind === "result" && !!selectedNode && isResultNode(selectedNode) && analysisOf(selectedNode) === analysisOf(n));
  const analysisTitle = (n: DAGNode) =>
    (n.payload.kind === "result" && doc?.nodes.find((a) => a.id === analysisOf(n))?.title) || n.title;
  function menuFor(n: DAGNode): MenuItem[] {
    const kind = n.payload.kind;
    const table = isDataNode(n);
    const rename = () => {
      setRenameTarget({ id: n.id, title: n.title });
      dialog("renameGraph", n.title);
    };
    return [
      tool("Open", FolderOpen, () => setActive(n.id)),
      ...(table
        ? [
            tool("Analyze…", Calculator, () => analyzeTable(n.id)),
            tool("New graph", ChartNoAxesCombined, () => void change({ op: "createGraph", source: n.id })),
          ]
        : []),
      "-",
      ...(kind !== "result" ? [tool("Rename…", PenLine, rename)] : []),
      ...(table && !isDerivedDataNode(n)
        ? [
            tool("Duplicate", CopyPlus, () => void change({ op: "duplicateFamily", source: n.id, clearData: false })),
            tool("Duplicate with empty data", CopyPlus, () => void change({ op: "duplicateFamily", source: n.id, clearData: true })),
          ]
        : []),
      tool(kind === "result" ? "Delete analysis…" : "Delete…", Trash2, () => askDelete(n)),
    ];
  }

  useEffect(() => {
    function globalKey(e: KeyboardEvent) {
      if (
        document.querySelector("dialog[open]") ||
        (e.key !== "Escape" && document.querySelector(".shade"))
      )
        return;
      if (e.key === "F1" && !document.querySelector(".shade")) {
        e.preventDefault();
        guides();
        return;
      }
      if (e.key === "Escape") {
        setModal(undefined);
        setAnalyzeState(null);
        setDataTools(null);
        setFormulaState(undefined);
        setShowSettings(false);
        setTools(undefined);
            return;
      }
      if (
        modal ||
        analyzeState ||
        dataTools ||
        formulaState ||
        tools ||
        showSettings ||
        !(e.ctrlKey || e.metaKey)
      )
        return;
      const k = e.key.toLowerCase();
      if (k === "s") {
        e.preventDefault();
        if (
          e.target instanceof HTMLInputElement ||
          e.target instanceof HTMLTextAreaElement
        )
          e.target.blur();
        void save(e.shiftKey);
      }
      if (k === "o") {
        e.preventDefault();
        open(false);
      }
      if (
        e.target instanceof HTMLInputElement ||
        e.target instanceof HTMLTextAreaElement
      )
        return;
      if (k === "y" || k === "z") {
        e.preventDefault();
        const redo = k === "y" || e.shiftKey;
        if (redo ? session?.canRedo : session?.canUndo)
          void change({ op: redo ? "redo" : "undo" });
      }
    }
    window.addEventListener("keydown", globalKey);
    return () => window.removeEventListener("keydown", globalKey);
  });

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const fields = new FormData(e.currentTarget);
    if (modal === "help") {
      setModal(undefined);
      return;
    }
    let cmd: Record<string, unknown> = {
      op: modal,
      title: label,
      id: activeDataNode?.id,
    };
    if (modal === "create")
      cmd = {
        op: "create",
        title: label,
        rows: Number(fields.get("rows")),
        schema:
          kind === "multipleVariables"
            ? {
                kind,
                columns: variables.map((v, i) => ({
                  ...v,
                  id: "v" + i,
                  title: v.title.trim(),
                })),
              }
            : schema(
                kind,
                Number(fields.get("groups")),
                Number(fields.get("reps") || 1),
                String(fields.get("scale") || "number") as Scale,
                undefined,
                kind === "xy" || kind === "grouped" ? valueMode : "replicates",
              ),
      };
    if (modal === "header")
      cmd = { op: "rename", title: label, id: activeDataNode?.id, column };
    if (modal === "renameGraph" && renameTarget)
      cmd = { op: "rename", title: label, id: renameTarget.id };
    if (modal === "delete")
      cmd = {
        op: "delete",
        id: activeDataNode?.id,
        cascade: hasLinkedDependents,
      };
    if ((modal === "deleteAnalysis" || modal === "deleteGraph") && deleteTarget)
      cmd = { op: "delete", id: deleteTarget.id, cascade: true };

    if (await change(cmd)) {
      setModal(undefined);
      setDeleteTarget(null);
      setRenameTarget(null);
      if (modal === "create") setCollapsed(false);
    }
  }

  if (!doc || !session)
    return <div className="boot">{notice || "Opening Graphy…"}</div>;

  return (
    <main className={hidden ? "hideNav" : ""}>
      {embedded && (
        <EmbeddedBar
          key={session.session}
          session={session}
          document={embedded.document}
          notify={notify}
        />
      )}
      <Workbench
        nodes={doc.nodes}
        active={selectedNode}
        select={(n) => {
          setActive(n.id);
          setCollapsed(false);
          setGraphsCollapsed(false);
          setResultsCollapsed(false);
        }}
        title={doc.title}
        status={embedded ? "" : status}
        rename={() => dialog("project", doc.title)}
        toggle={() => setHidden((v) => !v)}
        create={() => dialog("new", "Untitled project")}
        open={() => open(false)}
        openTemplate={() => open(true)}
        duplicateFamily={
          activeDataNode && !isDerivedDataNode(activeDataNode)
            ? () =>
                void change({
                  op: "duplicateFamily",
                  source: activeDataNode.id,
                  clearData: true,
                })
            : undefined
        }
        save={() => void save()}
        saveAs={native ? () => void save(true) : undefined}
        importData={() => setTools("import")}
        exportData={() => setTools("export")}
        undo={session.canUndo ? () => void change({ op: "undo" }) : undefined}
        redo={session.canRedo ? () => void change({ op: "redo" }) : undefined}
        table={() => dialog("create", "Table " + (dataNodes.length + 1))}
        graph={(source, plotType) => void change({ op: "createGraph", source, plotType })}
        analyze={analyzeTable}
        plotFunction={() => setTools("function")}
        remove={() => selectedNode && askDelete(selectedNode)}
        tools={(tab) => setDataTools({ source: activeDataNode, tab })}
        wand={() => setTools("pipeline")}
        settings={() => setShowSettings(true)}
        guide={guides}
        help={() => dialog("help")}
        info={() =>
          void change({
            op: "putSheet",
            title:
              "Info sheet " +
              (doc.nodes.filter((n) => n.payload.kind === "info").length + 1),
            payload: { kind: "info", notes: "", constants: {} },
          })
        }
        layout={(graphs = []) =>
          void change({
            op: "putSheet",
            title:
              "Layout " +
              (doc.nodes.filter((n) => n.payload.kind === "layout").length + 1),
            payload: pageOf(graphs),
          })
        }
      >
        <aside
          onContextMenu={(e) => {
            const id = (e.target as HTMLElement).closest<HTMLElement>("[data-sheet]")?.dataset.sheet;
            const node = doc.nodes.find((n) => n.id === id);
            if (!node) return;
            e.preventDefault();
            showSheetMenu({ x: e.clientX, y: e.clientY, node });
          }}
        >
          <div className="brand flex items-center">
            <img src={logo} alt="" />
            Navigator
            <div className="navToggle ml-auto" role="group" aria-label="Navigator view">
              <button
                type="button"
                className={navMode === "sections" ? "active" : ""}
                aria-pressed={navMode === "sections"}
                onClick={() => setNavMode("sections")}
              >
                Sections
              </button>
              <button
                type="button"
                className={navMode === "families" ? "active" : ""}
                aria-pressed={navMode === "families"}
                onClick={() => setNavMode("families")}
              >
                Families
              </button>
            </div>
          </div>
          <button
            className="create"
            onClick={() => dialog("create", "Table " + (dataNodes.length + 1))}
          >
            <Plus />
            New table
          </button>
          <button
            className="simulateSideBtn"
            onClick={() =>
              setDataTools({ source: activeDataNode, tab: "simulate" })
            }
          >
            <Sparkles />
            Simulate data
          </button>
          {navMode === "families" ? (
            <nav data-testid="family-navigator">
              {(() => {
                const { families, standalone } = buildFamilies(doc.nodes);
                return (
                  <>
                    {families.map(({ root, members }) => {
                      const RootIcon = icons[root.payload.table.schema.kind];
                      const isClosed = Boolean(collapsedFamilies[root.id]);
                      return (
                        <div className="familyGroup" key={root.id}>
                          <div className="familyHeader flex items-center">
                            <button
                              type="button"
                              className="familyToggle"
                              aria-label={
                                isClosed
                                  ? `Expand family ${root.title}`
                                  : `Collapse family ${root.title}`
                              }
                              onClick={() =>
                                setCollapsedFamilies((prev) => ({
                                  ...prev,
                                  [root.id]: !prev[root.id],
                                }))
                              }
                            >
                              {isClosed ? <ChevronRight /> : <ChevronDown />}
                            </button>
                            <button
                              type="button"
                              data-sheet={root.id}
                              className={
                                "familyRootBtn" +
                                (selectedNode?.id === root.id ? " active" : "")
                              }
                              onClick={() => setActive(root.id)}
                            >
                              <RootIcon />
                              <span className="truncate">{root.title}</span>
                            </button>
                            <button
                              type="button"
                              className="familyDupBtn"
                              title="Duplicate family (empty template)"
                              aria-label={`Duplicate family ${root.title}`}
                              onClick={() =>
                                void change({
                                  op: "duplicateFamily",
                                  source: root.id,
                                  clearData: true,
                                })
                              }
                            >
                              <CopyPlus />
                            </button>
                          </div>
                          {!isClosed && members.length > 0 && (
                            <div className="familyKids">
                              {members.map((m) => {
                                const derived = isDerivedDataNode(m);
                                const Icon = derived
                                  ? GitBranch
                                  : m.payload.kind === "result"
                                    ? FlaskConical
                                    : m.payload.kind === "graph"
                                      ? ChartNoAxesCombined
                                      : m.payload.kind === "layout"
                                        ? LayoutGrid
                                        : Table2;
                                return (
                                  <button
                                    key={m.id}
                                    data-sheet={m.id}
                                    type="button"
                                    className={
                                      (isOpen(m) ? "active" : "") +
                                      (derived ? " derivedSheet" : "")
                                    }
                                    onClick={() => setActive(m.id)}
                                  >
                                    <Icon />
                                    <span className="truncate">{analysisTitle(m)}</span>
                                    {derived && <b className="fxTag" aria-hidden="true">ƒx</b>}
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      );
                    })}
                    {standalone.length > 0 && (
                      <div className="familyGroup">
                        <div className="family empty">Project sheets</div>
                        <div className="sheets">
                          {standalone.map((m) => {
                            const Icon =
                              m.payload.kind === "info"
                                ? NotebookPen
                                : LayoutGrid;
                            return (
                              <button
                                key={m.id}
                                    data-sheet={m.id}
                                type="button"
                                className={
                                  selectedNode?.id === m.id ? "active" : ""
                                }
                                onClick={() => setActive(m.id)}
                              >
                                <Icon />
                                <span className="truncate">{m.title}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </>
                );
              })()}
            </nav>
          ) : (
            <nav>
              <button
                className="family"
                aria-expanded={!collapsed}
                onClick={() => setCollapsed(!collapsed)}
              >
                {collapsed ? <ChevronRight /> : <ChevronDown />}
                <Table2 />
                Data tables <span>{dataNodes.length}</span>
              </button>
              {!collapsed && (
                <div className="sheets">
                  {dataNodes.map((n) => {
                    const derived = isDerivedDataNode(n);
                    const I = derived ? GitBranch : icons[n.payload.table.schema.kind];
                    return (
                      <button
                        key={n.id}
                        data-sheet={n.id}
                        className={
                          (selectedNode?.id === n.id ? "active" : "") +
                          (derived ? " derivedSheet" : "")
                        }
                        onClick={() => setActive(n.id)}
                        onDoubleClick={() => dialog("rename", n.title)}
                      >
                        <I />
                        <span className="truncate">{n.title}</span>
                        {derived && <b className="fxTag" aria-hidden="true">ƒx</b>}
                      </button>
                    );
                  })}
                </div>
              )}

              {resultNodes.length > 0 ? (
                <>
                  <button
                    className="family"
                    aria-expanded={!resultsCollapsed}
                    onClick={() => setResultsCollapsed(!resultsCollapsed)}
                  >
                    {resultsCollapsed ? <ChevronRight /> : <ChevronDown />}
                    <Calculator />
                    Results <span>{firstTabs.length}</span>
                  </button>
                  {!resultsCollapsed && (
                    <div className="sheets">
                      {firstTabs.map((n) => {
                        const st = session.nodeStates?.[n.id];
                        const dotClass =
                          st?.status === "failed" || st?.status === "blocked"
                            ? "dot failed"
                            : st?.status === "running" ||
                                st?.status === "dirty" ||
                                st?.stale
                              ? "dot pending"
                              : "dot clean";
                        return (
                          <button
                            key={n.id}
                        data-sheet={n.id}
                            className={isOpen(n) ? "active" : ""}
                            onClick={() => setActive(n.id)}
                          >
                            <FlaskConical />
                            <span className="truncate">{analysisTitle(n)}</span>
                            <em
                              className={dotClass}
                              aria-label={st?.status ?? "clean"}
                            />
                          </button>
                        );
                      })}
                    </div>
                  )}
                </>
              ) : (
                <div
                  className="family empty"
                  title="Run Analyze on a data table to generate statistical results"
                >
                  <ChevronRight />
                  <Calculator />
                  Results
                  <span>0</span>
                </div>
              )}

              {graphNodes.length > 0 ? (
                <>
                  <button
                    className="family"
                    aria-expanded={!graphsCollapsed}
                    onClick={() => setGraphsCollapsed(!graphsCollapsed)}
                  >
                    {graphsCollapsed ? <ChevronRight /> : <ChevronDown />}
                    <ChartNoAxesCombined />
                    Graphs <span>{graphNodes.length}</span>
                  </button>
                  {!graphsCollapsed && (
                    <div className="sheets">
                      {graphNodes.map((n) => {
                        const st = session.nodeStates?.[n.id];
                        const dotClass =
                          st?.status === "failed" || st?.status === "blocked"
                            ? "dot failed"
                            : st?.status === "running" || st?.status === "dirty"
                              ? "dot pending"
                              : "dot clean";
                        return (
                          <button
                            key={n.id}
                        data-sheet={n.id}
                            className={selectedNode?.id === n.id ? "active" : ""}
                            onClick={() => setActive(n.id)}
                            onDoubleClick={() => {
                              setRenameTarget({ id: n.id, title: n.title });
                              dialog("renameGraph", n.title);
                            }}
                          >
                            <ChartNoAxesCombined />
                            <span className="truncate">{n.title}</span>
                            <em
                              className={dotClass}
                              aria-label={st?.status ?? "clean"}
                            />
                          </button>
                        );
                      })}
                    </div>
                  )}
                </>
              ) : (
                <div
                  className="family empty"
                  title="Click New graph on a data table or result sheet to build a vector graph"
                >
                  <ChevronRight />
                  <ChartNoAxesCombined />
                  Graphs
                  <span>0</span>
                </div>
              )}

              <SheetList
                session={session}
                change={change}
                active={active}
                select={setActive}
              />
            </nav>
          )}
          <div className="sideFooter">
            <button
              className="shortcuts"
              onClick={guides}
              title="Guided tours · F1"
            >
              <Compass />
              Guided tours
            </button>
            <button className="shortcuts" onClick={() => setShowSettings(true)}>
              <Settings />
              Settings &amp; updates
            </button>
            <button className="shortcuts" onClick={() => dialog("help")}>
              <Keyboard />
              Keyboard shortcuts
            </button>
          </div>
        </aside>
        <section className="workspace">
          <input
            hidden
            ref={file}
            type="file"
            accept=".graphy,.prism,.prismt,.pzfx,.pzf,.pzt,.xml"
            onChange={async (e) => {
              const f = e.currentTarget.files?.[0];
              const asTemplate = asTemplateRef.current;
              asTemplateRef.current = false;
              e.currentTarget.value = "";
              if (f) {
                const stem = f.name.replace(/\.[^.]+$/, "");
                const data = await base64(f).catch(() => "");
                if (!data) return notify("This file is empty or cannot be read.");
                await change({
                  op: "open",
                  data,
                  title: stem,
                  asTemplate,
                });
              }
            }}
          />
          {selectedNode &&
          (selectedNode.payload.kind === "info" ||
            selectedNode.payload.kind === "layout") ? (
            <SheetEditor
              key={selectedNode.id}
              session={session}
              node={selectedNode}
              change={change}
              notify={notify}
            />
          ) : activeDataNode && shape ? (
            <article>
              <div className="titleRow flex items-center">
                <h1
                  className="truncate"
                  onDoubleClick={() => dialog("rename", activeDataNode.title)}
                >
                  {activeDataNode.title}
                </h1>
                <div className="meta ml-auto flex items-center gap-2">
                  <div className="flex items-center gap-2 mr-1">
                    {isDerivedDataNode(activeDataNode) ? (
                      <GitBranch />
                    ) : (
                      <Table2 />
                    )}
                    {isDerivedDataNode(activeDataNode)
                      ? `Calculated · ${kinds[shape.kind]}`
                      : `${kinds[shape.kind]} table`}
                    {repeat?.mode === "replicates" && (
                      <>
                        <b>·</b>
                        {repeat.count}{" "}
                        {shape.kind === "nested" ? "subcolumns" : "replicates"}
                      </>
                    )}
                    {repeat?.mode === "meanSdN" && " · Mean, SD, N"}
                    {repeat?.mode === "meanSemN" && " · Mean, SEM, N"}
                    {repeat?.mode === "meanUpperLower" && " · Mean, +Err, -Err"}
                    {shape.kind === "survival" && " · 1 event / 0 censored"}
                    {shape.kind === "xy" &&
                      shape.x.scale === "date" &&
                      " · YYYY-MM-DD"}
                  </div>
                </div>
              </div>
              <div className="sheet">
                <Grid
                  key={epoch + activeDataNode.id}
                  node={activeDataNode}
                  session={session}
                  change={change}
                  notify={notify}
                  onSelectNode={(nid) => setActive(nid)}
                  calculate={(index, row, editing) =>
                    setFormulaState({ index, row, editing })
                  }
                  jumpTarget={
                    jumpTarget && jumpTarget.tableId === activeDataNode.id
                      ? jumpTarget
                      : null
                  }
                  rename={(id, t) => {
                    setColumn(id);
                    dialog("header", t);
                  }}
                />
              </div>
            </article>
          ) : activeGraphNode ? (
            <GraphView
              key={activeGraphNode.id}
              node={activeGraphNode}
              session={session}
              change={change}
              onSelectNode={(id) => setActive(id)}
              onJumpToCell={(tableId, row, col) => {
                setActive(tableId);
                setJumpTarget({
                  tableId,
                  row,
                  col,
                  nonce: Date.now() + Math.random(),
                });
                notify(`Jumped to row ${row + 1}, column ${col + 1}`);
              }}
              onRename={(id, title) => {
                setRenameTarget({ id, title });
                dialog("renameGraph", title);
              }}
              notify={notify}
            />
          ) : activeResultNode ? (
            <ResultView
              node={activeResultNode}
              session={session}
              onSelectNode={(id) => setActive(id)}
              onConfigure={openConfigure}
              onCreateGraph={(sourceId, resultId) =>
                void change({ op: "createGraph", source: sourceId, resultId })
              }
              onRerun={(aid) => void change({ op: "rerunAnalysis", id: aid })}
              notify={notify}
            />
          ) : (
            <div className="blank">
              <Table2 />
              <h1>No data tables</h1>
              <p>Create a table or open a saved project.</p>
              <button
                className="primary"
                onClick={() => dialog("create", "Table 1")}
              >
                <Plus />
                New table
              </button>
              {session.canUndo && (
                <button onClick={() => void change({ op: "undo" })}>
                  Undo last change
                </button>
              )}
            </div>
          )}
        </section>
      </Workbench>
      {tools === "pipeline" && activeDataNode && (
        <CopyDialog
          session={session}
          node={activeDataNode}
          change={change}
          close={() => setTools(undefined)}
          notify={notify}
        />
      )}
      {sheetMenu && (
        <ContextMenu at={sheetMenu} items={menuFor(sheetMenu.node)} close={() => showSheetMenu(undefined)} />
      )}
      {tools === "function" && <FunctionDialog change={change} close={() => setTools(undefined)} />}
      {tools === "import" && (
        <ImportData change={change} close={() => setTools(undefined)} />
      )}
      {tools === "export" && activeDataNode && (
        <ExportTable
          id={activeDataNode.id}
          title={activeDataNode.title}
          close={() => setTools(undefined)}
          notify={notify}
        />
      )}
      {tour && <Tours mode={tour} setMode={setTour} />}
      {showSettings && (
        <SettingsModal onClose={() => setShowSettings(false)} notify={notify} />
      )}
      {dataTools && (
        <DataToolsModal
          source={dataTools.source}
          infoNodes={doc.nodes.filter((n) => n.payload.kind === "info")}
          initialTab={dataTools.tab}
          onClose={() => setDataTools(null)}
          onSubmit={change}
        />
      )}
      {formulaState &&
        activeDataNode?.payload.table.schema.kind === "multipleVariables" && (
          <FormulaEditor
            {...formulaState}
            columns={activeDataNode.payload.table.schema.columns}
            close={() => setFormulaState(undefined)}
            save={async (formula, title) => {
              const schema = activeDataNode.payload.table.schema;
              if (schema.kind !== "multipleVariables") return false;
              const { editing, index, row } = formulaState;
              const id = activeDataNode.id;
              const ok = await change({
                op: formula ? "setFormula" : "removeFormula",
                id,
                column: editing ? schema.columns[index].id : undefined,
                title,
                formula,
              });
              if (ok) {
                setFormulaState(undefined);
                setJumpTarget({
                  tableId: id,
                  row,
                  col: editing ? index : schema.columns.length,
                  nonce: Date.now(),
                });
              }
              return ok;
            }}
          />
        )}
      {analyzeState && (
        <AnalyzeModal
          source={analyzeState.source}
          preset={analyzeState.preset}
          editing={analyzeState.editing}
          onClose={() => setAnalyzeState(null)}
          onSubmit={change}
        />
      )}
      {modal && (
        <div
          className="shade"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setModal(undefined);
          }}
        >
          <form
            role="dialog"
            aria-modal="true"
            className={modal === "create" ? "createTableForm" : undefined}
            aria-label={titles[modal]}
            onSubmit={submit}
          >
            <div className="flex items-center">
              <h2>{titles[modal]}</h2>
              <button
                className="ml-auto"
                type="button"
                aria-label="Close"
                onClick={() => setModal(undefined)}
              >
                <X />
              </button>
            </div>
            {modal === "help" ? (
              help.map(([s, k]) => (
                <div className="hint" key={s}>
                  {s}
                  <kbd>{k}</kbd>
                </div>
              ))
            ) : modal === "delete" ? (
              <p>
                Remove “{activeDataNode?.title}” and its data from this project?
                {hasLinkedDependents
                  ? " Linked analyses, graphs, layouts and results will also be removed."
                  : ""}{" "}
                You can undo this change.
              </p>
            ) : modal === "deleteAnalysis" ? (
              <p>
                Remove “{deleteTarget?.title}”, its result tabs and any
                dependent graphs and layouts from this project? Your source data
                table remains intact and you can undo this change.
              </p>
            ) : modal === "deleteGraph" ? (
              <p>
                Remove graph “{deleteTarget?.title}” and its dependent layouts?
                Your source data table and results remain intact and you can
                undo this change.
              </p>
            ) : (
              <label>
                Name
                <input
                  autoFocus
                  required
                  maxLength={100}
                  onFocus={(e) => e.target.select()}
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                />
              </label>
            )}
            {modal === "create" && (
              <>
                <div className="types">
                  {(Object.keys(kinds) as Kind[]).map((k) => {
                    const I = icons[k];
                    return (
                      <button
                        key={k}
                        type="button"
                        aria-pressed={kind === k}
                        onClick={() => {
                          setKind(k);
                          if (k !== "xy" && k !== "grouped")
                            setValueMode("replicates");
                        }}
                      >
                        <I />
                        {kinds[k]}
                        {kind === k && <Check />}
                      </button>
                    );
                  })}
                </div>
                <p>
                  {
                    {
                      xy: "One X column with one or more Y data sets.",
                      column: "One numeric column for each independent group.",
                      nested:
                        "Hierarchical subcolumns (e.g. subjects or batches) nested inside groups for mixed-effects analysis.",
                      multipleVariables:
                        "One row per case. Arrange the columns in the same order as your pasted data.",
                      contingency:
                        "One row per group. Enter whole counts by outcome. Use 0 for an observed zero and leave no gaps.",
                      survival:
                        "Enter elapsed time and a status for each observed group. Use 1 for an event, 0 for censoring and blanks for other groups.",
                      partsOfWhole:
                        "Enter a part name and one nonnegative count or fraction per row.",
                      grouped:
                        "Row titles and groups with optional replicate measurements.",
                    }[kind]
                  }
                </p>
                <div className="flex gap-4">
                  <label>
                    Rows
                    <input
                      required
                      name="rows"
                      type="number"
                      defaultValue="32"
                      min="1"
                      max="16777216"
                    />
                  </label>
                  {kind !== "partsOfWhole" && kind !== "multipleVariables" && (
                    <label>
                      {kind === "xy"
                        ? "Y data sets"
                        : kind === "contingency"
                          ? "Outcomes"
                          : "Groups"}
                      <input
                        required
                        key={kind}
                        name="groups"
                        type="number"
                        min={
                          kind === "contingency" || kind === "nested" ? 2 : 1
                        }
                        max="2048"
                        defaultValue={
                          kind === "contingency" || kind === "survival" ? 2 : 3
                        }
                      />
                    </label>
                  )}
                  {(kind === "nested" ||
                    ((kind === "xy" || kind === "grouped") &&
                      valueMode === "replicates")) && (
                    <label>
                      {kind === "nested" ? "Subcolumns" : "Replicates"}
                      <input
                        required
                        key={"reps-" + kind}
                        name="reps"
                        type="number"
                        defaultValue="3"
                        min={kind === "nested" ? 2 : 1}
                        max="512"
                      />
                    </label>
                  )}
                </div>
                {(kind === "xy" || kind === "grouped") && (
                  <label>
                    Subcolumns
                    <select
                      name="valueMode"
                      aria-label="Subcolumns"
                      value={valueMode}
                      onChange={(e) =>
                        setValueMode(e.target.value as ValueModeOption)
                      }
                    >
                      <option value="replicates">Replicate values</option>
                      <option value="meanSdN">
                        Mean, SD, N (pre-aggregated summary)
                      </option>
                      <option value="meanSemN">
                        Mean, SEM, N (pre-aggregated summary)
                      </option>
                      <option value="meanUpperLower">
                        Mean, +Error, −Error (asymmetrical error bars)
                      </option>
                    </select>
                  </label>
                )}
                {kind === "multipleVariables" && (
                  <VariableEditor columns={variables} onChange={setVariables} />
                )}
                {kind === "xy" && (
                  <label>
                    X values
                    <select name="scale">
                      <option value="number">Numbers</option>
                      <option value="date">Dates (YYYY-MM-DD)</option>
                      <option value="elapsed">Elapsed time (seconds)</option>
                    </select>
                  </label>
                )}
              </>
            )}
            <div className="actions flex justify-end gap-2">
              {modal !== "help" && (
                <button type="button" onClick={() => setModal(undefined)}>
                  Cancel
                </button>
              )}
              <button
                type="submit"
                className={
                  modal === "delete" ||
                  modal === "deleteAnalysis" ||
                  modal === "deleteGraph"
                    ? "danger"
                    : "primary"
                }
              >
                {
                  {
                    create: "Create table",
                    delete: "Delete table",
                    deleteAnalysis: "Delete analysis",
                    deleteGraph: "Delete graph",
                    help: "Done",
                    rename: "Rename",
                    renameGraph: "Rename",
                    header: "Rename",
                    project: "Rename",
                    new: "Create project",
                  }[modal]
                }
              </button>
            </div>
          </form>
        </div>
      )}
      {notice && (
        <div role="status" className="toast" onClick={() => setNotice("")}>
          {notice}
        </div>
      )}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
