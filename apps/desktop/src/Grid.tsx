import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useMemo,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import {
  ArrowDownAZ,
  ArrowUpAZ,
  Ban,
  BetweenHorizontalEnd,
  BetweenHorizontalStart,
  BetweenVerticalEnd,
  BetweenVerticalStart,
  ChevronDown,
  ChevronUp,
  ClipboardPaste,
  Copy,
  Eraser,
  Link2,
  Minus,
  PenLine,
  Plus,
  Scissors,
  TableColumnsSplit,
  TableRowsSplit,
  X,
} from "lucide-react";
import { ContextMenu, tool, type MenuItem } from "./Ribbon";
import {
  bands,
  letters,
  subcolumnLabel,
  type Cell,
  type DataNode,
  type Point,
  type Rect,
  type Session,
  type TableDerivation,
} from "./model";
import { expression } from "./FormulaEditor";
import { rpc, copyText, pasteText } from "./bridge";
import { useSheetCommands } from "./commands";

function derivationLabel(d: TableDerivation): string {
  switch (d.kind) {
    case "transform":
      return `Transform (${d.transformKind})`;
    case "transformConcentrations":
      return `Conc (${d.fromUnit} → ${d.toUnit})`;
    case "normalize":
      return `Normalize (${d.scale === "fraction" ? "0–1" : "0–100%"})`;
    case "pruneRows":
      return `Prune (${d.mode === "averageBlocks" ? "avg" : "every"} ${d.step})`;
    case "transpose":
      return "Transpose";
    case "fractionOfTotal":
      return `Fraction of ${d.basis}`;
    case "rowStatistics":
      return `Row stats (${d.metric})`;
    case "filter":
      return `Filter (${d.rules.length})`;
  }
}

function fmtStat(v: number): string {
  if (!Number.isFinite(v)) return "—";
  if (Math.abs(v) < 1e-12) return "0";
  const a = Math.abs(v);
  if (a >= 1e5 || a < 1e-3) return v.toExponential(2);
  return Number(v.toPrecision(4)).toString();
}

const palette = [
  ["#ebf2ff", "#315fbe"],
  ["#f1edfc", "#7752b7"],
  ["#fdf1e6", "#ab5d20"],
  ["#e3f6f0", "#147662"],
];
const derivedPalette = [
  ["#dff5e8", "#126b44"],
  ["#d7f2e3", "#0f6340"],
  ["#e3f7ec", "#16734a"],
  ["#daf3e6", "#116942"],
];
const clamp = (v: number, lo: number, hi: number) =>
  Math.max(lo, Math.min(v, hi));
