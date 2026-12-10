// Records the phone agent's voice (ElevenLabs "Kate" via Retell, stock style) saying each narration
// line, using a TEMPORARY Retell agent whose opening message is the line; Retell has no TTS endpoint.
// Usage: node record.mjs <lines.json> <outDir>        lines.json = [{"id": "welcome_0", "text": "..."}]
// Env: RETELL_API_KEY (doppler), CHROME_EXE (a Chrome/Chromium binary). The temp agent + LLM are always deleted.
import { chromium } from "playwright-core";
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const HERE = dirname(fileURLToPath(import.meta.url));
const KEY = process.env.RETELL_API_KEY;
if (!KEY) throw new Error("RETELL_API_KEY missing");
const [linesPath, outDir] = process.argv.slice(2);
if (!linesPath || !outDir) throw new Error("usage: node record.mjs <lines.json> <outDir>");
const lines = JSON.parse(readFileSync(linesPath, "utf8"));
const OUT = resolve(outDir);
mkdirSync(OUT, { recursive: true });

// one-time helpers: the SDK as a browser bundle + a silent fake microphone
const BUNDLE = resolve(HERE, "sdk.bundle.js");
if (!existsSync(BUNDLE)) {
  await build({
    stdin: { contents: 'export { RetellWebClient } from "retell-client-js-sdk";', resolveDir: HERE, loader: "js" },
    bundle: true, format: "iife", globalName: "RS", outfile: BUNDLE, platform: "browser", logLevel: "error",
  });
}
const SILENCE = resolve(HERE, "silence.wav");
if (!existsSync(SILENCE)) {
  const sr = 16000, n = sr * 2, buf = Buffer.alloc(44 + n * 2);
  buf.write("RIFF", 0); buf.writeUInt32LE(36 + n * 2, 4); buf.write("WAVEfmt ", 8); buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20); buf.writeUInt16LE(1, 22); buf.writeUInt32LE(sr, 24); buf.writeUInt32LE(sr * 2, 28);
  buf.writeUInt16LE(2, 32); buf.writeUInt16LE(16, 34); buf.write("data", 36); buf.writeUInt32LE(n * 2, 40);
  writeFileSync(SILENCE, buf);
}

async function api(path, method = "GET", body) {
  const r = await fetch("https://api.retellai.com" + path, {
    method, headers: { Authorization: "Bearer " + KEY, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const t = await r.text();
  if (!r.ok) throw new Error(`${method} ${path} -> ${r.status} ${t.slice(0, 300)}`);
  return t ? JSON.parse(t) : {};
}

let llmId, agentId, browser;
try {
  llmId = (await api("/create-retell-llm", "POST", {
    general_prompt: "You are a narrator recording audio. You have already said your opening message. Say nothing else, do not answer anything, stay silent.",
    begin_message: "placeholder",
  })).llm_id;
  agentId = (await api("/create-agent", "POST", {
    agent_name: "TEMP narration recorder (delete me)",
    response_engine: { type: "retell-llm", llm_id: llmId },
    voice_id: "11labs-Kate", voice_speed: 1.0, voice_model: null,
    ambient_sound: null, enable_backchannel: false, voice_temperature: 1.0,
    responsiveness: 1.0, interruption_sensitivity: 0,
    language: "en-US", end_call_after_silence_ms: 10000, max_call_duration_ms: 120000,
  })).agent_id;
  console.log("temp agent", agentId);

  browser = await chromium.launch({
    executablePath: process.env.CHROME_EXE, headless: true,
    args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
      "--use-file-for-fake-audio-capture=" + SILENCE, "--autoplay-policy=no-user-gesture-required"],
  });
  const ctx = await browser.newContext({ permissions: ["microphone"] });
  await ctx.route("https://retell-rec.test/", (r) => r.fulfill({ contentType: "text/html", body: "<html><body>rec</body></html>" }));
  const page = await ctx.newPage();
  page.on("console", (m) => { const t = m.text(); if (/error/i.test(t)) console.log("[page]", t.slice(0, 200)); });
  await page.goto("https://retell-rec.test/");
  await page.addScriptTag({ path: BUNDLE });
  await page.evaluate(() => { window.__sdk = RS; });

  const calls = {};
  for (const l of lines) {
    await api(`/update-retell-llm/${llmId}`, "PATCH", { begin_message: l.text });
    const call = await api("/v3/create-web-call", "POST", { agent_id: agentId });
    const res = await page.evaluate(async (c) => {
      const client = new window.__sdk.RetellWebClient();
      let lastStop = 0, started = false, ended = false;
      client.on("agent_start_talking", () => { started = true; });
      client.on("agent_stop_talking", () => { lastStop = Date.now(); });
      client.on("call_ended", () => { ended = true; });
      await client.startCall({ callId: c.call_id, accessToken: c.access_token, transport: c.transport, iceServers: c.ice_servers });
      const t0 = Date.now();
      while (!ended && Date.now() - t0 < 90000) {
        await new Promise((r) => setTimeout(r, 400));
        if (started && lastStop && Date.now() - lastStop > 2500) break;
      }
      try { await client.stopCall(); } catch (e) {}
      return { started, ended, secs: (Date.now() - t0) / 1000 };
    }, call);
    console.log(l.id, call.call_id, JSON.stringify(res));
    calls[l.id] = call.call_id;
  }

  for (const [id, callId] of Object.entries(calls)) {
    let url = null;
    for (let i = 0; i < 20 && !url; i++) {
      const c = await api(`/v2/get-call/${callId}`);
      url = c.recording_url || c.recording_multi_channel_url;
      if (!url) await new Promise((r) => setTimeout(r, 3000));
    }
    if (!url) throw new Error(`no recording for ${id}`);
    const buf = Buffer.from(await (await fetch(url)).arrayBuffer());
    const ext = /\.(wav|mp3)/.exec(url)?.[1] || "wav";
    writeFileSync(`${OUT}/${id}.${ext}`, buf);
    console.log(id, "saved", ext, buf.length);
  }
} finally {
  if (browser) await browser.close();
  if (agentId) await api(`/delete-agent/${agentId}`, "DELETE").catch((e) => console.log("delete agent", e.message));
  if (llmId) await api(`/delete-retell-llm/${llmId}`, "DELETE").catch((e) => console.log("delete llm", e.message));
  console.log("cleaned up temp agent + llm");
}
