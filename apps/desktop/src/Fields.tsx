import { useEffect, useRef, useState, type InputHTMLAttributes } from "react";

type Props<T> = Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange"> & {
  value: T;
  /** Runs once the person is done: on Enter, on leaving the field, or on letting go of a slider. */
  settle: (value: T) => void;
};

function useDraft(shown: string, done: (text: string, reset: () => void) => void) {
  const field = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(shown);
  const latest = useRef(done);
  latest.current = done;
  const reset = useRef(() => {});
  reset.current = () => setDraft(shown);
  useEffect(() => setDraft(shown), [shown]);
  useEffect(() => {
    // React calls every keystroke a change. The browser's own event waits for the final value.
    const input = field.current!;
    const settled = () => latest.current(input.value, () => reset.current());
    input.addEventListener("change", settled);
    return () => input.removeEventListener("change", settled);
  }, []);
  return { ref: field, draft, setDraft };
}

export function TextField({ value, settle, ...rest }: Props<string>) {
  const { ref, draft, setDraft } = useDraft(value, (text) => text !== value && settle(text));
  return <input {...rest} ref={ref} value={draft} onChange={(e) => setDraft(e.target.value)} />;
}
/** Colors and sliders. `live` shows the value while it moves. */
export function SlideField({ value, settle, live, ...rest }: Props<string> & { live?: (value: string) => void }) {
  const { ref, draft, setDraft } = useDraft(value, (text) => text !== value && settle(text));
  return (
    <input
      {...rest}
      ref={ref}
      value={draft}
      onChange={(e) => {
        setDraft(e.target.value);
        live?.(e.target.value);
      }}
    />
  );
}
/** A blank optional field means automatic. Values outside the limits move to the nearest one. */
export function NumberField({
  value,
  settle,
  min,
  max,
  optional,
  ...rest
}: Omit<Props<number | null>, "min" | "max"> & { min?: number; max?: number; optional?: boolean }) {
  const { ref, draft, setDraft } = useDraft(value == null ? "" : String(value), (text, reset) => {
    const typed = text.trim() ? Number(text) : null;
    if (typed === null ? !optional : !Number.isFinite(typed)) return reset();
    const next = typed === null ? null : Math.min(max ?? Infinity, Math.max(min ?? -Infinity, typed));
    if (next === value) return reset();
    settle(next);
  });
  return <input step="any" {...rest} type="number" ref={ref} value={draft} onChange={(e) => setDraft(e.target.value)} />;
}
