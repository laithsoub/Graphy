// The portable build runs the exact Rust session in a dedicated worker.
type Engine = {
  memory: WebAssembly.Memory;
  reserve: (n: number) => number;
  output: () => number;
  run: () => number;
};
let engine: Promise<Engine>;
self.onmessage = async ({ data }) => {
  const { id, input, wasm } = data;
  try {
    if (wasm) {
      const bytes = Uint8Array.from(atob(wasm), (c) => c.charCodeAt(0));
      engine = WebAssembly.instantiate(bytes, {}).then(
        (r) => r.instance.exports as unknown as Engine,
      );
    }
    const app = await engine;
    const request = new TextEncoder().encode(JSON.stringify(input));
    const offset = app.reserve(request.length);
    new Uint8Array(app.memory.buffer, offset, request.length).set(request);
    const length = app.run();
    const result = JSON.parse(
      new TextDecoder().decode(
        new Uint8Array(app.memory.buffer, app.output(), length),
      ),
    );
    self.postMessage({ id, ...result });
  } catch (e) {
    self.postMessage({ id, Err: String(e) });
  }
};
export {};
