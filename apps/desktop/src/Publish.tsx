import { useEffect, useRef, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { native, rpc, download } from "./bridge";
import { kinds, type Kind } from "./model";

type Dialog = { close: () => void; notify: (msg: string) => void };

/** One dialog frame: title, body, the reason an action is blocked, and the action. */
function Frame(p: {
  title: string;
  close: () => void;
  run: () => Promise<unknown>;
  action: string;
  blocked?: string;
  error?: string;
  busy: boolean;
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="shade">
      <form
        role="dialog"
        aria-modal="true"
        aria-label={p.title}
        className={p.wide ? "fileForm wide" : "fileForm"}
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          if (!p.busy && !p.blocked) void p.run();
        }}
      >
        <div className="flex items-center">
          <h2>{p.title}</h2>
          <button className="ml-auto" type="button" aria-label="Close" onClick={p.close}>
            <X />
          </button>
        </div>
        {p.children}
        {p.error && (
          <p role="alert" className="fileError">
            {p.error}
          </p>
        )}
        <div className="actions flex items-center gap-2">
          <p role="status">{p.blocked}</p>
          <button type="button" onClick={p.close}>
            Cancel
          </button>
          <button className="primary" disabled={p.busy || !!p.blocked}>
            {p.busy ? "Working…" : p.action}
          </button>
        </div>
      </form>
    </div>
  );
}

const plain = (e: unknown) => String(e).replace(/^Error: /, "");

type Look = {
  name: string;
  title: string;
  sheets?: string[];
  sheet?: string;
  delimiter?: string;
  decimal: "." | "," | null;
  header: boolean;
  kind: Kind;
  replicates: number;
  rows: number;
  columns: number;
  names: string[];
  preview: string[][];
};
const FIRST: Record<Kind, string> = {
  column: "Each column is a group.",
  multipleVariables: "Each column is a variable, each row is a subject. Text is allowed.",
  nested: "Neighbouring columns are subgroups of one group.",
  xy: "The first column is X.",
  grouped: "The first column holds row names.",
  contingency: "The first column holds row names, the rest are counts.",
  survival: "The first column is time. Then 1 for an event, 0 for censored.",
  partsOfWhole: "One column of names, one of values.",
};
const LEAD: Partial<Record<Kind, number>> = { column: 0, multipleVariables: 0, nested: 0 };
const REPLICATES: Kind[] = ["xy", "grouped", "nested"];

