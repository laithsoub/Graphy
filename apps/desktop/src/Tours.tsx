import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronRight, Compass, X } from "lucide-react";
import { native } from "./bridge";
import "./tours.css";

const key = "graphy.welcome.v1";
export function firstLaunch() {
  try {
    return !localStorage.getItem(key);
  } catch {
    return true;
  }
}
type Lesson = [selector: string, title: string, details: string];
type Route = { title: string; steps: Lesson[]; action?: [string, string] };
function routes(): Route[] {
  const has = (selector: string) => document.querySelector(selector);
  const result: Route[] = [
    {
      title: "Find your way around",
      steps: [
        [
          "aside .create",
          "Choose a table",
          "Start with XY for paired coordinates, Column for independent groups or Grouped for two factors. The table type determines the available analyses.",
        ],
        [
          ".flow",
          "Follow the steps",
          "Data, results, graph, layout. The highlighted step is what most people do next. Select a finished step to go back to it.",
        ],
        [
          "aside nav",
          "Find any sheet",
          "Select a sheet to open it. Graphs and results stay linked to their source. Right-click a sheet to rename, duplicate or delete it.",
        ],
        [
          "[aria-label='New Info sheet']",
          "Write down the details",
          "Record your methods and named values on an Info sheet. Use {{Batch}} in a linked layout caption to show the current Batch value.",
        ],
        [
          "[aria-label='New Layout']",
          "Assemble the figure",
          "Add graphs to a layout, arrange them on a page and export the complete figure.",
        ],
        [
          ".save",
          "Save a project file",
          "Press Ctrl+S to save your project. Local recovery keeps the last workspace on this computer. Use the project file to share your work.",
        ],
      ],
    },
  ];
  if (has("[aria-label='Cell value']")) {
    result.push({
      title: "Enter and analyze data",
      steps: [
        [
          ".meta",
          "Check the design",
          "Read the table type above the grid. For repeated measurements, keep each subject on the same row across conditions.",
        ],
        [
          ".entry",
          "Inspect a value",
          "Select a cell to see its value here. Double-click a cell to edit it or paste a rectangle from Excel with Ctrl+V.",
        ],
        [
          ".ribbon [aria-label='Cells tools']",
          "Correct a mistake",
          "Undo reverses any edit. Exclude a selected measurement to keep it visible while leaving it out of calculations.",
        ],
        [
          ".analyzeBtn",
          "Run an analysis",
          "Open Analyze to choose a method and review its settings. Run it to create linked results. Changes to the source table trigger recalculation.",
        ],
      ],
      action: ["Open Analyze", ".analyzeBtn"],
    });
    result.push({
      title: "Make your first graph",
      steps: [
        [
          ".entry",
          "Start with the active table",
          "Graphy draws from this sheet. For a first try, use a sample table with measurements already filled in.",
        ],
        [
          ".graphBtn",
          "Create a linked graph",
          "Create a graph with one click, or open the arrow below to choose its type first. Choose Guided tours again on the graph for a closer look.",
        ],
      ],
      action: ["Create graph", ".graphBtn"],
    });
  }
  if (has(".graphWorkspace"))
    result.push({
      title: "Format and share a graph",
      steps: [
        [
          ".graphWorkspace .linkChip",
          "Find the source",
          "Follow this link back to the data. A change to a measurement also updates the graph.",
        ],
        [
          ".graphStage",
          "Inspect the marks",
          "Select a mark or axis to see its settings. Double-click a data point to locate the source measurement.",
        ],
        [
          has(".inspTabs")
            ? ".inspTabs"
            : ".graphWorkspace button[aria-pressed]",
          "Customize the plot",
          "Use the toolbar for type, colors, drawing and P values. This panel has every other setting of the graph, its axes and its data sets.",
        ],
        [
          "[aria-label='Copy style to other graphs']",
          "Reuse this style",
          "Copy style applies the formatting to other graphs of the same kind. Their source data stays linked to each individual graph.",
        ],
        [
          ".ribbon [aria-label='Send tools'], .ribbon [aria-label='Files tools']",
          "Share the figure",
          native
            ? "Send it to PowerPoint or Word, or press Ctrl+C and paste it there. Double-click it in the document to edit it in Graphy. Export makes a file for a journal."
            : "Export saves a scalable copy of this graph.",
        ],
      ],
    });
  if (has(".resultWorkspace"))
    result.push({
      title: "Read the results",
      steps: [
        [
          ".resultSub",
          "Check the status",
          "Wait for “Up to date” before you report numbers. Until then you see the previous results.",
        ],
        [
          ".resultSheet",
          "Inspect the output",
          "Switch result tabs to review estimates and diagnostics. Check the sample sizes and warnings before drawing conclusions.",
        ],
        [
          ".resultWorkspace .linkChip",
          "Review the source",
          "Go back to the source table here to inspect measurements or correct entries.",
        ],
      ],
    });
  if (has(".noteGrid"))
    result.push({
      title: "Record experiment details",
      steps: [
        [
          ".noteGrid textarea",
          "Keep notes with your results",
          "Write the protocol, sample conditions or observations here. Click outside the field to save your edit to this sheet.",
        ],
        [
          ".constantRow:last-child",
          "Give a value a name",
          "For example, enter Batch in Key and 42 in Value. Choose the plus button to store the pair.",
        ],
        [
          "[aria-label='New Layout']",
          "Reuse the value",
          "Link this Info sheet in a layout, then enter Batch {{Batch}} in the caption. Update the value here to revise every linked caption.",
        ],
      ],
    });
  if (has(".composition"))
    result.push({
      title: "Arrange a figure",
      steps: [
        [
          "[aria-label='Page size']",
          "Set the page size",
          "Choose a journal width or paper size first. Changing it rearranges the panels.",
        ],
        [
          ".layoutControls",
          "Add graphs",
          "Select a graph name in this panel to place it on the current page. Each graph stays linked to its data.",
        ],
        [
          ".paper",
          "Arrange the panels",
          "Drag a panel to move it. Drag the corner to resize it. Use Arrange this page to restore even spacing.",
        ],
        [
          "[aria-label='Caption']",
          "Add a live caption",
          "Choose an Info sheet and enter a key in double braces, such as {{Batch}}. The caption follows changes to its value.",
        ],
        [
          ".pageBar",
          "Check each page",
          "Add or switch pages here. SVG saves the current page. The Windows PDF export includes every page.",
        ],
      ],
    });
  else
    result.push({
      title: "Prepare a multi-panel figure",
      steps: [
        [
          "[aria-label='New Info sheet']",
          "Record your experiment",
          "An optional Info sheet holds notes and constants for captions. You can create one before or after assembling the figure.",
        ],
        [
          "[aria-label='New Layout']",
          "Create a layout",
          "Start a blank layout in this project, then add a graph from the right panel. Open Guided tours on the layout for a walkthrough of sizing and export.",
        ],
      ],
      action: ["Create layout", "[aria-label='New Layout']"],
    });
  return result;
}
export type TourMode = "welcome" | "menu" | undefined;
export function Tours({
  mode,
  setMode,
}: {
  mode: TourMode;
  setMode: (m: TourMode) => void;
}) {
  const [route, choose] = useState<Route>();
  const [index, step] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const current = route?.steps[index];
  const close = () => {
    try {
      localStorage.setItem(key, "seen");
    } catch {}
    setMode(undefined);
  };
  const start = (r: Route) => {
    step(0);
    choose(r);
    setMode("menu");
  };
  useEffect(() => {
    const previous = document.activeElement;
    const outside = (e: Event) => {
      if (mode === "welcome" && !box.current?.contains(e.target as Node))
        close();
    };
    const keydown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close();
        return;
      }
      if (mode === "welcome") return;
      if (e.key === "Tab") {
        const items = Array.from(box.current!.querySelectorAll("button"));
        const i = items.indexOf(document.activeElement as HTMLButtonElement);
        e.preventDefault();
        items[
          (i + (e.shiftKey ? -1 : 1) + items.length) % items.length
        ].focus();
      }
      if (route && e.key === "ArrowLeft") step((i) => Math.max(0, i - 1));
      if (route && e.key === "ArrowRight")
        step((i) => Math.min(route.steps.length - 1, i + 1));
      if (e.ctrlKey || e.metaKey) e.preventDefault();
      e.stopPropagation();
    };
    document.addEventListener("pointerdown", outside, true);
    window.addEventListener("keydown", keydown, true);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      window.removeEventListener("keydown", keydown, true);
      if (
        previous instanceof HTMLElement &&
        previous.isConnected &&
        mode !== "welcome"
      )
        previous.focus({ preventScroll: true });
    };
  }, [mode, route]);
  useLayoutEffect(() => {
    if (mode === "welcome") return;
    const card = box.current!;
    const target = current
      ? document.querySelector<HTMLElement>(current[0])
      : null;
    const ring = document.getElementById("tourFocus")!;
    const position = () => {
      const rect = target?.getBoundingClientRect();
      const visible = !!rect && rect.width > 0 && rect.height > 0;
      ring.hidden = !visible;
      const w = card.offsetWidth,
        h = card.offsetHeight;
      let x = (innerWidth - w) / 2,
        y = (innerHeight - h) / 2;
      if (visible) {
        Object.assign(ring.style, {
          top: rect.top - 4 + "px",
          left: rect.left - 4 + "px",
          width: rect.width + 8 + "px",
          height: rect.height + 8 + "px",
        });
        x = rect.left + rect.width / 2 - w / 2;
        if (rect.right + w + 34 < innerWidth) {
          x = rect.right + 20;
          y = rect.top;
        } else if (rect.left > w + 34) {
          x = rect.left - w - 20;
          y = rect.top;
        } else
          y =
            rect.bottom + h + 34 < innerHeight
              ? rect.bottom + 20
              : rect.top - h - 20;
      }
      card.style.left = Math.max(12, Math.min(x, innerWidth - w - 12)) + "px";
      card.style.top = Math.max(12, Math.min(y, innerHeight - h - 12)) + "px";
    };
    target?.scrollIntoView({ block: "nearest", inline: "nearest" });
    position();
    const primary = card.querySelector<HTMLButtonElement>(
      ".tourActions .primary",
    );
    (primary ?? card).focus({ preventScroll: true });
    const observer = new ResizeObserver(position);
    observer.observe(card);
    if (target) observer.observe(target);
    window.addEventListener("resize", position);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", position);
    };
  }, [mode, current]);
  const welcome = mode === "welcome";
  const last = route && index === route.steps.length - 1;
  const list = routes();
  return (
    <>
      {!welcome && (
        <div className="tourVeil">
          <div id="tourFocus" hidden />
        </div>
      )}
      <div
        className={"tourCard" + (welcome ? " first" : "")}
        role={welcome ? "region" : "dialog"}
        aria-label={welcome ? "Welcome to Graphy" : "Guided tours"}
        aria-modal={welcome ? undefined : true}
        ref={box}
        tabIndex={-1}
      >
        <div className="tourTop">
          <Compass />
          {route ? route.title : "Graphy guides"}
          <button aria-label="Close guide" onClick={close}>
            <X />
          </button>
        </div>
        {welcome ? (
          <>
            <h2>Welcome to Graphy</h2>
            <p>
              Explore the sample data or learn how to build a figure. You can
              reopen these guides with F1.
            </p>
            <div className="tourActions">
              <button onClick={close}>Skip</button>
              <button className="primary" onClick={() => start(list[0])}>
                Start tour <ChevronRight />
              </button>
            </div>
          </>
        ) : current && route ? (
          <div aria-live="polite">
            <div className="tourSteps">
              {route.steps.map((_, i) => (
                <span key={i} className={i <= index ? "visited" : ""} />
              ))}
            </div>
            <h2>{current[1]}</h2>
            <p>{current[2]}</p>
            <div className="tourActions">
              <button onClick={() => choose(undefined)}>All tours</button>
              <span>
                {index + 1} / {route.steps.length}
              </span>
              {index > 0 && (
                <button onClick={() => step(index - 1)}>Back</button>
              )}
              {last && route.action ? (
                <button
                  className="primary"
                  onClick={() => {
                    const target = document.querySelector<HTMLButtonElement>(
                      route.action![1],
                    );
                    close();
                    target?.click();
                  }}
                >
                  {route.action[0]}
                </button>
              ) : (
                <button
                  className="primary"
                  onClick={() => (last ? close() : step(index + 1))}
                >
                  {last ? "Finish" : "Next"}
                </button>
              )}
            </div>
          </div>
        ) : (
          <>
            <h2>Guided tours</h2>
            <p>
              Guides change with your active sheet. Press Esc to exit at any
              time.
            </p>
            {list.map((r) => (
              <button
                key={r.title}
                className="tourOption"
                onClick={() => start(r)}
              >
                {r.title}
                <ChevronRight />
              </button>
            ))}
          </>
        )}
      </div>
    </>
  );
}
