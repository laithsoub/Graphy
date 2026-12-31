import { useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { Check, Copy, FileText, Presentation, X } from "lucide-react";
import { native, rpc } from "./bridge";
import { drawSheet } from "./figures";
import type { DAGNode, Session } from "./model";

export type Destination = "clipboard" | "powerpoint" | "word";
type Kind = "graphy" | "prism" | "picture";
type Notify = (msg: string) => void;

/** Sends a sheet to Office. The message says what a double-click there will do. */
export async function sendToOffice(
  session: Session,
  node: DAGNode,
  to: Destination,
  as: Kind = "graphy",
): Promise<string> {
  const svg = await drawSheet(session, node);
  if (as === "picture" && to === "clipboard")
    return rpc<string>({ op: "tableTool", task: "copy", pages: [svg] });
  return rpc<string>({
    op: "office",
    to,
    as,
    id: node.id,
    svg,
    title: node.title,
    tables: sourceTables(session, node),
  });
}

/** Data tables a sheet is drawn from. */
function sourceTables(session: Session, node: DAGNode): string[] {
  const nodes = new Map(session.document.nodes.map((n) => [n.id, n]));
  const seen = new Set<string>();
  const visit = (id: string) => {
    if (seen.has(id)) return;
    seen.add(id);
    nodes.get(id)?.inputs.forEach((i) => visit(i.source));
  };
  visit(node.id);
  return [...seen].filter((id) => nodes.get(id)?.payload.kind === "data");
}

export function OfficeDialog({
  session,
  node,
  close,
  notify,
}: {
  session: Session;
  node: DAGNode;
  close: () => void;
  notify: Notify;
}) {
  const [as, setAs] = useState<Kind>("graphy"),
    [prism, setPrism] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    rpc<string>({ op: "tableTool", task: "detect", clsid: "" })
      .then((found) => setPrism(!found.startsWith("No ")))
      .catch(() => {});
  }, []);
  const send = async (to: Destination) => {
    setBusy(true);
    setError("");
    try {
      notify(await sendToOffice(session, node, to, as));
      close();
    } catch (e) {
      setError(String(e).replace(/^Error: /, ""));
      setBusy(false);
    }
  };
  const option = (value: Kind, title: string, hint: string) => (
    <button
      type="button"
      className="opItem"
      aria-pressed={as === value}
      onClick={() => setAs(value)}
    >
      <div className="opHead">
        <strong>{title}</strong>
        {as === value && <Check />}
      </div>
      <span>{hint}</span>
    </button>
  );
  return (
    <div className="shade">
      <form
        role="dialog"
        aria-modal="true"
        aria-label="Send to Office"
        className="fileForm"
        onSubmit={(e) => e.preventDefault()}
      >
        <div className="flex items-center">
          <h2>Send to Office</h2>
          <button className="ml-auto" type="button" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        <div className="opList" role="group" aria-label="Double-click opens">
          {option("graphy", "Editable in Graphy", "Double-click it in the document to change it here.")}
          {prism &&
            option("prism", "Editable in Prism", "Sends the data table. Prism draws its own graph.")}
          {option("picture", "Picture only", "For readers without Graphy. Cannot be edited.")}
        </div>
        {error && (
          <p role="alert" className="fileError">
            {error}
          </p>
        )}
        <div className="sendRow">
          <button type="button" disabled={busy} className="primary" onClick={() => void send("powerpoint")}>
            <Presentation />
            PowerPoint
          </button>
          <button type="button" disabled={busy} className="primary" onClick={() => void send("word")}>
            <FileText />
            Word
          </button>
          {as !== "prism" && (
            <button type="button" disabled={busy} onClick={() => void send("clipboard")}>
              <Copy />
              Copy
            </button>
          )}
        </div>
        <p>
          {busy
            ? "Working…"
            : as === "graphy"
              ? "Only this graph and its data travel with the document, not the rest of the project."
              : ""}
        </p>
      </form>
    </div>
  );
}

export type Embedded = { document: string | null };

/** The sheet a document holds: a layout, or its only graph. */
export const embeddedSheet = (session: Session) =>
  session.document.nodes.find((n) => n.payload.kind === "layout") ??
  session.document.nodes.find((n) => n.payload.kind === "graph");

/** Editing a graph that lives in a document: stores every change there. */
export function EmbeddedBar({
  session,
  document: name,
  notify,
}: {
  session: Session;
  document: string | null;
  notify: Notify;
}) {
  const [state, setState] = useState("");
  const node = embeddedSheet(session);
  const status = node && session.nodeStates?.[node.id]?.status;
  const revision = session.document.revision;
  const stored = useRef(revision);
  const latest = useRef<() => Promise<void>>(async () => {});
  latest.current = async () => {
    if (!node || stored.current === revision) return;
    setState("Updating the document…");
    try {
      await rpc({ op: "embedUpdate", id: node.id, svg: await drawSheet(session, node) });
      stored.current = revision;
      setState("Document updated");
    } catch (e) {
      setState("");
      notify(String(e));
    }
  };
  useEffect(() => {
    if (status && status !== "clean") return;
    const timer = setTimeout(() => void latest.current(), 700);
    return () => clearTimeout(timer);
  }, [revision, status]);
  const finish = async () => {
    await latest.current();
    await rpc({ op: "embedClose" }).catch((e) => notify(String(e)));
  };
  const end = useRef(finish);
  end.current = finish;
  useEffect(() => {
    if (!native) return;
    const stop = listen("embedded-close", () => void end.current());
    return () => void stop.then((f) => f());
  }, []);
  return (
    <div className="embedBar" role="status">
      <strong>{name || "Office document"}</strong>
      <span>{state || "Changes go straight to the document."}</span>
      <button className="primary" onClick={() => void finish()}>
        <Check />
        Return to document
      </button>
    </div>
  );
}
