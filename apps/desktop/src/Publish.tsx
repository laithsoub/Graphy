import { useState } from "react";
import { X } from "lucide-react";
import { rpc } from "./bridge";
import type { Change } from "./Sheets";

type Dialog = { close: () => void; notify: (msg: string) => void };
export function FileTools({
  id,
  change,
  close,
  notify,
  kind,
}: { id?: string; kind?: string; change: Change } & Dialog) {
  const [task, setTask] = useState(id ? "export" : "import"),
    [busy, setBusy] = useState(false);
  return (
    <div className="shade">
      <form
        role="dialog"
        aria-label="Table files"
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          setBusy(true);
          const q = {
            ...Object.fromEntries(new FormData(e.currentTarget)),
            op: "tableTool",
            task,
            id,
          };
          try {
            if (task === "export") {
              if (await rpc(q)) {
                notify("Table exported");
                close();
              }
            } else if (await change(q)) close();
          } catch (err) {
            notify(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="flex items-center">
          <h2>Table files</h2>
          <button className="ml-auto" type="button" onClick={close}>
            <X />
          </button>
        </div>
        <label>
          Task
          <select value={task} onChange={(e) => setTask(e.target.value)}>
            <option value="import">Import Excel or delimited text</option>
            {id && <option value="export">Export active table</option>}
          </select>
        </label>
        {task === "import" ? (
          <>
            <label>
              New table name
              <input name="title" defaultValue="Imported data" required />
            </label>
            <label>
              Table type
              <select name="kind">
                <option value="multipleVariables">Multiple Variables</option>
                <option value="column">Column</option>
                <option value="xy">XY</option>
                <option value="grouped">Grouped</option>
                <option value="contingency">Contingency</option>
              </select>
            </label>
            <p>
              Use a first worksheet or UTF-8 CSV or TSV with column headings.
              Excel formulas use cached values. For XY, Grouped and Contingency,
              include X or row labels in the first column. Use one column per
              data set.
            </p>
          </>
        ) : (
          <>
            <label>
              File format
              <select name="format">
                <option value="xlsx">Excel workbook</option>
                <option value="csv">CSV</option>
                <option value="tsv">TSV</option>
                {["xy", "column", "grouped"].includes(kind ?? "") && (
                  <option value="pzfx">Prism XML · data only</option>
                )}
              </select>
            </label>
            <p>
              Excel and text exports leave excluded cells blank. Prism XML
              includes exclusions. Only the active table is exported.
            </p>
          </>
        )}
        <button className="primary" disabled={busy}>
          {busy ? "Working…" : task === "export" ? "Export" : "Choose file"}
        </button>
      </form>
    </div>
  );
}
export function Publish({
  pages,
  close,
  notify,
}: Dialog & { pages: string[] }) {
  const [format, setFormat] = useState("pdf"),
    [busy, setBusy] = useState(false);
  const raster = format === "png" || format === "tiff";
  return (
    <div className="shade">
      <form
        role="dialog"
        aria-label="Publish figure"
        onSubmit={async (e) => {
          e.preventDefault();
          if (busy) return;
          setBusy(true);
          try {
            if (
              await rpc({
                op: "tableTool",
                task: "figure",
                format,
                pages,
                ...Object.fromEntries(new FormData(e.currentTarget)),
              })
            ) {
              notify("Figure exported");
              close();
            }
          } catch (err) {
            notify(String(err));
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="flex items-center">
          <h2>Publish figure</h2>
          <button type="button" className="ml-auto" onClick={close}>
            <X />
          </button>
        </div>
        <label>
          Format
          <select value={format} onChange={(e) => setFormat(e.target.value)}>
            <option value="pdf">
              PDF · vector{pages.length > 1 ? " · all pages" : ""}
            </option>
            {pages.length === 1 && (
              <>
                <option value="eps">EPS · vector</option>
                <option value="emf">EMF · Windows metafile</option>
                <option value="png">PNG · RGB</option>
                <option value="tiff">TIFF · LZW</option>
              </>
            )}
          </select>
        </label>
        {raster && (
          <label>
            Resolution
            <select name="dpi" defaultValue="600">
              {[300, 600, 1200].map((n) => (
                <option key={n} value={n}>
                  {n} DPI
                </option>
              ))}
            </select>
          </label>
        )}
        {format === "tiff" && (
          <label>
            Color
            <select name="mode">
              <option>RGB</option>
              <option>CMYK</option>
            </select>
          </label>
        )}
        <p>
          Preserves the physical dimensions of the figure. Check fonts, colors
          and symbols before submission.
        </p>
        <button className="primary" disabled={busy}>
          {busy ? "Rendering…" : "Save figure"}
        </button>
      </form>
    </div>
  );
}
