import { useEffect, useRef, useState, type PointerEvent } from "react";
import {
  Camera,
  Clipboard,
  Download,
  ImagePlus,
  Trash2,
  X,
} from "lucide-react";
import { domToCanvas } from "modern-screenshot";
import { zipSync, strToU8 } from "fflate";
import { native, rpc, copyPng, copyText } from "./bridge";
import "./feedback.css";

type Report = {
  id: string;
  created: string;
  category: string;
  message: string;
  area: string;
  build: string;
  image?: string;
};
type Target = { area: string; node: HTMLElement };
function targets(sheet: string) {
  const list: Target[] = [];
  const modal = Array.from(
    document.querySelectorAll<HTMLElement>(
      ".shade form, .shade [role=dialog],.tourCard:not(.first)",
    ),
  ).at(-1);
  if (modal)
    list.push({
      area:
        modal.getAttribute("aria-label") ||
        modal.querySelector("h2")?.textContent ||
        "Dialog",
      node: modal,
    });
  const article = document.querySelector<HTMLElement>(".workspace > article");
  if (article) list.push({ area: sheet, node: article });
  const chart = document.querySelector<HTMLElement>(".graphPaper, .paper");
  if (chart) list.push({ area: "Figure", node: chart });
  const inspector = document.querySelector<HTMLElement>(".graphInspector");
  if (inspector) list.push({ area: "Graph inspector", node: inspector });
  list.push({ area: "Graphy window", node: document.querySelector("main")! });
  return list;
}

// Separate from project recovery. Never serialize reports into shared project files.
function storage(action: "list" | "put" | "delete", item?: Report) {
  return new Promise<Report[]>((resolve, reject) => {
    const request = indexedDB.open("graphy-feedback", 1);
    request.onupgradeneeded = () =>
      request.result.createObjectStore("reports", { keyPath: "id" });
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      const tx = db.transaction(
        "reports",
        action === "list" ? "readonly" : "readwrite",
      );
      const store = tx.objectStore("reports");
      if (action === "put") store.put(item!);
      if (action === "delete") store.delete(item!.id);
      const all = store.getAll();
      tx.oncomplete = () => {
        db.close();
        resolve(
          (all.result as Report[]).sort((a, b) =>
            b.created.localeCompare(a.created),
          ),
        );
      };
      tx.onabort = () => {
        db.close();
        reject(tx.error);
      };
    };
  });
}
function description({ created, build, category, message, area }: Report) {
  return [build, created, area, category, "", message].join("\r\n");
}
function pngBytes(png: string) {
  return Uint8Array.from(atob(png.split(",")[1]), (c) => c.charCodeAt(0));
}
async function exportZip(report: Report) {
  const { image, ...meta } = report;
  const zip = zipSync(
    {
      "feedback.txt": strToU8(description(report)),
      "report.json": strToU8(JSON.stringify(meta, null, 2)),
      ...(image ? { "screenshot.png": pngBytes(image) } : {}),
    },
    { level: 0 },
  );
  const name = "Graphy-feedback-" + report.id.slice(0, 8) + ".zip";
  if (native) {
    let binary = "";
    for (let i = 0; i < zip.length; i += 32768)
      binary += String.fromCharCode(...zip.subarray(i, i + 32768));
    return rpc<boolean>({ op: "saveFeedback", archive: btoa(binary) });
  }
  const a = document.createElement("a");
  a.download = name;
  a.href = URL.createObjectURL(
    new Blob([new Uint8Array(zip)], { type: "application/zip" }),
  );
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  return true;
}
function encode(canvas: HTMLCanvasElement) {
  if (!canvas.width || !canvas.height) throw Error("No image available.");
  const png = canvas.toDataURL("image/png");
  if (!png.startsWith("data:image/png;") || png.length > 16 * 1024 * 1024)
    throw Error("Image too large. Try a smaller area.");
  return png;
}
function Preview({ png, edit }: { png: string; edit: (v: string) => void }) {
  const start = useRef<[number, number] | undefined>(undefined);
  const [box, setBox] = useState<number[]>();
  function point(e: PointerEvent<HTMLImageElement>): [number, number] {
    const r = e.currentTarget.getBoundingClientRect();
    const clamp = (n: number) => Math.max(0, Math.min(1, n));
    return [
      clamp((e.clientX - r.left) / r.width),
      clamp((e.clientY - r.top) / r.height),
    ];
  }
  return (
    <div className="proof">
      <div>
        <img
          src={png}
          draggable={false}
          alt="Feedback screenshot"
          onPointerDown={(e) => {
            if (e.button !== 0) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            start.current = point(e);
          }}
          onPointerMove={(e) => {
            if (!start.current) return;
            const [x, y] = start.current,
              [a, b] = point(e);
            setBox([
              Math.min(x, a),
              Math.min(y, b),
              Math.abs(x - a),
              Math.abs(y - b),
            ]);
          }}
          onPointerCancel={() => {
            start.current = undefined;
            setBox(undefined);
          }}
          onPointerUp={(e) => {
            const origin = start.current;
            start.current = undefined;
            setBox(undefined);
            if (!origin) return;
            const img = e.currentTarget,
              [x, y] = origin,
              [a, b] = point(e),
              w = img.naturalWidth,
              h = img.naturalHeight;
            if (Math.abs(x - a) * w < 2 || Math.abs(y - b) * h < 2) return;
            const canvas = document.createElement("canvas");
            canvas.width = w;
            canvas.height = h;
            const ctx = canvas.getContext("2d")!;
            ctx.drawImage(img, 0, 0);
            ctx.fillStyle = "#101820";
            ctx.fillRect(
              Math.floor(Math.min(x, a) * w),
              Math.floor(Math.min(y, b) * h),
              Math.ceil(Math.abs(x - a) * w) + 1,
              Math.ceil(Math.abs(y - b) * h) + 1,
            );
            edit(encode(canvas));
          }}
        />
        {box && (
          <span
            style={{
              left: box[0] * 100 + "%",
              top: box[1] * 100 + "%",
              width: box[2] * 100 + "%",
              height: box[3] * 100 + "%",
            }}
          />
        )}
      </div>
    </div>
  );
}

