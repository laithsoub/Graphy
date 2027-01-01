import { useState } from "react";
import { Bold, BringToFront, Copy, Italic, Trash2 } from "lucide-react";
import { SlideField } from "../Fields";
import type { Drawing } from "../model";
import { KINDS } from "./drawings";

/** Format strip for the selected drawing. */
export function DrawingBar({
  drawing: d,
  change,
  copy,
  front,
  remove,
}: {
  drawing: Drawing;
  change: (patch: Partial<Drawing>) => void;
  copy: () => void;
  front: () => void;
  remove: () => void;
}) {
  const [text, setText] = useState(d.text);
  const written = d.kind === "text" || d.kind === "bracket";
  const boxed = d.kind === "rectangle" || d.kind === "ellipse";
  const store = () => {
    const next = d.kind === "text" && !text.trim() ? d.text : text;
    setText(next);
    if (next !== d.text) change({ text: next });
  };
  return (
    <div className="drawingBar" role="group" aria-label={KINDS[d.kind] + " format"}>
      <strong>{KINDS[d.kind]}</strong>
      {written && (
        <textarea
          aria-label="Drawing text"
          rows={1}
          autoFocus={d.text === "Text"}
          maxLength={500}
          value={text}
          onFocus={(e) => e.target.select()}
          onChange={(e) => setText(e.target.value)}
          onBlur={store}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.blur();
            }
          }}
        />
      )}
      <SlideField type="color" aria-label="Drawing color" title="Color" value={d.color} settle={(color) => change({ color })} />
      {written && (
        <>
          <select aria-label="Text size" title="Text size" value={d.sizePt} onChange={(e) => change({ sizePt: Number(e.target.value) })}>
            {[...new Set([d.sizePt, 8, 9, 10, 11, 12, 14, 16, 18, 20, 24, 28, 36, 48])]
              .sort((a, b) => a - b)
              .map((n) => (
                <option key={n} value={n}>
                  {n} pt
                </option>
              ))}
          </select>
          <button type="button" aria-label="Bold" aria-pressed={d.bold} onClick={() => change({ bold: !d.bold })}>
            <Bold />
          </button>
          <button type="button" aria-label="Italic" aria-pressed={d.italic} onClick={() => change({ italic: !d.italic })}>
            <Italic />
          </button>
        </>
      )}
      {d.kind !== "text" && (
        <>
          <select aria-label="Line width" title="Line width" value={d.widthPt} onChange={(e) => change({ widthPt: Number(e.target.value) })}>
            {[...new Set([d.widthPt, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4, 6])]
              .sort((a, b) => a - b)
              .map((n) => (
                <option key={n} value={n}>
                  {n} pt
                </option>
              ))}
          </select>
          <select aria-label="Line style" value={d.dashed ? "dashed" : "solid"} onChange={(e) => change({ dashed: e.target.value === "dashed" })}>
            <option value="solid">Solid</option>
            <option value="dashed">Dashed</option>
          </select>
        </>
      )}
      {boxed && (
        <>
          <label>
            <input
              type="checkbox"
              checked={!!d.fill}
              onChange={(e) => change({ fill: e.target.checked ? "#fef3c7" : undefined })}
            />
            Fill
          </label>
          {d.fill && <SlideField type="color" aria-label="Fill color" value={d.fill} settle={(fill) => change({ fill })} />}
        </>
      )}
      <span className="ml-auto" />
      <button type="button" title="Duplicate" aria-label="Duplicate drawing" onClick={copy}>
        <Copy />
      </button>
      <button type="button" title="Bring to front" aria-label="Bring to front" onClick={front}>
        <BringToFront />
      </button>
      <button type="button" title="Delete" aria-label="Delete drawing" onClick={remove}>
        <Trash2 />
      </button>
    </div>
  );
}
