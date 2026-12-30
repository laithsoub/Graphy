import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  ChevronDown,
  ChevronRight,
  Table2,
  FileText,
  ChartNoAxesCombined,
  PanelsTopLeft,
  FolderOpen,
  Save,
  Plus,
  Calculator,
  Keyboard,
  PenLine,
  Trash2,
  X,
  PanelLeft,
  FilePlus2,
  Check,
  ChartScatter,
  ChartColumn,
  Columns3,
  Folder,
  CloudOff,
  HardDrive,
  Ellipsis,
} from "lucide-react";
import {
  sample,
  schema,
  kinds,
  type Kind,
  type Scale,
  type Session,
} from "./model";
import { native, rpc, download, recovery } from "./bridge";
import { Grid } from "./Grid";
import logo from "../graphy.svg";
import "./styles.css";

type Modal =
  "create" | "rename" | "header" | "project" | "delete" | "new" | "help";
const titles = {
  create: "New data table",
  rename: "Rename table",
  header: "Rename column",
  project: "Rename project",
  delete: "Delete table?",
  new: "New project",
  help: "Keyboard shortcuts",
};
const icons = { xy: ChartScatter, column: ChartColumn, grouped: Columns3 };
const families = [
  ["Info sheets", FileText],
  ["Results", Calculator],
  ["Graphs", ChartNoAxesCombined],
  ["Layouts", PanelsTopLeft],
] as const;
const help = [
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
];
function App() {
  const [session, setSession] = useState<Session>();
  const [active, setActive] = useState("");
  const [modal, setModal] = useState<Modal>();
  const [kind, setKind] = useState<Kind>("xy");
  const [label, setLabel] = useState("");
  const [column, setColumn] = useState("");
  const [collapsed, setCollapsed] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [notice, setNotice] = useState("");
  const [status, setStatus] = useState("Local workspace");
  const [menu, setMenu] = useState(false);
  const [epoch, setEpoch] = useState(0);
  const file = useRef<HTMLInputElement>(null);
  const timer = useRef<number>(0);
  const chain = useRef<Promise<unknown>>(Promise.resolve());
  const doc = session?.document;
  const node = doc?.nodes.find((n) => n.id === active) ?? doc?.nodes[0];
  const shape = node?.payload.table.schema;
  const repeat =
    shape?.kind === "xy"
      ? shape.y[0].values
      : shape?.kind === "grouped"
        ? shape.groups[0].values
        : null;
  function notify(t: string) {
    setNotice(t);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setNotice(""), 4200);
  }
  useEffect(() => {
    async function start() {
      const saved = await recovery().catch(() => undefined);
      let result: Session;
      try {
        result = await rpc<Session>({ op: "open", text: saved || sample() });
      } catch (e) {
        if (!saved) throw e;
        notify(
          "Could not restore the last project. Open a saved file to recover it.",
        );
        result = await rpc<Session>({ op: "state" });
      }
      setSession({ ...result, canUndo: false });
      setActive(result.document.nodes[0]?.id ?? "");
    }
    void start().catch((e) => setNotice(String(e)));
  }, []);
  useEffect(() => {
    if (!doc || doc.revision === "1") return;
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
  function change(input: Record<string, unknown>) {
    const run = async () => {
      try {
        const result = await rpc<Session | null>(input);
        if (!result) return false;
        setSession(result);
        const nodes = result.document.nodes;
        if (input.op === "create") setActive(nodes[nodes.length - 1].id);
        else if (["new", "open", "openFile"].includes(String(input.op))) {
          setActive(nodes[0]?.id ?? "");
          setEpoch((v) => v + 1);
        } else
          setActive((old) =>
            nodes.some((n) => n.id === old) ? old : (nodes[0]?.id ?? ""),
          );
        return true;
      } catch (e) {
        notify(String(e));
        return false;
      }
    };
    const pending = chain.current.then(run);
    chain.current = pending;
    return pending;
  }
  async function save() {
    try {
      await chain.current;
      if (native) {
        if (!(await rpc({ op: "saveFile" }))) return;
      } else
        download(
          await rpc<string>({ op: "save" }),
          (doc?.title || "Project") + ".graphy",
        );
      notify("Project saved");
    } catch (e) {
      notify(String(e));
    }
  }
  function open() {
    if (native) void change({ op: "openFile" });
    else file.current?.click();
  }
  function dialog(m: Modal, value = "") {
    setMenu(false);
    setLabel(value);
    setModal(m);
  }
  useEffect(() => {
    function globalKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setModal(undefined);
        setMenu(false);
        return;
      }
      if (modal || !(e.ctrlKey || e.metaKey)) return;
      const k = e.key.toLowerCase();
      if (k === "s") {
        e.preventDefault();
        if (e.target instanceof HTMLInputElement) e.target.blur();
        void save();
      }
      if (k === "o") {
        e.preventDefault();
        open();
      }
      if (e.target instanceof HTMLInputElement) return;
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
      id: node?.id,
    };
    if (modal === "create")
      cmd = {
        op: "create",
        title: label,
        rows: Number(fields.get("rows")),
        schema: schema(
          kind,
          Number(fields.get("groups")),
          Number(fields.get("reps") || 1),
          String(fields.get("scale") || "number") as Scale,
        ),
      };
    if (modal === "header")
      cmd = { op: "rename", title: label, id: node?.id, column };
    if (await change(cmd)) {
      setModal(undefined);
      if (modal === "create") setCollapsed(false);
    }
  }
  if (!doc || !session)
    return <div className="boot">{notice || "Opening Graphy…"}</div>;
  return (
    <main className={hidden ? "hideNav" : ""} onClick={() => setMenu(false)}>
      <aside>
        <div className="brand flex items-center">
          <img src={logo} alt="" />
          Graphy
        </div>
        <button
          className="create"
          onClick={() => dialog("create", "Table " + (doc.nodes.length + 1))}
        >
          <Plus />
          New table
        </button>
        <nav>
          <div className="navTitle">Navigator</div>
          <button
            className="family"
            aria-expanded={!collapsed}
            onClick={() => setCollapsed(!collapsed)}
          >
            {collapsed ? <ChevronRight /> : <ChevronDown />}
            <Table2 />
            Data tables <span>{doc.nodes.length}</span>
          </button>
          {!collapsed && (
            <div className="sheets">
              {doc.nodes.map((n) => {
                const I = icons[n.payload.table.schema.kind];
                return (
                  <button
                    key={n.id}
                    className={node?.id === n.id ? "active" : ""}
                    onClick={() => setActive(n.id)}
                    onDoubleClick={() => dialog("rename", n.title)}
                  >
                    <I />
                    <span className="truncate">{n.title}</span>
                  </button>
                );
              })}
            </div>
          )}
          {families.map(([label, Icon]) => (
            <div
              key={label}
              className="family empty"
              title="No sheets in this family"
            >
              <ChevronRight />
              <Icon />
              {label}
              <span>0</span>
            </div>
          ))}
        </nav>
        <button className="shortcuts" onClick={() => dialog("help")}>
          <Keyboard />
          Keyboard shortcuts
        </button>
      </aside>
      <section className="workspace">
        <header className="flex items-center">
          <button
            aria-label="Toggle Navigator"
            onClick={() => setHidden(!hidden)}
          >
            <PanelLeft />
          </button>
          <i />
          <button
            className="project"
            onClick={() => dialog("project", doc.title)}
          >
            <Folder />
            <span className="truncate">{doc.title}</span>
            <PenLine />
          </button>
          <div className="ml-auto flex items-center gap-1">
            <div className="status">
              {status.startsWith("Save a") ? <CloudOff /> : <HardDrive />}
              {status}
            </div>
            <i />
            <button
              title="New project"
              aria-label="New project"
              onClick={() => dialog("new", "Untitled project")}
            >
              <FilePlus2 />
            </button>
            <button onClick={open} title="Open project · Ctrl+O">
              <FolderOpen />
              Open
            </button>
            <button
              className="save"
              onClick={save}
              title="Save project · Ctrl+S"
            >
              <Save />
              Save project
            </button>
            <input
              hidden
              ref={file}
              type="file"
              accept=".graphy,application/json"
              onChange={async (e) => {
                const f = e.currentTarget.files?.[0];
                e.currentTarget.value = "";
                if (f) await change({ op: "open", text: await f.text() });
              }}
            />
          </div>
        </header>
        {node && shape ? (
          <article>
            <div className="titleRow flex items-center">
              <h1
                className="truncate"
                onDoubleClick={() => dialog("rename", node.title)}
              >
                {node.title}
              </h1>
              <div className="relative">
                <button
                  aria-label="Table options"
                  onClick={(e) => {
                    e.stopPropagation();
                    setMenu(!menu);
                  }}
                >
                  <Ellipsis />
                </button>
                {menu && (
                  <div className="pop">
                    <button onClick={() => dialog("rename", node.title)}>
                      <PenLine />
                      Rename table
                    </button>
                    <button onClick={() => dialog("delete")}>
                      <Trash2 />
                      Delete table
                    </button>
                  </div>
                )}
              </div>
              <div className="meta ml-auto flex items-center">
                <Table2 />
                {kinds[shape.kind]} table
                {repeat?.mode === "replicates" && (
                  <>
                    <b>·</b>
                    {repeat.count} replicates
                  </>
                )}
                {shape.kind === "xy" &&
                  shape.x.scale === "date" &&
                  " · YYYY-MM-DD"}
              </div>
            </div>
            <div className="sheet">
              <Grid
                key={epoch + node.id}
                node={node}
                session={session}
                change={change}
                notify={notify}
                rename={(id, t) => {
                  setColumn(id);
                  dialog("header", t);
                }}
              />
            </div>
          </article>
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
                Remove “{node?.title}” and its data from this project? You can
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
                  {(["xy", "column", "grouped"] as const).map((k) => {
                    const I = icons[k];
                    return (
                      <button
                        key={k}
                        type="button"
                        aria-pressed={kind === k}
                        onClick={() => setKind(k)}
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
                  <label>
                    {kind === "xy" ? "Y data sets" : "Groups"}
                    <input
                      required
                      name="groups"
                      type="number"
                      min="1"
                      max="2048"
                      defaultValue="3"
                    />
                  </label>
                  {kind !== "column" && (
                    <label>
                      Replicates
                      <input
                        required
                        name="reps"
                        type="number"
                        defaultValue="3"
                        min="1"
                        max="512"
                      />
                    </label>
                  )}
                </div>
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
                className={modal === "delete" ? "danger" : "primary"}
              >
                {
                  {
                    create: "Create table",
                    delete: "Delete table",
                    help: "Done",
                    rename: "Rename",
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
