import { invoke, isTauri } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import Compute from "./compute?worker&inline";
import type { Session } from "./model";

declare const __WASM__: string;
export const native = isTauri();
let worker: Worker,
  seq = 0;
const waiting = new Map<
  number,
  { ok: (data: unknown) => void; fail: (reason: string) => void }
>();

export function rpc<T>(input: Record<string, unknown>): Promise<T> {
  if (native) return invoke<T>("request", { input });
  if (!__WASM__)
    return Promise.reject("Run npm run build:web to use Graphy outside Tauri.");
  if (input.op === "workerStatus") {
    return Promise.resolve({
      available: false,
      mode: "wasm",
    } as unknown as T);
  }
  if (input.op === "getSettings") {
    return Promise.resolve({
      repo: "laithsoub/Graphy",
      source: "actions",
      workflow: "desktop.yml",
      branch: "main",
      artifactName: "Graphy-Windows-x64",
      hasToken: false,
      tokenHint: null,
      currentVersion: "0.8.0",
      currentCommit: "web",
      currentShortCommit: "web",
    } as unknown as T);
  }
  if (
    input.op === "saveSettings" ||
    input.op === "checkUpdate" ||
    input.op === "installUpdate"
  ) {
    return Promise.reject(
      "GitHub updates and local token storage are available in the native Windows desktop app.",
    );
  }
  if (!worker) {
    worker = new Compute();
    worker.onmessage = ({ data }) => {
      const p = waiting.get(data.id);
      if (data.Err) p?.fail(data.Err);
      else p?.ok(data.Ok);
      waiting.delete(data.id);
    };
    worker.onerror = (e) => {
      for (const p of waiting.values())
        p.fail(e.message || "Worker unavailable");
      waiting.clear();
    };
  }
  return new Promise<T>((resolve, fail) => {
    const id = ++seq;
    waiting.set(id, { ok: resolve as (data: unknown) => void, fail });
    worker.postMessage({ id, input, wasm: id === 1 ? __WASM__ : undefined });
  });
}

export async function subscribeSession(
  onUpdate: (state: Session) => void,
): Promise<() => void> {
  if (!native) return () => {};
  const unlisten = await listen<Session>("session-updated", (event) => {
    if (event.payload) onUpdate(event.payload);
  });
  return unlisten;
}

/** File bytes as base64, so any format can travel to the engine unchanged. */
export function base64(file: Blob) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

export function download(text: string, name: string) {
  const mime = name.toLowerCase().endsWith(".svg")
    ? "image/svg+xml;charset=utf-8"
    : /\.(pzfx|xml)$/i.test(name)
      ? "application/xml"
      : "application/json";
  const url = URL.createObjectURL(new Blob([text], { type: mime }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function recovery(text?: string) {
  return new Promise<string | undefined>((resolve, reject) => {
    const req = indexedDB.open("graphy", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("session");
    req.onerror = () => reject(req.error);
    req.onsuccess = () => {
      const db = req.result;
      const tx = db.transaction(
        "session",
        text === undefined ? "readonly" : "readwrite",
      );
      const store = tx.objectStore("session");
      const op =
        text === undefined ? store.get("current") : store.put(text, "current");
      tx.oncomplete = () => {
        db.close();
        resolve(text === undefined ? op.result : undefined);
      };
      tx.onabort = () => {
        db.close();
        reject(tx.error);
      };
    };
  });
}
