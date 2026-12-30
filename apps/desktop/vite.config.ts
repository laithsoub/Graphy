import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
import tailwindcss from "@tailwindcss/vite";
import { viteSingleFile } from "vite-plugin-singlefile";
export default defineConfig(({ mode }) => ({
  plugins: [tailwindcss(), viteSingleFile()],
  define: {
    __WASM__: JSON.stringify(
      mode === "web"
        ? readFileSync(
            "../../target/wasm32-unknown-unknown/release/engine.wasm",
          ).toString("base64")
        : "",
    ),
  },
  build: { target: "es2022", assetsInlineLimit: 10000000 },
  worker: { format: "iife" },
  clearScreen: false,
}));
