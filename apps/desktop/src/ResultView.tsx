import { ExplorationPlot } from "./ExplorationPlot";
import { useSheetCommands } from "./commands";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ChartNoAxesCombined,
  CheckCircle2,
  Clock,
  Copy,
  Loader2,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { PcaPlot } from "./PcaPlot";
import { RocPlot } from "./RocPlot";
import { native, rpc, copyText } from "./bridge";
import {
  isResultNode,
  type ResultNode,
  type ResultQuery,
  type ResultTable,
  type Session,
} from "./model";

type Props = {
  node: ResultNode;
  session: Session;
  onSelectNode: (id: string) => void;
  onConfigure: (query: ResultQuery) => void;
  onCreateGraph?: (sourceId: string, resultId: string) => void;
  onDelete: (analysisId: string, title: string) => void;
  onRerun: (analysisId: string) => void;
  notify: (msg: string) => void;
};

function formatCell(
  val: string | number | boolean | null,
  type: string,
): string {
  if (val === null || val === undefined) return "—";
  if (type === "boolean") return val ? "Yes" : "No";
  if (type === "int64") return Number(val).toLocaleString();
  if (type === "float64") {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    if (n === 0) return "0";
    const abs = Math.abs(n);
    if (abs < 1e-4 || abs >= 1e6) return n.toExponential(4);
    return Number(n.toPrecision(5)).toString();
  }
  return String(val);
}

function tableToTsv(tbl: ResultTable): string {
  const head = tbl.columns.map((c) => c.title).join("\t");
  const body = tbl.rows
    .map((r) =>
      r.map((v) => (v === null || v === undefined ? "" : String(v))).join("\t"),
    )
    .join("\r\n");
  return head + "\r\n" + body;
}

/** Plain words for what stopped an analysis. The message below says why. */
function failureTitle(code: number) {
  if (code === -32011) return "This analysis does not fit the data yet";
  if (code === -32012) return "No reliable answer could be found";
  if (code === -32014) return "This is too large to calculate";
  return "The analysis could not finish";
}

