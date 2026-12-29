#!/usr/bin/env node
/** Capture crisp 2x DPR screenshots of the real local Call Birbal Caretaker Portal via CDP. */
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const CHROME =
  "/Users/akshaymp/.cache/hyperframes/chrome/chrome-headless-shell/mac_arm-158.0.8127.107/chrome-headless-shell-mac-arm64/chrome-headless-shell";
const BASE_URL = "http://127.0.0.1:8098";
const OUT_DIR = path.resolve("demo-video/assets/ui");
fs.mkdirSync(OUT_DIR, { recursive: true });

const PORT = 9333;
const chrome = spawn(CHROME, [
  `--remote-debugging-port=${PORT}`,
  "--headless=new",
  "--disable-gpu",
  "--no-sandbox",
  "--window-size=1440,900",
  "about:blank",
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getWsUrl() {
  for (let i = 0; i < 40; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
      const list = await res.json();
      const page = list.find((p) => p.type === "page");
      if (page?.webSocketDebuggerUrl) return page.webSocketDebuggerUrl;
    } catch {}
    await sleep(150);
  }
  throw new Error("Chrome CDP not reachable");
}

function createCDP(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    }
  };
  const ready = new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  return {
    ready,
    send(method, params = {}) {
      const mid = ++id;
      return new Promise((resolve, reject) => {
        pending.set(mid, { resolve, reject });
        ws.send(JSON.stringify({ id: mid, method, params }));
      });
    },
    close() { ws.close(); },
  };
}

try {
  const wsUrl = await getWsUrl();
  const cdp = createCDP(wsUrl);
  await cdp.ready;
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1280,
    height: 820,
    deviceScaleFactor: 2,
    mobile: false,
  });

  const evalJs = async (expr) => {
    const r = await cdp.send("Runtime.evaluate", {
      expression: expr,
      awaitPromise: true,
      returnByValue: true,
    });
    return r.result?.value;
  };
  const shot = async (name) => {
    await sleep(450);
    const { data } = await cdp.send("Page.captureScreenshot", { format: "png" });
    const out = path.join(OUT_DIR, name);
    fs.writeFileSync(out, Buffer.from(data, "base64"));
    console.log("Saved", out, `(${Math.round(Buffer.from(data, "base64").length / 1024)} KB)`);
  };

  await cdp.send("Page.navigate", { url: BASE_URL });
  await sleep(700);
  // Login via passcode 112233
  await evalJs(`
    document.getElementById('pinInput').value = '112233';
    document.getElementById('loginForm').dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
  `);
  await sleep(1000);

  // 1. Vault tab — Draft Review (scroll down to Pending Verification card)
  await evalJs(`switchTab('vault');`);
  await sleep(600);
  await evalJs(`document.getElementById('draftsSection').scrollIntoView({ behavior: 'instant', block: 'start' });`);
  await shot("portal_draft_review.png");

  // 2. Reminders tab
  await evalJs(`switchTab('reminders'); window.scrollTo(0, 0);`);
  await sleep(400);
  await evalJs(`document.getElementById('remindersList').previousElementSibling.scrollIntoView({ behavior: 'instant', block: 'start' });`);
  await shot("portal_reminders.png");

  // 3. Call History tab (expand transcript)
  await evalJs(`switchTab('calls'); window.scrollTo(0, 0);`);
  await sleep(400);
  await evalJs(`const tr = document.getElementById('tr-0'); if (tr) tr.classList.remove('hidden');`);
  await shot("portal_calls.png");

  // 4. Approve the draft doc & capture Verified Ground-Truth Vault
  await evalJs(`switchTab('vault');`);
  await sleep(400);
  await evalJs(`
    fetch('/portal/documents/doc_rx_draft/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: 'Prescription from Dr. Rao',
        content: 'Patient: Lakshmi\\nDoctor: Dr. R. Raghavan, MD\\nMedication: Tab Amlong 5 mg once daily after breakfast.\\nFollow-up: 15 January 2027.',
        tags: ['BP', 'Amlong', 'Dr Rao', 'breakfast', 'medicine'],
      }),
    }).then(() => refreshAll());
  `);
  await sleep(900);
  await evalJs(`document.getElementById('verifiedSection').scrollIntoView({ behavior: 'instant', block: 'start' });`);
  await shot("portal_verified_vault.png");

  cdp.close();
} finally {
  chrome.kill();
}
