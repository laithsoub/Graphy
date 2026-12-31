import { useEffect } from "react";

type Command =
  | "cut"
  | "copy"
  | "paste"
  | "transpose"
  | "pasteSpecial"
  | "row"
  | "column"
  | "all"
  | "clear"
  | "exclude"
  | "in"
  | "out"
  | "actual"
  | "publish"
  | "office"
  | "powerpoint"
  | "word"
  | "style"
  | "plot"
  | "axes"
  | "series"
  | "annotations"
  | "arrange"
  | "duplicate"
  | "addPage"
  | "configure"
  | "rerun"
  | "resultGraph"
  | "previousTab"
  | "nextTab"
  | "copyResult";
type Handler = () => unknown;
export function sendCommand(name: Command) {
  window.dispatchEvent(new CustomEvent("graphy-sheet", { detail: name }));
}
export function useSheetCommands(commands: Partial<Record<Command, Handler>>) {
  useEffect(() => {
    const execute = (event: Event) => {
      const cmd = (event as CustomEvent<Command>).detail;
      commands[cmd]?.();
    };
    window.addEventListener("graphy-sheet", execute);
    return () => window.removeEventListener("graphy-sheet", execute);
  });
}