export function ImportData({
  change,
  close,
}: {
  change: (q: Record<string, unknown>, fail?: (reason: string) => void) => Promise<boolean>;
  close: () => void;
}) {
  const [look, setLook] = useState<Look>(),
    [title, setTitle] = useState(""),
    [kind, setKind] = useState<Kind>("column"),
    [reps, setReps] = useState("1"),
    [busy, setBusy] = useState(true),
    [error, setError] = useState("");
  const started = useRef(false);

  async function inspect(settings: Record<string, unknown>, fresh = false) {
    setBusy(true);
    setError("");
    try {
      const found = await rpc<Look | null>({ op: "tableTool", task: "inspect", again: !fresh, ...settings });
      if (!found) {
        if (!look) close();
        return;
      }
      setLook(found);
      if (fresh) setTitle(found.title);
      // A new file, sheet or delimiter means new columns. Otherwise keep what was chosen.
      if (fresh || found.columns !== look?.columns || found.sheet !== look?.sheet) {
        setKind(found.kind);
        setReps(String(found.replicates));
      }
    } catch (e) {
      setError(plain(e));
      if (fresh) setLook(undefined);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!started.current) void inspect({}, true);
    started.current = true;
  }, []);

  if (!look)
    return error ? (
      <Frame title="Import data" close={close} busy={busy} error={error} action="Choose another file" run={() => inspect({}, true)}>
        <p>Graphy imports Excel workbooks and text files such as CSV.</p>
      </Frame>
    ) : null;

  const current = {
    sheet: look.sheet,
    delimiter: look.delimiter,
    decimal: look.decimal ?? undefined,
    header: look.header,
  };
  const data = look.columns - (LEAD[kind] ?? 1),
    each = REPLICATES.includes(kind) ? Number(reps) : 1;
  const blocked = !title.trim()
    ? "Name the table."
    : !look.decimal
      ? "Say what the comma in numbers means."
      : data < 1
        ? "This table type needs more columns."
        : !Number.isInteger(each) || each < 1
          ? "Replicates must be a whole number."
          : kind === "nested" && each < 2
            ? "Nested groups need two or more subgroups."
            : data % each
              ? `${data} data columns cannot be split into sets of ${each}.`
              : "";
  return (
    <Frame
      wide
      title="Import data"
      close={close}
      busy={busy}
      error={error}
      blocked={blocked}
      action="Import"
      run={async () => {
        setBusy(true);
        setError("");
        const done = await change(
          { op: "tableTool", task: "import", title: title.trim(), kind, replicates: each, ...current },
          (reason) => setError(plain(reason)),
        );
        if (done) close();
        else setBusy(false);
      }}
    >
      <p>
        <strong>{look.name}</strong> · {look.rows} rows, {look.columns} columns{" "}
        <button type="button" className="quiet" onClick={() => void inspect({}, true)}>
          Change file
        </button>
      </p>
      <div className="filePreview" tabIndex={0} aria-label="Preview">
        <table>
          {look.header && (
            <thead>
              <tr>
                {look.names.slice(0, 12).map((n, i) => (
                  <th key={i}>{n || "—"}</th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {look.preview.map((row, r) => (
              <tr key={r}>
                {row.map((v, c) => (
                  <td key={c}>{v}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="fileGrid">
        <label>
          Table name
          <input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label>
          Table type
          <select value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            {Object.entries(kinds).map(([k, name]) => (
              <option key={k} value={k}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {REPLICATES.includes(kind) && (
          <label>
            {kind === "nested" ? "Subgroups in each group" : "Replicates in each data set"}
            <input type="number" min={1} max={512} value={reps} onChange={(e) => setReps(e.target.value)} />
          </label>
        )}
        {(look.sheets?.length ?? 0) > 1 && (
          <label>
            Worksheet
            <select value={look.sheet} onChange={(e) => void inspect({ sheet: e.target.value })}>
              {look.sheets?.map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
        )}
        {look.delimiter && (
          <label>
            Columns are separated by
            <select
              value={look.delimiter}
              onChange={(e) => void inspect({ delimiter: e.target.value })}
            >
              {["comma", "semicolon", "tab", "pipe", "space"].map((d) => (
                <option key={d} value={d}>
                  {d[0].toUpperCase() + d.slice(1)}
                </option>
              ))}
            </select>
          </label>
        )}
        {(look.delimiter || look.decimal !== ".") && (
          <label>
            Decimals look like
            <select
              value={look.decimal ?? ""}
              onChange={(e) => void inspect({ ...current, decimal: e.target.value })}
            >
              {!look.decimal && <option value="">Choose…</option>}
              <option value=".">1.5</option>
              <option value=",">1,5</option>
            </select>
          </label>
        )}
      </div>
      <label className="checkRow">
        <input
          type="checkbox"
          checked={look.header}
          onChange={(e) => void inspect({ ...current, header: e.target.checked })}
        />
        First row holds column titles
      </label>
      <p>{FIRST[kind]}</p>
    </Frame>
  );
}

export function ExportTable({ id, title, close, notify }: { id: string; title: string } & Dialog) {
  const [format, setFormat] = useState(native ? "xlsx" : "pzfx"),
    [whole, setWhole] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const prism = format === "pzfx" || format === "xml";
  return (
    <Frame
      title="Export data"
      close={close}
      busy={busy}
      error={error}
      action="Export"
      run={async () => {
        setBusy(true);
        setError("");
        try {
          if (native) {
            const q = { op: "tableTool", task: "export", id, format, whole: prism && whole, name: title };
            if (!(await rpc(q))) return;
          } else download(await rpc<string>({ op: "exportPrism", ids: whole ? [] : [id] }), `${title}.${format}`);
          notify(prism && whole ? "Project tables exported" : "Table exported");
          close();
        } catch (e) {
          setError(plain(e));
        } finally {
          setBusy(false);
        }
      }}
    >
      <label>
        File format
        <select value={format} onChange={(e) => setFormat(e.target.value)}>
          {native && (
            <>
              <option value="xlsx">Excel (.xlsx)</option>
              <option value="csv">CSV (.csv)</option>
              <option value="txt">Text, tab separated (.txt)</option>
              <option value="tsv">Text, tab separated (.tsv)</option>
            </>
          )}
          <option value="pzfx">Prism (.pzfx)</option>
          <option value="xml">Prism XML (.xml)</option>
        </select>
      </label>
      {prism && (
        <label>
          What to export
          <select value={whole ? "all" : "one"} onChange={(e) => setWhole(e.target.value === "all")}>
            <option value="one">This table</option>
            <option value="all">Every table and note in the project</option>
          </select>
        </label>
      )}
      <p>
        {prism
          ? "Opens in Prism 5 or later. Excluded values stay marked. Graphs and results are not included."
          : "Excluded values are left blank."}
      </p>
    </Frame>
  );
}

const FIGURES: [string, string][] = [
  ["pdf", "PDF · vector"],
  ["svg", "SVG · vector"],
  ["eps", "EPS · vector"],
  ["emf", "EMF · Windows metafile"],
  ["wmf", "WMF · older Windows metafile"],
  ["png", "PNG"],
  ["tiff", "TIFF"],
  ["jpg", "JPG"],
  ["bmp", "BMP"],
];
const COLORS: Record<string, [string, string][]> = {
  png: [["RGB", "RGB"], ["Gray", "Grayscale"]],
  tiff: [["RGB", "RGB"], ["CMYK", "CMYK"], ["Gray", "Grayscale"]],
  jpg: [["RGB", "RGB"], ["CMYK", "CMYK"], ["Gray", "Grayscale"]],
  bmp: [["RGB", "RGB"], ["Gray", "Grayscale"]],
};

export function Publish({ pages, title, close, notify }: Dialog & { pages: string[]; title?: string }) {
  const [format, setFormat] = useState("pdf"),
    [dpi, setDpi] = useState("600"),
    [mode, setMode] = useState("RGB"),
    [clear, setClear] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const colors = COLORS[format];
  const canClear = (format === "png" || format === "tiff") && mode === "RGB";
  return (
    <Frame
      title="Publish figure"
      close={close}
      busy={busy}
      error={error}
      action="Save figure"
      run={async () => {
        setBusy(true);
        setError("");
        const settings = colors
          ? { dpi, mode, background: canClear && clear ? "transparent" : "white" }
          : {};
        try {
          if (!(await rpc({ op: "tableTool", task: "figure", format, pages, name: title, ...settings }))) return;
          notify("Figure exported");
          close();
        } catch (e) {
          setError(plain(e));
        } finally {
          setBusy(false);
        }
      }}
    >
      <label>
        Format
        <select
          value={format}
          onChange={(e) => {
            const next = e.target.value;
            setFormat(next);
            if (!COLORS[next]?.some(([m]) => m === mode)) setMode("RGB");
          }}
        >
          {(pages.length > 1 ? FIGURES.slice(0, 1) : FIGURES).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
              {pages.length > 1 ? " · all pages" : ""}
            </option>
          ))}
        </select>
      </label>
      {colors && (
        <>
          <label>
            Resolution
            <select name="dpi" value={dpi} onChange={(e) => setDpi(e.target.value)}>
              {[100, 150, 300, 600, 1200].map((n) => (
                <option key={n} value={n}>
                  {n} DPI
                </option>
              ))}
            </select>
          </label>
          <label>
            Color
            <select name="mode" value={mode} onChange={(e) => setMode(e.target.value)}>
              {colors.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {canClear && (
            <label className="checkRow">
              <input type="checkbox" checked={clear} onChange={(e) => setClear(e.target.checked)} />
              Transparent background
            </label>
          )}
        </>
      )}
      <p>Keeps the figure's physical size.</p>
    </Frame>
  );
}
