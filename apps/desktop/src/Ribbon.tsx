import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, type LucideIcon } from "lucide-react";

export type Tool = {
  label: string;
  /** Shorter words for the toolbar. The full label stays on hover. */
  short?: string;
  icon: LucideIcon;
  run?: () => unknown;
  key?: string;
  cls?: string;
  hint?: string;
  on?: boolean;
  /** Opens a panel below the tool instead of running at once. */
  panel?: (close: () => void) => ReactNode;
};
export function tool(
  label: string,
  icon: LucideIcon,
  run?: () => unknown,
  more: Partial<Tool> = {},
): Tool {
  return { label, icon, run, ...more };
}
const about = (t: Tool) => t.label + (t.key ? `  (${t.key})` : "") + (t.hint ? `\n${t.hint}` : "");

export function Big({ t }: { t: Tool }) {
  return (
    <button
      type="button"
      className={"big " + (t.cls ?? "")}
      title={about(t)}
      aria-label={t.label}
      aria-pressed={t.on}
      disabled={!t.run}
      onClick={() => void t.run?.()}
    >
      <t.icon />
      <span>{t.short ?? t.label}</span>
    </button>
  );
}
export function Small({ t, bare }: { t: Tool; bare?: boolean }) {
  return (
    <button
      type="button"
      className={(bare ? "bare " : "small ") + (t.cls ?? "")}
      title={about(t)}
      aria-label={t.label}
      aria-pressed={t.on}
      disabled={!t.run}
      onClick={() => void t.run?.()}
    >
      <t.icon />
      {!bare && <span>{t.short ?? t.label}</span>}
    </button>
  );
}

export function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div role="group" aria-label={title + " tools"}>
      <small>{title}</small>
      {children}
    </div>
  );
}
/** Up to three small tools on top of each other. */
export const Stack = ({ children }: { children: ReactNode }) => <div className="stack">{children}</div>;
export function stacks(tools: Tool[]) {
  return Array.from({ length: Math.ceil(tools.length / 3) }, (_, i) => (
    <Stack key={i}>
      {tools.slice(i * 3, i * 3 + 3).map((t) =>
        t.panel ? (
          <Pop key={t.label} t={t}>
            {t.panel}
          </Pop>
        ) : (
          <Small key={t.label} t={t} />
        ),
      )}
    </Stack>
  ));
}

/** A button that opens a panel below itself, outside the scrolling toolbar. */
export function Pop({
  t,
  big,
  children,
}: {
  t: Tool;
  big?: boolean;
  children: (close: () => void) => ReactNode;
}) {
  const [at, open] = useState<{ x: number; y: number }>();
  const root = useRef<HTMLDivElement>(null);
  const close = () => open(undefined);
  useEffect(() => {
    if (!at) return;
    const outside = (e: Event) => {
      if (!root.current?.contains(e.target as Node)) close();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopImmediatePropagation();
      close();
    };
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("keydown", key, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("resize", close);
    };
  }, [at]);
  return (
    <div className={big ? "drop big" : "drop small"} ref={root}>
      <button
        type="button"
        className={(big ? "big " : "small ") + (t.cls ?? "")}
        title={about(t)}
        aria-label={t.label}
        aria-haspopup="true"
        aria-expanded={!!at}
        disabled={!t.run}
        onClick={(e) => {
          if (at) return close();
          const box = e.currentTarget.getBoundingClientRect();
          open({ x: Math.min(box.left, window.innerWidth - 330), y: box.bottom + 2 });
        }}
      >
        <t.icon />
        <span>
          {t.short ?? t.label}
          <ChevronDown className="more" />
        </span>
      </button>
      {at && (
        <div className="popPanel" style={{ left: at.x, top: at.y }}>
          {children(close)}
        </div>
      )}
    </div>
  );
}

export type MenuItem = Tool | "-";
/** Right-click menu. */
export function ContextMenu({
  at,
  items,
  close,
}: {
  at: { x: number; y: number };
  items: MenuItem[];
  close: () => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState(at);
  useEffect(() => {
    const box = root.current!.getBoundingClientRect();
    setPlace({
      x: Math.max(4, Math.min(at.x, window.innerWidth - box.width - 6)),
      y: Math.max(4, Math.min(at.y, window.innerHeight - box.height - 6)),
    });
    root.current!.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
    const outside = (e: Event) => {
      if (!root.current?.contains(e.target as Node)) close();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopImmediatePropagation();
        close();
      }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      e.stopImmediatePropagation();
      const all = [...root.current!.querySelectorAll<HTMLButtonElement>("button:not(:disabled)")];
      const i = all.indexOf(document.activeElement as HTMLButtonElement);
      all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length]?.focus();
    };
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("keydown", key, true);
    window.addEventListener("blur", close);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("blur", close);
    };
  }, []);
  return (
    <div className="contextMenu" role="menu" ref={root} style={{ left: place.x, top: place.y }}>
      {items.map((t, i) =>
        t === "-" ? (
          <hr key={i} />
        ) : (
          <button
            key={t.label}
            type="button"
            role="menuitem"
            disabled={!t.run}
            onClick={() => {
              close();
              void t.run?.();
            }}
          >
            <t.icon />
            <span>{t.label}</span>
            {t.key && <kbd>{t.key}</kbd>}
          </button>
        ),
      )}
    </div>
  );
}
