// Draws a graph or layout sheet on its own, for documents and exports.
import { rpc } from "./bridge";
import type { DAGNode, GraphDataPayload, Session } from "./model";
import { buildVectorScene, sceneToSvgString } from "./graphs/scene";

export type Layout = Extract<DAGNode["payload"], { kind: "layout" }>;
export type Figure = { width: number; height: number; svg: string };

const esc = (v: string) =>
  v.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");

export async function drawGraph(id: string): Promise<Figure> {
  const source = await rpc<GraphDataPayload>({ op: "getGraphData", id });
  const scene = buildVectorScene(source);
  return {
    width: scene.widthPt,
    height: scene.heightPt,
    svg: sceneToSvgString(scene),
  };
}

export function captionOf(layout: Layout, nodes: DAGNode[]) {
  const info = nodes.find((n) => n.id === layout.info)?.payload;
  return layout.caption.replace(/\{\{([^{}]+)\}\}/g, (all, k) =>
    info?.kind === "info" && Object.hasOwn(info.constants, k)
      ? info.constants[k]
      : all,
  );
}

export function pageSvg(
  layout: Layout,
  page: number,
  figures: Record<string, Figure>,
  caption: string,
) {
  const content = layout.panels
    .map((p, i) => {
      if (p.page !== page) return "";
      const fig = figures[p.graph];
      if (!fig) return "";
      const s = Math.min(p.width / fig.width, (p.height - 15) / fig.height);
      const svg = fig.svg
        .slice(
          fig.svg.indexOf(">", fig.svg.indexOf("<svg")) + 1,
          fig.svg.lastIndexOf("</svg>"),
        )
        .replaceAll('id="plot-clip"', 'id="clip' + i + '"')
        .replaceAll(
          'clip-path="url(#plot-clip)"',
          'clip-path="url(#clip' + i + ')"',
        );
      return `<g transform="translate(${p.x} ${p.y})"><text x="0" y="12" font-weight="bold" font-size="12">${esc(p.label)}</text><g transform="translate(${(p.width - s * fig.width) / 2} ${15 + (p.height - 15 - s * fig.height) / 2}) scale(${s})">${svg}</g></g>`;
    })
    .join("");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${layout.width}pt" height="${layout.height}pt" viewBox="0 0 ${layout.width} ${layout.height}" font-family="Arial"><rect width="${layout.width}" height="${layout.height}" fill="#ffffff"/>${content}<text x="20" y="${layout.height - 20}" font-size="11">${esc(caption)}</text></svg>`;
}

/** One picture of a graph, or of the first page of a layout. */
export async function drawSheet(
  session: Session,
  node: DAGNode,
): Promise<string> {
  if (node.payload.kind !== "layout") return (await drawGraph(node.id)).svg;
  const layout = node.payload;
  const ids = [...new Set(layout.panels.map((p) => p.graph))];
  const drawn = await Promise.all(
    ids.map(async (id) => [id, await drawGraph(id)] as const),
  );
  return pageSvg(
    layout,
    0,
    Object.fromEntries(drawn),
    captionOf(layout, session.document.nodes),
  );
}
