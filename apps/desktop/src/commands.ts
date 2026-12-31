import { useEffect } from "react";

export type Command =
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
  | "copyResult"
  | "saveResult"
  | "draw"
  | "pValues"
  | "svg"
  | "insertRow"
  | "insertRowBelow"
  | "addRows"
  | "deleteRows"
  | "insertDataSet"
  | "insertDataSetRight"
  | "deleteDataSet"
  | "renameDataSet"
  | "sortUp"
  | "sortDown"
  | "find"
  | "calculate";
type Handler = (detail?: string) => unknown;
export function sendCommand(name: Command, detail?: string) {
  window.dispatchEvent(new CustomEvent("graphy-sheet", { detail: { name, detail } }));
}
export function useSheetCommands(commands: Partial<Record<Command, Handler>>) {
  useEffect(() => {
    const execute = (event: Event) => {
      const { name, detail } = (event as CustomEvent<{ name: Command; detail?: string }>).detail;
      commands[name]?.(detail);
    };
    window.addEventListener("graphy-sheet", execute);
    return () => window.removeEventListener("graphy-sheet", execute);
  });
}
