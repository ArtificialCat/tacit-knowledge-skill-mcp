import { createServer } from "node:http";
import { readFileSync, existsSync } from "node:fs";
import { extname, join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import {
  advance,
  approveReadyUnits,
  createState,
  startHarness,
} from "./loop.ts";
import { writeScenarioFiles } from "./scenario.ts";
import type { HarnessState, Mode } from "./types.ts";

writeScenarioFiles();

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const webDir = join(root, "web");
const port = Number(process.env.PORT ?? 8787);

let state: HarnessState = createState("simulate");

const mime: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
};

function send(res: import("node:http").ServerResponse, status: number, body: unknown) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify(body));
}

async function readBody(req: import("node:http").IncomingMessage): Promise<string> {
  const chunks: Buffer[] = [];
  for await (const chunk of req) chunks.push(chunk as Buffer);
  return Buffer.concat(chunks).toString("utf8");
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", `http://localhost:${port}`);

  try {
    if (req.method === "GET" && url.pathname === "/api/state") {
      send(res, 200, state);
      return;
    }

    if (req.method === "POST" && url.pathname === "/api/start") {
      const body = JSON.parse((await readBody(req)) || "{}") as { mode?: Mode };
      state = startHarness(body.mode ?? "simulate");
      send(res, 200, state);
      return;
    }

    if (req.method === "POST" && url.pathname === "/api/step") {
      const body = JSON.parse((await readBody(req)) || "{}") as { answer?: string };
      state = await advance(state, body.answer);
      send(res, 200, state);
      return;
    }

    if (req.method === "POST" && url.pathname === "/api/simulate") {
      state = startHarness("simulate");
      for (let i = 0; i < 30; i += 1) {
        state = await advance(state);
        if (state.nextAction === "await_approval" || state.nextAction === "stop") break;
      }
      send(res, 200, state);
      return;
    }

    if (req.method === "POST" && url.pathname === "/api/approve") {
      state = approveReadyUnits(state);
      send(res, 200, state);
      return;
    }

    const filePath =
      url.pathname === "/" ? join(webDir, "index.html") : join(webDir, url.pathname);
    if (!filePath.startsWith(webDir) || !existsSync(filePath)) {
      res.writeHead(404);
      res.end("Not found");
      return;
    }
    res.writeHead(200, { "Content-Type": mime[extname(filePath)] ?? "text/plain" });
    res.end(readFileSync(filePath));
  } catch (error) {
    send(res, 500, { error: error instanceof Error ? error.message : "unknown" });
  }
});

server.listen(port, () => {
  console.log(`harness listening on http://localhost:${port}`);
});