function bounds(a: Point, b: Point): Rect {
  return {
    r: Math.min(a.r, b.r),
    c: Math.min(a.c, b.c),
    h: Math.abs(a.r - b.r) + 1,
    w: Math.abs(a.c - b.c) + 1,
  };
}
const READ_ONLY = "This table is calculated from another one. Change the source table instead.";
type Props = {
  node: DataNode;
  session: Session;
  change: (input: Record<string, unknown>) => Promise<boolean>;
  notify: (msg: string) => void;
  rename: (id: string, title: string) => void;
  calculate: (index: number, row: number, editing: boolean) => void;
  jumpTarget?: { row: number; col: number; nonce: number } | null;
  onSelectNode?: (id: string) => void;
};
export function Grid({
  node,
  session,
  change,
  notify,
  rename,
  calculate,
  jumpTarget,
  onSelectNode,
}: Props) {
  const {
    id,
    payload: { table },
  } = node;
  const derivation = table.derivation;
  const isDerived = Boolean(derivation);
  const sourceInput = node.inputs.find((inp) => inp.slot === "source");
  const sourceNode = sourceInput
    ? session.document.nodes.find((n) => n.id === sourceInput.source)
    : undefined;
  const groups = useMemo(() => bands(table.schema), [table.schema]);
  const rows = table.rowCount,
    cols = groups.reduce((n, g) => n + g.count, 0);
  const host = useRef<HTMLDivElement>(null),
    canvas = useRef<HTMLCanvasElement>(null);
  const dragging = useRef(false),
    cancel = useRef(false);
  const [size, setSize] = useState({ w: 800, h: 500 });
  const [zoom, setZoom] = useState(100);
  const [scroll, setScroll] = useState({ x: 0, y: 0 });
  const [start, setStart] = useState<Point>({ r: 0, c: 0 }),
    [end, setEnd] = useState<Point>({ r: 0, c: 0 });
  const [editor, setEditor] = useState<{ point: Point; value: string } | null>(
    null,
  );
  const [tile, setTile] = useState<{ r: number; c: number; cells: Cell[][] }>({
    r: 0,
    c: 0,
    cells: [],
  });
  const [ready, setReady] = useState(false);
  const rect = bounds(start, end);
  const quickStats = useMemo(() => {
    const nums: number[] = [];
    const rMax = Math.min(rect.r + rect.h, tile.r + tile.cells.length);
    const rMin = Math.max(rect.r, tile.r);
    for (let r = rMin; r < rMax && nums.length < 2500; r++) {
      const rowCells = tile.cells[r - tile.r];
      if (!rowCells) continue;
      const cMax = Math.min(rect.c + rect.w, tile.c + rowCells.length);
      const cMin = Math.max(rect.c, tile.c);
      for (let c = cMin; c < cMax && nums.length < 2500; c++) {
        const cell = rowCells[c - tile.c];
        if (!cell || cell[1] || !cell[0]) continue;
        const n = Number(cell[0]);
        if (Number.isFinite(n)) nums.push(n);
      }
    }
    if (nums.length < 2) return null;
    const n = nums.length;
    const mean = nums.reduce((a, b) => a + b, 0) / n;
    const variance = nums.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1);
    const sd = Math.sqrt(variance);
    const sem = sd / Math.sqrt(n);
    const sorted = [...nums].sort((a, b) => a - b);
    const mid = Math.floor(n / 2);
    const median = n % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
    return { n, mean, sd, sem, median };
  }, [rect.r, rect.c, rect.h, rect.w, tile]);
  const variables =
    table.schema.kind === "multipleVariables"
      ? table.schema.columns
      : undefined;
  const formula = variables?.[start.c]?.formula;
  const z = zoom / 100,
    side = Math.round(Math.max(51, 15 + String(rows).length * 8) * z),
    rh = Math.round(33 * z),
    head = Math.round(70 * z);
  const cw = Math.max(
    Math.round(100 * z),
    Math.min(Math.floor((size.w - side) / cols), Math.round(174 * z)),
  );
  const fullW = side + cols * cw,
    fullH = head + rows * rh;
  const scrollW = Math.min(fullW, 8_000_000),
    scrollH = Math.min(fullH, 8_000_000);
  const scaleX = Math.max(1, (fullW - size.w) / Math.max(1, scrollW - size.w)),
    scaleY = Math.max(1, (fullH - size.h) / Math.max(1, scrollH - size.h));
  const x = Math.round(scroll.x * scaleX),
    y = Math.round(scroll.y * scaleY);
  const r0 = clamp(Math.floor(y / rh), 0, rows - 1),
    c0 = clamp(Math.floor(x / cw), 0, cols - 1);
  const r1 = Math.min(rows, r0 + Math.ceil((size.h - head) / rh) + 2),
    c1 = Math.min(cols, c0 + Math.ceil((size.w - side) / cw) + 2);
  const R = Math.max(0, Math.floor(r0 / 16) * 16 - 8),
    C = Math.max(0, Math.floor(c0 / 8) * 8 - 4);
  const H = Math.min(rows - R, Math.ceil(size.h / rh) + 50),
    W = Math.min(cols - C, Math.ceil(size.w / cw) + 24);
  function get(r: number, c: number): Cell {
    return tile.cells[r - tile.r]?.[c - tile.c] ?? ["", false];
  }
  function focus() {
    host.current?.focus({ preventScroll: true });
  }
  useLayoutEffect(() => {
    const el = host.current!;
    const resize = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    resize();
    focus();
    document.fonts.ready.then(() => setReady(true));
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    let live = true;
    rpc<Cell[][]>({ op: "tile", id, rect: { r: R, c: C, h: H, w: W } })
      .then((cells) => {
        if (live) setTile({ r: R, c: C, cells });
      })
      .catch((e) => {
        if (live) notify(String(e));
      });
    return () => {
      live = false;
    };
  }, [id, session.document.revision, R, C, H, W]);
  useLayoutEffect(() => {
    if (start.r >= rows || end.r >= rows || start.c >= cols || end.c >= cols) {
      const p = {
        r: Math.min(start.r, rows - 1),
        c: Math.min(start.c, cols - 1),
      };
      setStart(p);
      setEnd(p);
    }
  }, [rows, cols]);
  useLayoutEffect(() => {
    const cv = canvas.current!,
      ctx = cv.getContext("2d")!,
      dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(size.w * dpr);
    cv.height = Math.round(size.h * dpr);
    ctx.scale(dpr, dpr);
    ctx.fillStyle = "#fff";
    ctx.fillRect(0, 0, size.w, size.h);
    function box(left: number, top: number, w: number, h: number, bg: string) {
      ctx.fillStyle = bg;
      ctx.fillRect(left, top, w, h);
      ctx.strokeStyle = "#e3e7ed";
      ctx.lineWidth = 1;
      ctx.strokeRect(left + 0.5, top + 0.5, w, h);
    }
    function text(
      s: string,
      px: number,
      py: number,
      color: string,
      weight = 450,
      align: CanvasTextAlign = "center",
      fs = 13,
      limit = cw - 12,
    ) {
      ctx.font = weight + " " + fs * z + 'px "Inter Variable", sans-serif';
      ctx.fillStyle = color;
      ctx.textBaseline = "middle";
      ctx.textAlign = align;
      if (s.length > Math.ceil(limit / 4))
        s = s.slice(0, Math.ceil(limit / 4)) + "…";
      if (ctx.measureText(s).width > limit) {
        while (s.length > 1 && ctx.measureText(s + "…").width > limit)
          s = s.slice(0, -1);
        s += "…";
      }
      ctx.fillText(s, px, py);
    }
    const left = (c: number) => side + c * cw - x,
      top = (r: number) => head + r * rh - y;
    const picked = (r: number, c: number) =>
      r >= rect.r && r < rect.r + rect.h && c >= rect.c && c < rect.c + rect.w;
    const split = Math.round(head * 0.55);
    ctx.save();
    ctx.beginPath();
    ctx.rect(side, head, size.w - side, size.h - head);
    ctx.clip();
    for (let r = r0; r < r1; r++)
      for (let c = c0; c < c1; c++) {
        const a = left(c),
          b = top(r),
          [v, ex] = get(r, c);
        box(
          a,
          b,
          cw,
          rh,
          picked(r, c)
            ? isDerived
              ? "#cfeede"
              : "#e0f3ee"
            : c === 0 && !("columns" in table.schema)
              ? isDerived
                ? "#eaf7f0"
                : "#f8fafc"
              : isDerived
                ? "#f5fcf8"
                : "#fff",
        );
        if (v) {
          const label =
            (c === 0 && "rowFactor" in table.schema) ||
            (table.schema.kind === "multipleVariables" &&
              table.schema.columns[c].role !== "continuous");
          const tx = label ? a + 11 : a + cw - 14;
          text(
            v,
            tx,
            b + rh / 2 + 1,
            ex || (variables?.[c].formula && v.startsWith("#"))
              ? "#aa5450"
              : isDerived
                ? "#134730"
                : "#223047",
            c === 0 ? 550 : 440,
            label ? "left" : "right",
            13,
            cw - 22,
          );
          if (ex) {
            const width = Math.min(cw - 16, ctx.measureText(v).width + 5);
            ctx.fillStyle = "#b05855";
            ctx.fillRect(label ? tx : tx - width + 2, b + rh / 2, width, 1.5);
          }
        }
      }
    ctx.strokeStyle = isDerived ? "#15804f" : "#008574";
    ctx.lineWidth = 2;
    ctx.strokeRect(
      left(rect.c) + 1,
      top(rect.r) + 1,
      rect.w * cw - 1,
      rect.h * rh - 1,
    );
    ctx.fillStyle = isDerived ? "#15804f" : "#008574";
    ctx.fillRect(left(rect.c + rect.w) - 3, top(rect.r + rect.h) - 3, 6, 6);
    ctx.restore();
    for (let r = r0; r < r1; r++) {
      const selected = r >= rect.r && r < rect.r + rect.h;
      box(
        0,
        top(r),
        side,
        rh,
        selected ? "#d8f1ea" : isDerived ? "#edf8f1" : "#f6f8fa",
      );
      text(
        String(r + 1),
        side / 2,
        top(r) + rh / 2 + 1,
        selected ? "#087666" : isDerived ? "#3d7a5e" : "#798393",
        550,
        "center",
        11,
        side - 4,
      );
    }
    ctx.save();
    ctx.beginPath();
    ctx.rect(side, 0, size.w - side, head + 1);
    ctx.clip();
    const activePal = isDerived ? derivedPalette : palette;
    for (const g of groups) {
      if (g.start + g.count <= c0 || g.start >= c1) continue;
      const a = left(g.start),
        w = g.count * cw;
      const [bg, fg] =
        g.index < 0
          ? isDerived
            ? ["#d6f0e1", "#145c3c"]
            : ["#edf1f6", "#40506a"]
          : activePal[g.index % activePal.length];
      box(a, 0, w, split, bg);
      const l = Math.max(a, side),
        right = Math.min(size.w, a + w);
      text(
        g.title,
        (l + right) / 2,
        split / 2 + 1,
        fg,
        650,
        "center",
        13,
        Math.max(10, right - l - 12),
      );
      for (
        let i = Math.max(g.start, c0);
        i < Math.min(g.start + g.count, c1);
        i++
      ) {
        const on = i >= rect.c && i < rect.c + rect.w;
        box(
          left(i),
          split,
          cw,
          head - split,
          on ? "#dcf3ed" : isDerived ? "#eef9f2" : "#f8f9fb",
        );
        const isSummary =
          g.layout?.mode === "meanSdN" ||
          g.layout?.mode === "meanSemN" ||
          g.layout?.mode === "meanUpperLower";
        const label =
          table.schema.kind === "multipleVariables"
            ? letters(g.index) +
              " · " +
              (variables?.[i].formula
                ? "ƒx " + variables[i].formula!.kind
                : table.schema.columns[i].role)
            : g.index < 0
              ? "x" in table.schema
                ? "X"
                : "Row"
              : isSummary
                ? subcolumnLabel(g, i - g.start, table.schema.kind)
                : g.count === 1
                  ? letters(g.index)
                  : letters(g.index) + ":" + (i - g.start + 1);
        text(
          label,
          left(i) + cw / 2,
          split + (head - split) / 2 + 1,
          on ? "#067767" : isDerived ? "#246648" : "#667286",
          600,
          "center",
          11,
        );
      }
    }
    ctx.restore();
    box(0, 0, side, head, isDerived ? "#d8f2e3" : "#f3f5f8");
    text(isDerived ? "ƒx" : "#", side / 2, head / 2, isDerived ? "#157047" : "#9099a8", 600);
  }, [size, scroll, zoom, tile, groups, start, end, ready, isDerived]);
  function move(r: number, c: number, extend = false) {
    const p = { r: clamp(r, 0, rows - 1), c: clamp(c, 0, cols - 1) };
    if (!extend) setStart(p);
    setEnd(p);
    const el = host.current!;
    // Key repeats can arrive before the browser posts its previous scroll event.
    // Read the live offsets so a Home → End jump always requests the selected tile.
    const currentX = Math.round(el.scrollLeft * scaleX);
    const currentY = Math.round(el.scrollTop * scaleY);
    if (p.c * cw < currentX) el.scrollLeft = Math.floor((p.c * cw) / scaleX);
    else if ((p.c + 1) * cw + side > currentX + size.w)
      el.scrollLeft = Math.ceil(((p.c + 1) * cw + side - size.w) / scaleX);
    if (p.r * rh < currentY) el.scrollTop = Math.floor((p.r * rh) / scaleY);
    else if ((p.r + 1) * rh + head > currentY + size.h)
      el.scrollTop = Math.ceil(((p.r + 1) * rh + head - size.h) / scaleY);
    if (el.scrollLeft !== scroll.x || el.scrollTop !== scroll.y)
      setScroll({ x: el.scrollLeft, y: el.scrollTop });
  }
  useEffect(() => {
    if (!jumpTarget) return;
    move(jumpTarget.row, jumpTarget.col, false);
    focus();
  }, [jumpTarget?.nonce]);
  function hit(
    e: PointerEvent<HTMLDivElement> | React.MouseEvent<HTMLDivElement>,
  ) {
    const b = host.current!.getBoundingClientRect(),
      px = e.clientX - b.left,
      py = e.clientY - b.top;
    return {
      r: py < head ? -1 : Math.floor((py - head + y) / rh),
      c: px < side ? -1 : Math.floor((px - side + x) / cw),
      py,
    };
  }
  function down(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    const { r, c, py } = hit(e);
    if (c >= cols || r >= rows) return;
    focus();
    if (r < 0 || c < 0) {
      const band = groups.find((g) => c >= g.start && c < g.start + g.count);
      const entire = py < head * 0.55 && band;
      setStart({ r: Math.max(0, r), c: entire ? band.start : Math.max(0, c) });
      setEnd({
        r: r < 0 ? rows - 1 : r,
        c: c < 0 ? cols - 1 : entire ? band.start + band.count - 1 : c,
      });
      return;
    }
    dragging.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    move(r, c, e.shiftKey);
  }
  function edit(value = get(start.r, start.c)[0], point = start) {
    if (isDerived) {
      notify(READ_ONLY);
      return;
    }
    if (variables?.[point.c]?.formula) {
      calculate(point.c, point.r, true);
      return;
    }
    cancel.current = false;
    setEditor({ value, point });
  }
  function commit(value: string, dr = 0, dc = 0) {
    if (!editor || cancel.current) return;
    cancel.current = true;
    const point = editor.point;
    setEditor(null);
    if (!isDerived && value !== get(point.r, point.c)[0])
      void change({ op: "edit", id, ...point, text: value });
    if (dr || dc) {
      focus();
      move(point.r + dr, point.c + dc);
    }
  }
  function paste(text: string) {
    if (isDerived) {
      notify(READ_ONLY);
      focus();
      return;
    }
    void change({ op: "paste", id, r: rect.r, c: rect.c, text });
    focus();
  }
  async function copy(cut = false) {
    try {
      const t = await rpc<string>({ op: "copy", id, rect });
      await copyText(t);
      if (cut && !isDerived) {
        if (!host.current || revision.current !== session.document.revision) {
          notify(
            "Selection copied. The sheet changed, so the original cells were kept.",
          );
          return;
        }
        await change({ op: "clear", id, rect });
      } else notify("Copied " + rect.w * rect.h + " cells");
    } catch (e) {
      notify(String(e));
    }
    focus();
  }
  function action(op: string) {
    if (isDerived) {
      notify(READ_ONLY);
      focus();
      return;
    }
    void change({ op, id, rect });
    focus();
  }
  function key(e: KeyboardEvent<HTMLDivElement>) {
    const ctrl = e.ctrlKey || e.metaKey,
      k = e.key.toLowerCase(),
      { r, c } = end;
    if (ctrl) {
      if (k === "c") {
        e.preventDefault();
        void copy();
      }
      if (k === "a") {
        e.preventDefault();
        setStart({ r: 0, c: 0 });
        setEnd({ r: rows - 1, c: cols - 1 });
      }
      if (k === "e") {
        e.preventDefault();
        action("exclude");
      }
      if (k === "f") {
        e.preventDefault();
        openFind();
      }
      if (k === "end" || k === "home") {
        e.preventDefault();
        move(
          k === "end" ? rows - 1 : 0,
          k === "end" ? cols - 1 : 0,
          e.shiftKey,
        );
      }
      return;
    }
    const keys: Record<string, number[]> = {
      arrowup: [-1, 0],
      arrowdown: [1, 0],
      arrowleft: [0, -1],
      arrowright: [0, 1],
      enter: [e.shiftKey ? -1 : 1, 0],
      tab: [0, e.shiftKey ? -1 : 1],
      pageup: [-Math.max(1, r1 - r0 - 3), 0],
      pagedown: [Math.max(1, r1 - r0 - 3), 0],
      home: [0, -c],
      end: [0, cols - 1 - c],
    };
    if (keys[k]) {
      e.preventDefault();
      move(
        r + keys[k][0],
        c + keys[k][1],
        e.shiftKey && k !== "tab" && k !== "enter",
      );
    } else if (k === "delete" || k === "backspace") {
      e.preventDefault();
      action("clear");
    } else if (k === "f2") {
      e.preventDefault();
      edit();
    } else if (!e.altKey && e.key.length === 1) {
      e.preventDefault();
      edit(e.key);
    }
  }
  const revision = useRef(session.document.revision);
  revision.current = session.document.revision;
  const [special, showSpecial] = useState<string>();
  const [transpose, flip] = useState(false);
  function pasteBlock(text: string, transposed: boolean) {
    if (!transposed) {
      paste(text);
      return;
    }
    const rows = text
      .replace(/\r\n?/g, "\n")
      .replace(/\n$/, "")
      .split("\n")
      .map((line) => line.split("\t"));
    const cols = rows[0].length;
    if (rows.length * cols > 1048576 || rows.some((r) => r.length !== cols)) {
      notify("Paste a rectangular selection of up to 1,048,576 cells.");
      return;
    }
    paste(
      Array.from({ length: cols }, (_, i) =>
        rows.map((r) => r[i]).join("\t"),
      ).join("\n") + "\n",
    );
  }
  async function readClipboard(mode: "plain" | "special" | "transpose") {
    try {
      const text = await pasteText();
      if (!host.current) return;
      if (mode === "special") {
        flip(false);
        showSpecial(text);
      } else if (text) pasteBlock(text, mode === "transpose");
    } catch {
      if (mode === "special") showSpecial("");
      else notify("Clipboard unavailable. Use Ctrl+V or Paste special.");
    }
  }
  useSheetCommands({
    copy: () => copy(),
    cut: () => copy(true),
    paste: () => readClipboard("plain"),
    transpose: () => readClipboard("transpose"),
    pasteSpecial: () => readClipboard("special"),
    clear: () => action("clear"),
    exclude: () => action("exclude"),
    all: () => {
      setStart({ r: 0, c: 0 });
      setEnd({ r: rows - 1, c: cols - 1 });
      focus();
    },
    row: () => {
      setStart({ r: rect.r, c: 0 });
      setEnd({ r: rect.r + rect.h - 1, c: cols - 1 });
      focus();
    },
    column: () => {
      setStart({ r: 0, c: rect.c });
      setEnd({ r: rows - 1, c: rect.c + rect.w - 1 });
      focus();
    },
    in: () => setZoom((z) => Math.min(150, z + 10)),
    out: () => setZoom((z) => Math.max(70, z - 10)),
    actual: () => setZoom(100),
  });
  // Rows, data sets, and find and replace.
  const [menuAt, showMenu] = useState<{ x: number; y: number }>();
  const [search, setSearch] = useState<{ text: string; with: string; whole: boolean }>();
  const [hits, setHits] = useState<[number, number][]>([]);
  const [hitAt, setHitAt] = useState(0);
  const findField = useRef<HTMLInputElement>(null);
  const single = table.schema.kind === "partsOfWhole";
  const bandAt = (c: number) => groups.find((g) => c >= g.start && c < g.start + g.count)!;
  /** Data sets touched by the selection, without the X or row title column. */
  const touched = groups.filter((g) => g.index >= 0 && g.start < rect.c + rect.w && g.start + g.count > rect.c);
  function alter(input: Record<string, unknown>) {
    if (isDerived) notify(READ_ONLY);
    else void change({ id, ...input });
    focus();
  }
  const addSet = (after: number) => {
    const near = touched.at(after ? -1 : 0);
    alter({ op: "insertSeries", at: near ? near.index + after : after ? groups.at(-1)!.index + 1 : 0 });
  };
  const deleteRows = () => alter({ op: "deleteRows", at: rect.r, count: rect.h });
  const deleteSets = () =>
    touched.length
      ? alter({ op: "deleteSeries", series: touched.map((g) => g.id) })
      : notify("Select a cell in the data set to delete.");
  const sort = (descending: boolean) => alter({ op: "sortTable", column: start.c, descending });
  const renameSet = () => {
    const band = bandAt(start.c);
    rename(band.id, band.title);
  };
  function openFind() {
    setSearch((s) => s ?? { text: "", with: "", whole: false });
    requestAnimationFrame(() => findField.current?.select());
  }
  useEffect(() => {
    if (!search?.text.trim()) {
      setHits([]);
      return;
    }
    let live = true;
    rpc<[number, number][]>({ op: "find", id, text: search.text, whole: search.whole })
      .then((found) => {
        if (!live) return;
        setHits(found);
        setHitAt((i) => Math.min(i, Math.max(0, found.length - 1)));
      })
      .catch((e) => live && notify(String(e)));
    return () => {
      live = false;
    };
  }, [search?.text, search?.whole, id, session.document.revision]);
  function step(by: number) {
    if (!hits.length) return;
    // The first match is not skipped when nothing has been shown yet.
    const [r, c] = hits[hitAt];
    const at = start.r === r && start.c === c ? (hitAt + by + hits.length) % hits.length : hitAt;
    setHitAt(at);
    move(hits[at][0], hits[at][1]);
  }
  useSheetCommands({
    insertRow: () => alter({ op: "insertRows", at: rect.r, count: rect.h }),
    insertRowBelow: () => alter({ op: "insertRows", at: rect.r + rect.h, count: rect.h }),
    addRows: () => alter({ op: "extend", rows: 20 }),
    deleteRows,
    insertDataSet: () => addSet(0),
    insertDataSetRight: () => addSet(1),
    deleteDataSet: deleteSets,
    renameDataSet: renameSet,
    sortUp: () => sort(false),
    sortDown: () => sort(true),
    find: openFind,
    calculate: () =>
      variables?.some((v) => v.role === "continuous")
        ? calculate(start.c, start.r, false)
        : notify("A formula needs at least one numeric variable."),
  });
  const cellMenu = (): MenuItem[] => {
    const free = (run: () => unknown) => (isDerived ? undefined : run);
    const many = rect.h > 1 ? `${rect.h} rows` : "row";
    return [
      tool("Cut", Scissors, free(() => copy(true))),
      tool("Copy", Copy, () => copy(), { key: "Ctrl+C" }),
      tool("Paste", ClipboardPaste, free(() => readClipboard("plain")), { key: "Ctrl+V" }),
      "-",
      tool(ex ? "Include" : "Exclude", Ban, free(() => action("exclude")), { key: "Ctrl+E" }),
      tool("Clear", Eraser, free(() => action("clear")), { key: "Delete" }),
      "-",
      tool(`Insert ${many} above`, BetweenHorizontalStart, free(() => alter({ op: "insertRows", at: rect.r, count: rect.h }))),
      tool(`Insert ${many} below`, BetweenHorizontalEnd, free(() => alter({ op: "insertRows", at: rect.r + rect.h, count: rect.h }))),
      tool(`Delete ${many}`, TableRowsSplit, free(deleteRows)),
      "-",
      ...(single
        ? []
        : [
            tool("Insert data set before", BetweenVerticalStart, free(() => addSet(0))),
            tool("Insert data set after", BetweenVerticalEnd, free(() => addSet(1))),
            tool(touched.length > 1 ? `Delete ${touched.length} data sets` : "Delete data set", TableColumnsSplit, touched.length ? free(deleteSets) : undefined),
          ]),
      tool("Rename column…", PenLine, renameSet),
      "-",
      tool("Sort rows, smallest first", ArrowDownAZ, free(() => sort(false))),
      tool("Sort rows, largest first", ArrowUpAZ, free(() => sort(true))),
    ];
  };
  const [value, ex] = get(start.r, start.c);
  const address = letters(start.c) + (start.r + 1);
  return (
    <>
      {special !== undefined && (
        <div
          className="shade"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              showSpecial(undefined);
              focus();
            }
          }}
        >
          <form
            role="dialog"
            aria-label="Paste special"
            onSubmit={(e) => {
              e.preventDefault();
              pasteBlock(special, transpose);
              showSpecial(undefined);
            }}
          >
            <h2>Paste special</h2>
            <label>
              Tab-separated values
              <textarea
                rows={7}
                autoFocus
                value={special}
                onChange={(e) => showSpecial(e.target.value)}
              />
            </label>
            <label className="checkRow">
              <input
                type="checkbox"
                checked={transpose}
                onChange={(e) => flip(e.target.checked)}
              />
              Transpose rows and columns
            </label>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => {
                  showSpecial(undefined);
                  focus();
                }}
              >
                Cancel
              </button>
              <button className="primary" disabled={!special}>
                Paste values
              </button>
            </div>
          </form>
        </div>
      )}
      {isDerived && derivation && (
        <div className="tools derivedTools flex items-center">
          <div className="derivedBanner flex items-center" data-testid="green-grid-banner">
            <span className="derivedPill">Calculated · {derivationLabel(derivation)}</span>
            {sourceNode && onSelectNode && (
              <button type="button" className="sourceJumpBtn" onClick={() => onSelectNode(sourceNode.id)}>
                <Link2 />
                Source: {sourceNode.title}
              </button>
            )}
            <span>Updates by itself when the source changes.</span>
          </div>
        </div>
      )}
      {search && (
        <form
          className="findBar"
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            step(1);
          }}
          onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            e.stopPropagation();
            setSearch(undefined);
            focus();
          }}
        >
          <input
            ref={findField}
            autoFocus
            aria-label="Find in table"
            placeholder="Find"
            value={search.text}
            onChange={(e) => {
              setSearch({ ...search, text: e.target.value });
              setHitAt(0);
            }}
          />
          <output>{search.text.trim() ? (hits.length ? `${hitAt + 1} of ${hits.length}` : "No match") : ""}</output>
          <button type="button" aria-label="Previous match" disabled={!hits.length} onClick={() => step(-1)}>
            <ChevronUp />
          </button>
          <button aria-label="Next match" disabled={!hits.length}>
            <ChevronDown />
          </button>
          <label>
            <input type="checkbox" checked={search.whole} onChange={(e) => setSearch({ ...search, whole: e.target.checked })} />
            Whole cell
          </label>
          {!isDerived && (
            <>
              <input
                aria-label="Replace with"
                placeholder="Replace with"
                value={search.with}
                onChange={(e) => setSearch({ ...search, with: e.target.value })}
              />
              <button
                type="button"
                disabled={!hits.length}
                onClick={() => {
                  const n = hits.length;
                  void change({ op: "replace", id, text: search.text, with: search.with, whole: search.whole }).then(
                    (ok) => ok && notify(`Replaced ${n} value${n > 1 ? "s" : ""}.`),
                  );
                }}
              >
                Replace all
              </button>
            </>
          )}
          <button
            type="button"
            className="ml-auto"
            aria-label="Close find"
            onClick={() => {
              setSearch(undefined);
              focus();
            }}
          >
            <X />
          </button>
        </form>
      )}
      {menuAt && <ContextMenu at={menuAt} items={cellMenu()} close={() => showMenu(undefined)} />}
      <div className="entry flex items-center">
        <span>{address}</span>
        {(() => {
          const activeBand = groups.find(
            (g) => start.c >= g.start && start.c < g.start + g.count,
          );
          const isSum =
            activeBand?.layout?.mode === "meanSdN" ||
            activeBand?.layout?.mode === "meanSemN" ||
            activeBand?.layout?.mode === "meanUpperLower";
          if (!activeBand || !isSum) return null;
          return (
            <span className="subRoleTag" data-testid="subcolumn-role">
              {activeBand.title} ·{" "}
              {subcolumnLabel(activeBand, start.c - activeBand.start, table.schema.kind)}
            </span>
          );
        })()}
        <input
          aria-label="Cell value"
          key={address + "-" + session.document.revision + "-" + value}
          defaultValue={value}
          readOnly={!!formula || isDerived}
          placeholder={
            isDerived
              ? "Calculated cell"
              : formula
                ? "Missing input"
                : "Enter a value"
          }
          onFocus={(e) => e.target.select()}
          onBlur={(e) => {
            if (isDerived) return;
            const field = e.target;
            if (field.value !== value) {
              void change({ op: "edit", id, ...start, text: field.value }).then(
                (ok) => {
                  if (!ok) field.value = value;
                },
              );
            }
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.currentTarget.value = value;
              focus();
            }
            if (e.key === "Enter") {
              focus();
              move(start.r + 1, start.c);
            }
          }}
        />
        {formula && variables && (
          <button
            className="formulaInfo"
            aria-label="Edit formula"
            title={expression(formula, variables)}
            onClick={() => calculate(start.c, start.r, true)}
          >
            <b>ƒx</b>
            <small>{expression(formula, variables)}</small>Edit formula
          </button>
        )}
        {ex && <em>Excluded</em>}
      </div>
      <div className="viewport">
        <div
          role="grid"
          data-derived={isDerived ? "true" : "false"}
          aria-label={
            node.title + ", " + address + " " + value + (ex ? " excluded" : "")
          }
          aria-rowcount={rows}
          aria-colcount={cols}
          ref={host}
          tabIndex={0}
          className="scroll"
          onScroll={(e) =>
            setScroll({
              x: e.currentTarget.scrollLeft,
              y: e.currentTarget.scrollTop,
            })
          }
          onKeyDown={key}
          onPaste={(e) => {
            e.preventDefault();
            paste(e.clipboardData.getData("text/plain"));
          }}
          onPointerDown={down}
          onPointerMove={(e) => {
            if (dragging.current && e.buttons === 1) {
              const { r, c } = hit(e);
              move(r < 0 ? r0 - 1 : r, c < 0 ? c0 - 1 : c, true);
            }
          }}
          onPointerUp={() => (dragging.current = false)}
          onLostPointerCapture={() => (dragging.current = false)}
          onContextMenu={(e) => {
            e.preventDefault();
            const { r, c } = hit(e);
            if (r >= rows || c >= cols) return;
            const inside = (r < 0 || (r >= rect.r && r < rect.r + rect.h)) && (c < 0 || (c >= rect.c && c < rect.c + rect.w));
            if (!inside) {
              setStart({ r: Math.max(0, r), c: Math.max(0, c) });
              setEnd({ r: r < 0 ? rows - 1 : r, c: c < 0 ? cols - 1 : c });
            }
            showMenu({ x: e.clientX, y: e.clientY });
          }}
          onDoubleClick={(e) => {
            const { r, c } = hit(e);
            if (c < 0 || c >= cols || r >= rows) return;
            if (r < 0) {
              const g = groups.find(
                (g) => c >= g.start && c < g.start + g.count,
              )!;
              rename(g.id, g.title);
            } else edit(get(r, c)[0], { r, c });
          }}
        >
          <div style={{ width: scrollW, height: scrollH }} />
        </div>
        <canvas ref={canvas} style={{ width: size.w, height: size.h }} />
        {editor && (
          <input
            className="editor"
            aria-label="Edit cell"
            autoFocus
            defaultValue={editor.value}
            style={{
              left: side + editor.point.c * cw - x,
              top: head + editor.point.r * rh - y,
              width: cw + 1,
              height: rh + 1,
              fontSize: 13 * z,
            }}
            onBlur={(e) => commit(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                cancel.current = true;
                setEditor(null);
                focus();
              }
              if (e.key === "Enter" || e.key === "Tab") {
                e.preventDefault();
                const step = e.shiftKey ? -1 : 1;
                commit(
                  e.currentTarget.value,
                  e.key === "Enter" ? step : 0,
                  e.key === "Tab" ? step : 0,
                );
              }
            }}
          />
        )}
      </div>
      <div className="foot flex items-center">
        <span>{rows.toLocaleString()} rows</span>
        <b>·</b>
        <span>{cols.toLocaleString()} columns</span>
        <i />
        <span>{(rect.w * rect.h).toLocaleString()} selected</span>
        {quickStats && (
          <>
            <i />
            <span className="quickStats" data-testid="quick-stats">
              N={quickStats.n} · Mean {fmtStat(quickStats.mean)} · SD{" "}
              {fmtStat(quickStats.sd)} · SEM {fmtStat(quickStats.sem)} · Med{" "}
              {fmtStat(quickStats.median)}
            </span>
          </>
        )}
        <div className="ml-auto flex items-center">
          <button
            aria-label="Zoom out"
            disabled={zoom <= 70}
            onClick={() => setZoom(zoom - 10)}
          >
            <Minus />
          </button>
          <button onClick={() => setZoom(100)}>{zoom}%</button>
          <button
            aria-label="Zoom in"
            disabled={zoom >= 150}
            onClick={() => setZoom(zoom + 10)}
          >
            <Plus />
          </button>
        </div>
      </div>
    </>
  );
}
