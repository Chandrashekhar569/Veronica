/**
 * Dev-server companion for Interview Studio.
 *
 * - Starts `veronica.interview.interview_api` (from the Veronica root, one level up) when the
 *   Vite dev server starts, unless something already listens on its port.
 * - Restarts it if it crashes (with backoff), and stops it when Vite exits.
 * - The browser talks to it through the same-origin `/iv-api` proxy below, so
 *   there is no cross-port request to fail.
 *
 * Opt out with INTERVIEW_API_AUTOSTART=0 (e.g. when you run the API yourself).
 */
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import type { Plugin, ProxyOptions } from "vite";

export const INTERVIEW_API_PORT = Number(process.env["INTERVIEW_API_PORT"] ?? 8770);

export const interviewApiProxy: Record<string, ProxyOptions> = {
  "/iv-api": {
    target: `http://127.0.0.1:${INTERVIEW_API_PORT}`,
    // Client paths already start with /api/… — just drop the prefix.
    rewrite: (p) => p.replace(/^\/iv-api/, ""),
    // Research + report generation can take a couple of minutes.
    timeout: 300_000,
    proxyTimeout: 300_000,
  },
};

function portInUse(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const sock = net.connect({ host: "127.0.0.1", port });
    sock.once("connect", () => {
      sock.destroy();
      resolve(true);
    });
    sock.once("error", () => resolve(false));
    sock.setTimeout(800, () => {
      sock.destroy();
      resolve(false);
    });
  });
}

/** Kill the API and its children. On Windows the venv python.exe is a launcher
 *  that runs the real interpreter as a child, so killing only it orphans the server. */
function killTree(child: ChildProcess | null) {
  if (!child?.pid) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true });
  } else {
    child.kill();
  }
}

const API_MODULE = "veronica.interview.interview_api";

function pythonCommand(root: string): [string, string[]] {
  const candidates = [
    path.join(root, ".venv", "Scripts", "python.exe"),
    path.join(root, ".venv", "bin", "python"),
  ];
  const venv = candidates.find((p) => existsSync(p));
  if (venv) return [venv, ["-m", API_MODULE]];
  return ["uv", ["run", "python", "-m", API_MODULE]];
}

type Supervisor = {
  child: ChildProcess | null;
  failures: number;
  givenUp: boolean;
  timer?: NodeJS.Timeout;
};

// One supervisor per Vite process: Vite re-creates plugins when its config
// changes, and the API should survive those restarts rather than bounce.
const g = globalThis as typeof globalThis & { __interviewApi?: Supervisor };

export function interviewBackend(): Plugin {
  return {
    name: "veronica:interview-backend",
    apply: "serve",
    configureServer(server) {
      // The dev server listens on all interfaces, but the API serves your CV and
      // interview answers: only answer /iv-api for this machine. (Runs before
      // Vite's own proxy middleware; registered on every server instance.)
      server.middlewares.use("/iv-api", (req, res, next) => {
        const ip = req.socket.remoteAddress ?? "";
        if (ip === "127.0.0.1" || ip === "::1" || ip === "::ffff:127.0.0.1") return next();
        res.statusCode = 403;
        res.setHeader("Content-Type", "application/json");
        res.end(JSON.stringify({ error: "Interview Studio is only available on this computer." }));
      });

      if (process.env["INTERVIEW_API_AUTOSTART"] === "0" || g.__interviewApi) return;
      const root = path.resolve(server.config.root, "..");
      if (!existsSync(path.join(root, "veronica", "interview", "interview_api.py"))) return;
      const log = (msg: string) => server.config.logger.info(`[interview-api] ${msg}`);
      const sup: Supervisor = (g.__interviewApi = { child: null, failures: 0, givenUp: false });
      let stopping = false;

      const spawnApi = () => {
        const [cmd, args] = pythonCommand(root);
        log(`starting ${path.basename(cmd)} ${args.join(" ")}`);
        const startedAt = Date.now();
        const child = spawn(cmd, args, {
          cwd: root,
          env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
          stdio: ["ignore", "pipe", "pipe"],
          windowsHide: true,
        });
        sup.child = child;
        child.stdout?.on("data", (d: Buffer) => process.stdout.write(`[interview-api] ${d}`));
        child.stderr?.on("data", (d: Buffer) => {
          const text = d.toString();
          // Python logging writes INFO to stderr; only surface real problems.
          if (/error|traceback|exception/i.test(text))
            process.stderr.write(`[interview-api] ${text}`);
        });
        child.on("error", (err) => log(`could not start: ${err.message}`));
        child.on("exit", (code) => {
          sup.child = null;
          if (stopping) return;
          sup.failures = Date.now() - startedAt > 60_000 ? 0 : sup.failures + 1;
          if (sup.failures > 5) {
            sup.givenUp = true;
            log(`keeps exiting (code ${code}) — run "python -m ${API_MODULE}" to see why.`);
          } else {
            log(`exited (code ${code}); the watchdog will restart it`);
          }
        });
      };

      // Watchdog: (re)start whenever nothing is listening on the port — covers
      // first boot, crashes, and someone closing a manually started API.
      let backoffUntil = 0;
      const ensure = async () => {
        if (stopping || sup.child || sup.givenUp || Date.now() < backoffUntil) return;
        if (await portInUse(INTERVIEW_API_PORT)) return;
        backoffUntil = Date.now() + Math.min(30_000, 1000 * 2 ** sup.failures);
        spawnApi();
      };
      void ensure();
      sup.timer = setInterval(ensure, 3_000);
      sup.timer.unref();

      const stop = () => {
        stopping = true;
        if (sup.timer) clearInterval(sup.timer);
        killTree(sup.child);
      };
      process.once("exit", stop);
      for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"] as const) {
        process.once(sig, () => {
          stop();
          process.exit(0);
        });
      }
    },
  };
}
