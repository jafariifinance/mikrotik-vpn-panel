import { spawn } from 'node:child_process';
import { mkdir, rm, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const panelUrl = process.env.PANEL_URL;
const panelUser = process.env.PANEL_USER;
const panelPassword = process.env.PANEL_PASSWORD;
const outputDir = process.env.OUTPUT_DIR || path.resolve('docs/images');
if (!panelUrl || !panelUser || !panelPassword) {
  throw new Error('Set PANEL_URL, PANEL_USER and PANEL_PASSWORD.');
}

const candidates = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
];
const { existsSync } = await import('node:fs');
const edge = candidates.find(existsSync);
if (!edge) throw new Error('Microsoft Edge was not found.');

const port = 9400 + (process.pid % 400);
const profile = path.join(os.tmpdir(), `codex-panel-shot-${process.pid}`);
await mkdir(outputDir, { recursive: true });
const child = spawn(edge, [
  '--headless', '--disable-gpu', '--hide-scrollbars',
  '--window-size=1440,1000', `--remote-debugging-port=${port}`,
  `--user-data-dir=${profile}`, 'about:blank',
], { stdio: 'ignore' });

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
let socket;
try {
  let targets;
  for (let i = 0; i < 30; i += 1) {
    try {
      targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      if (targets[0]?.webSocketDebuggerUrl) break;
    } catch {}
    await sleep(200);
  }
  if (!targets?.[0]?.webSocketDebuggerUrl) throw new Error('Edge debugging endpoint did not start.');
  socket = new WebSocket(targets[0].webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true });
    socket.addEventListener('error', reject, { once: true });
  });
  let id = 0;
  const pending = new Map();
  socket.addEventListener('message', async event => {
    const raw = typeof event.data === 'string'
      ? event.data
      : Buffer.from(await event.data.arrayBuffer()).toString('utf8');
    const message = JSON.parse(raw);
    if (message.id && pending.has(message.id)) {
      const { resolve, reject } = pending.get(message.id);
      pending.delete(message.id);
      message.error ? reject(new Error(message.error.message)) : resolve(message.result);
    }
  });
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const messageId = ++id;
    const timer = setTimeout(() => {
      pending.delete(messageId);
      reject(new Error(`CDP timeout: ${method}`));
    }, 15000);
    pending.set(messageId, {
      resolve: value => { clearTimeout(timer); resolve(value); },
      reject: error => { clearTimeout(timer); reject(error); },
    });
    socket.send(JSON.stringify({ id: messageId, method, params }));
  });
  await send('Page.enable');
  await send('Network.enable');
  const authorization = Buffer.from(`${panelUser}:${panelPassword}`).toString('base64');
  await send('Network.setExtraHTTPHeaders', { headers: { Authorization: `Basic ${authorization}` } });
  await send('Page.navigate', { url: panelUrl });
  await sleep(4000);

  const pages = [
    ['overview', 'dashboard.png'],
    ['users', 'users.png'],
    ['mikrotik-tunnels', 'tunnels.png'],
    ['devices', 'devices.png'],
  ];
  for (const [page, file] of pages) {
    await send('Runtime.evaluate', { expression: `window.showPage && window.showPage(${JSON.stringify(page)})` });
    await sleep(800);
    const shot = await send('Page.captureScreenshot', { format: 'png', fromSurface: true });
    await writeFile(path.join(outputDir, file), Buffer.from(shot.data, 'base64'));
  }
} finally {
  if (socket) socket.close();
  child.kill();
  await sleep(300);
  await rm(profile, { recursive: true, force: true });
}

console.log(`Saved panel screenshots to ${outputDir}`);