export function ResultView({
  node,
  session,
  onSelectNode,
  onConfigure,
  onCreateGraph,
  onDelete,
  onRerun,
  notify,
}: Props) {
  const [query, setQuery] = useState<ResultQuery | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [showProv, setShowProv] = useState(false);

  const nodeState = session.nodeStates?.[node.id];
  const refreshKey = `${node.id}:${session.document.revision}:${nodeState?.status ?? ""}:${nodeState?.generation ?? ""}:${nodeState?.progress ?? ""}`;

  useEffect(() => {
    let live = true;
    rpc<ResultQuery>({ op: "getResult", id: node.id })
      .then((res) => {
        if (live) {
          setQuery(res);
          setLoadErr("");
        }
      })
      .catch((e) => {
        if (live) setLoadErr(String(e));
      });
    return () => {
      live = false;
    };
  }, [refreshKey]);

  const analysisId =
    query?.analysisId ??
    node.inputs.find((i) => i.slot === "analysis")?.source ??
    "";
  const siblings = session.document.nodes.filter(
    (n): n is ResultNode =>
      isResultNode(n) &&
      n.inputs.some((i) => i.slot === "analysis" && i.source === analysisId),
  );
  const sourceNode = query?.sourceId
    ? session.document.nodes.find((n) => n.id === query.sourceId)
    : undefined;

  const activeTab = query?.cache?.tabs.find((t) => t.id === node.payload.tab);
  const status = query?.status ?? nodeState?.status ?? "dirty";

  async function copyTable(tbl: ResultTable) {
    try {
      await copyText(tableToTsv(tbl));
      notify(`Copied “${tbl.title}” as TSV`);
    } catch {
      notify("Clipboard access unavailable.");
    }
  }

  function stepTab(by: number) {
    const index = siblings.findIndex((n) => n.id === node.id);
    if (index >= 0)
      onSelectNode(
        siblings[(index + by + siblings.length) % siblings.length].id,
      );
  }
  useSheetCommands({
    nextTab: () => stepTab(1),
    previousTab: () => stepTab(-1),
    configure: () => query && onConfigure(query),
    rerun: () => analysisId && onRerun(analysisId),
    resultGraph: () =>
      query?.sourceId && onCreateGraph?.(query.sourceId, node.id),
    copyResult: async () => {
      try {
        if (!activeTab?.tables.length) {
          notify("No result tables available.");
          return;
        }
        await copyText(
          activeTab.tables.map(tableToTsv).join("\n\n"),
        );
        notify("Copied result tables");
      } catch {
        notify("Clipboard access unavailable.");
      }
    },
  });
  return (
    <article className="resultWorkspace">
      <div className="titleRow flex items-center">
        <div className="min-w-0">
          <h1 className="truncate">{query?.analysisTitle ?? node.title}</h1>
          <div className="resultSub flex items-center gap-2">
            {sourceNode && (
              <button
                className="linkChip"
                onClick={() => onSelectNode(sourceNode.id)}
              >
                <ArrowLeft />
                Source: {sourceNode.title}
              </button>
            )}
            <span className={`badge ${status}`}>
              {status === "clean" && <CheckCircle2 />}
              {status === "running" && <Loader2 className="spin" />}
              {status === "dirty" && <Clock />}
              {(status === "failed" || status === "blocked") && <XCircle />}
              {status === "clean"
                ? "Up to date"
                : status === "running"
                  ? `Computing${query?.progress != null ? ` (${Math.round(query.progress * 100)}%)` : "…"}`
                  : status === "dirty"
                    ? "Queued"
                    : status === "failed"
                      ? "Failed"
                      : "Blocked"}
            </span>
            {query?.stale && <span className="badge stale">Stale preview</span>}
          </div>
        </div>
        <div className="ml-auto flex items-center gap-2">
          {query?.sourceId && onCreateGraph && (
            <button
              className="graphBtn"
              onClick={() => onCreateGraph(query.sourceId!, node.id)}
            >
              <ChartNoAxesCombined />
              New graph
            </button>
          )}
          {query && (
            <button onClick={() => onConfigure(query)}>
              <Settings2 />
              Configure
            </button>
          )}
          {analysisId && (
            <button onClick={() => onRerun(analysisId)}>
              <RefreshCw />
              Recompute
            </button>
          )}
          {analysisId && (
            <button
              className="dangerGhost"
              onClick={() =>
                onDelete(analysisId, query?.analysisTitle ?? node.title)
              }
            >
              <Trash2 />
              Delete
            </button>
          )}
        </div>
      </div>

      <div className="sheet resultSheet">
        {siblings.length > 1 && (
          <div className="resultTabs flex items-center">
            {siblings.map((sib) => {
              const tabSpec = query?.definition.tabs.find(
                (t) => t.id === sib.payload.tab,
              );
              return (
                <button
                  key={sib.id}
                  className={sib.id === node.id ? "activeTab" : ""}
                  onClick={() => onSelectNode(sib.id)}
                >
                  {tabSpec?.title ?? sib.payload.tab}
                </button>
              );
            })}
          </div>
        )}

        <div className="resultBody">
          {loadErr && (
            <div className="callout error">
              <XCircle />
              <div>{loadErr}</div>
            </div>
          )}

          {!native && status !== "clean" && !query?.cache && (
            <div className="callout info">
              <AlertTriangle />
              <div>
                Statistical computation runs in the offline Python 3.12 worker
                bundled with the Graphy Windows desktop app. The browser edition
                only previews already-cached results saved in `.graphy` files.
              </div>
            </div>
          )}

          {query?.stale && (
            <div className="callout warn">
              <Clock />
              <div>
                Source data or options changed. Showing the previous result
                while the new generation computes. Stale results are excluded
                from exports.
              </div>
            </div>
          )}

          {query?.error && (
            <div className="callout error">
              <XCircle />
              <div>
                <strong>{failureTitle(query.error.code)}</strong>
                <p>{query.error.message}</p>
                <div className="flex gap-2">
                  <button type="button" onClick={() => onConfigure(query)}>
                    Change settings
                  </button>
                  {query.sourceId && (
                    <button type="button" onClick={() => onSelectNode(query.sourceId!)}>
                      Go to the data
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {query?.cache && query.cache.warnings.length > 0 && (
            <div className="callout warn">
              <AlertTriangle />
              <div>
                <strong>Scientific notes &amp; warnings</strong>
                <ul>
                  {query.cache.warnings.map((w, idx) => (
                    <li key={idx}>{w.message}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}

          {query?.cache && activeTab && (
            <ExplorationPlot
              key={node.id}
              cache={query.cache}
              tab={activeTab.id}
              operation={query.definition.operation}
              stale={!!query.stale || status !== "clean"}
            />
          )}
          {query?.definition.operation === "variables.pca" &&
            query.cache &&
            activeTab && (
              <PcaPlot
                key={node.id + ":" + query.cache.provenance.inputFingerprint}
                cache={query.cache}
                tab={activeTab.id}
              />
            )}
          {((query?.definition.operation === "variables.logistic" &&
            activeTab?.id === "roc") ||
            (query?.definition.operation === "column.roc" &&
              activeTab?.id === "curve")) &&
            query.cache && (
              <RocPlot
                key={node.id + ":" + query.cache.provenance.inputFingerprint}
                cache={query.cache}
                operation={query.definition.operation}
              />
            )}
          {activeTab ? (
            activeTab.tables.length > 0 ? (
              activeTab.tables.map((tbl) => (
                <section key={tbl.id} className="resTableWrap">
                  <div className="resTableHead flex items-center">
                    <h3>{tbl.title}</h3>
                    <span className="dimCount">
                      {tbl.rows.length.toLocaleString()} rows
                    </span>
                    <button
                      className="ml-auto"
                      onClick={() => void copyTable(tbl)}
                    >
                      <Copy />
                      Copy TSV
                    </button>
                  </div>
                  <div className="resTableScroll">
                    <table className="resTable">
                      <thead>
                        <tr>
                          {tbl.columns.map((c) => (
                            <th
                              key={c.key}
                              className={
                                c.type === "float64" || c.type === "int64"
                                  ? "num"
                                  : ""
                              }
                            >
                              {c.title}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {tbl.rows.length === 0 ? (
                          <tr>
                            <td
                              colSpan={tbl.columns.length}
                              className="emptyRow"
                            >
                              No rows in this result table.
                            </td>
                          </tr>
                        ) : (
                          tbl.rows.slice(0, 500).map((row, rIdx) => (
                            <tr key={rIdx}>
                              {row.map((cell, cIdx) => {
                                const col = tbl.columns[cIdx];
                                const isNum =
                                  col.type === "float64" ||
                                  col.type === "int64";
                                const text = formatCell(cell, col.type);
                                const isStars =
                                  col.key === "stars" &&
                                  typeof cell === "string" &&
                                  cell.startsWith("*");
                                return (
                                  <td
                                    style={
                                      tbl.id === "matrix" &&
                                      typeof cell === "number"
                                        ? {
                                            backgroundColor:
                                              cell >= 0
                                                ? "rgba(13,148,136," +
                                                  Math.abs(cell) * 0.35 +
                                                  ")"
                                                : "rgba(235,114,64," +
                                                  Math.abs(cell) * 0.4 +
                                                  ")",
                                            fontWeight:
                                              rIdx === cIdx - 1 ? 650 : 450,
                                          }
                                        : undefined
                                    }
                                    key={col.key}
                                    className={isNum ? "num" : ""}
                                  >
                                    {isStars ? (
                                      <span className="sigPill">{text}</span>
                                    ) : (
                                      text
                                    )}
                                  </td>
                                );
                              })}
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                    {tbl.rows.length > 500 && (
                      <div className="truncNote">
                        Showing first 500 of {tbl.rows.length.toLocaleString()}{" "}
                        rows. Use Copy TSV to export all rows.
                      </div>
                    )}
                  </div>
                </section>
              ))
            ) : (
              <div className="emptyTab">
                No tabular rows on this tab for the current analysis options.
              </div>
            )
          ) : (
            !query?.error && (
              <div className="emptyTab">
                {status === "running"
                  ? "Running statistical computation in offline Python 3.12 worker…"
                  : "Waiting for worker result…"}
              </div>
            )
          )}
        </div>

        {query?.cache?.provenance && (
          <div className="provBar">
            <button
              className="provToggle"
              onClick={() => setShowProv(!showProv)}
            >
              <ShieldCheck />
              Provenance · {query.cache.provenance.operation} v
              {query.cache.provenance.operationVersion} · Python{" "}
              {query.cache.provenance.pythonVersion} ·{" "}
              <code>
                {query.cache.provenance.inputFingerprint.slice(0, 12)}
              </code>
            </button>
            {showProv && (
              <div className="provDetails">
                <div>
                  <strong>Worker build:</strong>{" "}
                  {query.cache.provenance.workerBuildId}
                </div>
                <div>
                  <strong>Packages:</strong>{" "}
                  {Object.entries(query.cache.provenance.packages)
                    .map(([k, v]) => `${k} ${v}`)
                    .join(", ")}
                </div>
                <div>
                  <strong>Input SHA-256:</strong>{" "}
                  <code>{query.cache.provenance.inputFingerprint}</code>
                </div>
                <div>
                  <strong>Options:</strong>{" "}
                  <code>{JSON.stringify(query.cache.provenance.options)}</code>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </article>
  );
}
