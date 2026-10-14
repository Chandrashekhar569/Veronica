// @lovable.dev/vite-tanstack-config already includes the following — do NOT add them manually
// or the app will break with duplicate plugins:
//   - TanStack devtools (dev-only, first), tanstackStart, viteReact, tailwindcss, tsConfigPaths,
//     nitro (build-only using cloudflare as a default target), VITE_* env injection, @ path alias,
//     React/TanStack dedupe, error logger plugins, and sandbox detection (port/host/strictPort).
// You can pass additional config via defineConfig({ vite: { ... }, etc... }) if needed.
import { defineConfig } from "@lovable.dev/vite-tanstack-config";
import { interviewApiProxy, interviewBackend } from "./interview-backend";

// Content Autopilot: runs inside Veronica (python -m veronica) on 127.0.0.1:8771.
const autopilotApiProxy = {
  "/ap-api": {
    target: `http://127.0.0.1:${Number(process.env["AUTOPILOT_API_PORT"] ?? 8771)}`,
    rewrite: (p: string) => p.replace(/^\/ap-api/, ""),
  },
};

export default defineConfig({
  tanstackStart: {
    // Redirect TanStack Start's bundled server entry to src/server.ts (our SSR error wrapper).
    // nitro/vite builds from this
    server: { entry: "server" },
  },
  // Interview Studio: auto-start the Python API and proxy /iv-api to it.
  plugins: [interviewBackend()],
  vite: { server: { proxy: { ...interviewApiProxy, ...autopilotApiProxy } } },
});