export function Feedback({
  sheet,
  close,
}: {
  sheet: string;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [areas] = useState(() => targets(sheet));
  const [index, select] = useState(0);
  const [reports, list] = useState<Report[]>([]);
  const [report, set] = useState<Report>(() => ({
    id: crypto.randomUUID(),
    created: new Date().toISOString(),
    area: areas[0].area,
    category: "Bug",
    message: "",
    build: "Graphy 0.10.0",
  }));
  const [busy, work] = useState(false),
    [status, say] = useState(""),
    [undo, backup] = useState<string>();
  const upload = useRef<HTMLInputElement>(null);
  const patch = (v: Partial<Report>) => {
    say("");
    set((r) => ({ ...r, ...v }));
  };
  async function run(fn: () => Promise<void>) {
    if (busy) return;
    work(true);
    say("");
    try {
      await fn();
    } catch (err) {
      say(String(err).replace(/^Error: /, ""));
    } finally {
      work(false);
    }
  }
  async function capture(i: number) {
    const { node, area } = areas[i];
    if (!node.isConnected)
      throw Error(
        "The original view has closed. Reopen feedback from another sheet.",
      );
    const { width, height } = node.getBoundingClientRect();
    const canvas = await domToCanvas(node, {
      width,
      height,
      scale: Math.min(devicePixelRatio || 1, 2, 3200 / Math.max(width, height)),
      backgroundColor: "#ffffff",
      font: false,
      features: { restoreScrollPosition: true },
      style: {
        margin: "0",
        left: "0",
        top: "0",
        position: "relative",
        transform: "none",
      },
      filter: (n) =>
        !(
          n instanceof Element &&
          n.matches(
            "input[type=password],.tokenBox,[data-no-capture],.toast,.feedbackWindow,.tourCard.first,.menuPopup",
          )
        ),
    });
    patch({ area, image: encode(canvas) });
    backup(undefined);
  }
  useEffect(() => {
    const d = dialog.current!;
    d.showModal();
    void storage("list")
      .then(list)
      .catch((e) => say(String(e)));
    void rpc<{
      currentVersion: string;
      currentShortCommit: string;
      runNumber?: number;
    }>({ op: "getSettings" })
      .then((s) =>
        set((r) =>
          r.id !== report.id
            ? r
            : {
                ...r,
                build:
                  "Graphy " +
                  s.currentVersion +
                  (s.runNumber ? " · Build #" + s.runNumber : "") +
                  " · " +
                  s.currentShortCommit,
              },
        ),
      )
      .catch(() => {});
    d.querySelector("textarea")?.focus();
    return () => d.close();
  }, []);
  function attach(f: File) {
    void run(async () => {
      if (
        !["image/png", "image/jpeg", "image/webp"].includes(f.type) ||
        f.size > 12 * 1024 * 1024
      )
        throw Error("Choose a PNG, JPEG or WebP under 12 MiB.");
      const image = await createImageBitmap(f);
      try {
        const scale = Math.min(1, 3200 / Math.max(image.width, image.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.round(image.width * scale);
        canvas.height = Math.round(image.height * scale);
        canvas
          .getContext("2d")!
          .drawImage(image, 0, 0, canvas.width, canvas.height);
        patch({ image: encode(canvas) });
        backup(undefined);
      } finally {
        image.close();
      }
    });
  }
  const existing = reports.find((r) => r.id === report.id);
  const modified = existing
    ? JSON.stringify(existing) !== JSON.stringify(report)
    : Boolean(report.message || report.image);
  const discard = () =>
    !modified || window.confirm("Discard unsaved feedback changes?");
  const exit = () => {
    if (!busy && discard()) close();
  };
  const canSave = Boolean(report.message.trim()) && !busy;
  return (
    <dialog
      className="feedbackWindow"
      data-no-capture
      ref={dialog}
      aria-label="Feedback"
      onCancel={(e) => {
        e.preventDefault();
        exit();
      }}
      onKeyDown={(e) => e.stopPropagation()}
      onPaste={(e) => {
        const f = e.clipboardData.files[0];
        if (f) {
          e.preventDefault();
          attach(f);
        }
      }}
    >
      <div className="fbHead">
        <h2>Feedback</h2>
        <select
          aria-label="Saved feedback"
          value={existing?.id ?? ""}
          disabled={busy}
          onChange={(e) => {
            if (!discard()) return;
            const item = reports.find((r) => r.id === e.target.value);
            set(
              item ?? {
                id: crypto.randomUUID(),
                build: report.build,
                created: new Date().toISOString(),
                area: areas[0].area,
                category: "Bug",
                message: "",
              },
            );
            select(0);
            backup(undefined);
            say("");
          }}
        >
          <option value="">New report</option>
          {reports.map((r) => (
            <option key={r.id} value={r.id}>
              {r.area} · {r.message.slice(0, 36)}
            </option>
          ))}
        </select>
        <button aria-label="Close feedback" disabled={busy} onClick={exit}>
          <X />
        </button>
      </div>
      <fieldset disabled={busy}>
        <div className="fbBody">
          <div>
            <div className="fbMeta">{report.build}</div>
            <label>
              Window or sheet
              <input
                value={report.area}
                maxLength={120}
                onChange={(e) => patch({ area: e.target.value })}
              />
            </label>
            <label>
              Type
              <select
                value={report.category}
                onChange={(e) => patch({ category: e.target.value })}
              >
                {["Bug", "Suggestion", "Question", "Other"].map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
            </label>
            <label>
              Feedback text
              <textarea
                placeholder="What happened? What did you expect?"
                maxLength={10000}
                value={report.message}
                onChange={(e) => patch({ message: e.target.value })}
              />
            </label>
            <p>
              Saved reports stay on this computer. Send on GitHub opens a filled-in
              issue for you to submit.
            </p>
          </div>
          <div>
            <div className="fbRow">
              <select
                aria-label="Capture area"
                value={index}
                onChange={(e) => select(Number(e.target.value))}
              >
                {areas.map((a, i) => (
                  <option value={i} key={i}>
                    {a.area}
                  </option>
                ))}
              </select>
              <button onClick={() => void run(() => capture(index))}>
                <Camera />
                Capture
              </button>
            </div>
            {report.image ? (
              <Preview
                png={report.image}
                edit={(image) => {
                  backup(report.image);
                  patch({ image });
                }}
              />
            ) : (
              <button
                className="emptyShot"
                onClick={() => void run(() => capture(index))}
              >
                <Camera />
                Capture the selected view
              </button>
            )}
            <div className="fbRow">
              <input
                hidden
                ref={upload}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) attach(f);
                  e.target.value = "";
                }}
              />
              <button onClick={() => upload.current?.click()}>
                <ImagePlus />
                Attach image
              </button>
              {undo && (
                <button
                  onClick={() => {
                    patch({ image: undo });
                    backup(undefined);
                  }}
                >
                  Undo redaction
                </button>
              )}
              {report.image && (
                <button
                  onClick={() => {
                    patch({ image: undefined });
                    backup(undefined);
                  }}
                >
                  <Trash2 />
                  Remove
                </button>
              )}
            </div>
            <p>
              {report.image
                ? "Drag over private details to black them out before sharing."
                : "You can also paste an image with Ctrl+V. Only Graphy views can be captured."}
            </p>
          </div>
        </div>
        <div role="status">{busy ? "Working…" : status}</div>
        <div className="fbRow fbBottom">
          {existing && (
            <button
              onClick={() => {
                if (window.confirm("Delete this saved report?"))
                  void run(async () => {
                    await storage("delete", existing);
                    close();
                  });
              }}
            >
              <Trash2 />
              Delete
            </button>
          )}
          <button
            disabled={!canSave}
            onClick={() =>
              void run(async () => {
                await copyText(description(report));
                say("Copied report text.");
              })
            }
          >
            <Clipboard />
            Copy text
          </button>
          {report.image && (
            <button
              onClick={() =>
                void run(async () => {
                  await copyPng(report.image!);
                  say("Copied image.");
                })
              }
            >
              Copy image
            </button>
          )}
          <button
            className="ml-auto"
            disabled={!canSave}
            title="Opens a filled-in GitHub issue. You submit it there."
            onClick={() =>
              void run(async () => {
                const first = report.message.trim().split("\n")[0].slice(0, 80);
                await rpc({
                  op: "reportOnline",
                  title: `${report.category}: ${first}`,
                  body: description(report),
                });
                if (report.image) await copyPng(report.image);
                list(await storage("put", report));
                say(
                  report.image
                    ? "Opened in your browser. Press Ctrl+V there to add the image, then submit."
                    : "Opened in your browser. Submit it there.",
                );
              })
            }
          >
            Send on GitHub
          </button>
          <button
            disabled={!canSave}
            onClick={() =>
              void run(async () => {
                if (await exportZip(report)) say("Exported feedback ZIP.");
              })
            }
          >
            <Download />
            Export ZIP
          </button>
          <button
            className="primary"
            disabled={!canSave}
            onClick={() =>
              void run(async () => {
                list(await storage("put", report));
                say("Saved on this computer.");
              })
            }
          >
            Save feedback
          </button>
        </div>
      </fieldset>
    </dialog>
  );
}
