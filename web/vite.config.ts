import { defineConfig, type Connect, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { existsSync } from "node:fs";
import { resolve } from "node:path";

const pages: Record<string, string> = {};
for (const [name, file] of [["main", "index.html"], ["explore", "explore/index.html"], ["methods", "methods/index.html"]]) {
  if (existsSync(resolve(import.meta.dirname, file))) pages[name] = resolve(import.meta.dirname, file);
}

// /explore and /methods (no trailing slash) resolve to their pages in dev and preview, as vercel.json does in production
const cleanUrls = (): Plugin => {
  const rewrite: Connect.NextHandleFunction = (req, _res, next) => {
    const m = req.url?.match(/^\/(explore|methods)(\?.*)?$/);
    if (m) req.url = `/${m[1]}/${m[2] ?? ""}`;
    next();
  };
  return {
    name: "clean-urls",
    configureServer: (s) => { s.middlewares.use(rewrite); },
    configurePreviewServer: (s) => { s.middlewares.use(rewrite); },
  };
};

export default defineConfig({
  appType: "mpa",
  define: { __BUILD_ID__: JSON.stringify(Date.now().toString(36)) },
  plugins: [cleanUrls(), react(), tailwindcss()],
  optimizeDeps: { exclude: ["maplibre-gl"] },
  build: { outDir: "dist", target: "es2022", chunkSizeWarningLimit: 1600, rollupOptions: { input: pages } },
  preview: { port: 4173 },
});
