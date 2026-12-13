#!/usr/bin/env node
// Look at one page of a web app the way a reader does: at several widths, as original-size tiles a
// person can read, with the measurements a script can take, and optionally after clicking an element
// or submitting a form exactly as the page offers it.
//
//   node shoot.mjs /some/path --profile ui-audit.json --out <evidence dir>/compare
//   node shoot.mjs /some/path --profile ... --submit 0          # submit form 0 with its defaults
//   node shoot.mjs /some/path --profile ... --click 'a.more'    # click one element, capture the result
//   node shoot.mjs /some/path --profile ... --offset 4000       # tiles from 4000 px down
//
// It reads the audit profile: "widths", and "capture" for the base URL, the sign-in form, which
// non-GET form actions may be submitted (submitAllow, a regular expression) and the page selectors.
//
// No npm dependency: it drives a headless Chromium over the DevTools protocol with Node's WebSocket
// (Node 22+). The browser is $CHROME, else the newest Chromium in the Playwright cache, else Chrome.
// A sign-in secret is read from the file the profile names and is never printed.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join, resolve } from "node:path";

const argv = process.argv.slice(2);
const flag = (name, fallback) => {
  const i = argv.indexOf("--" + name);
  return i < 0 ? fallback : argv.splice(i, 2)[1];
};
const profilePath = flag("profile", null);
const profile = profilePath ? JSON.parse(readFileSync(profilePath, "utf8")) : {};
const config = profile.capture || {};
const sel = { main: "main", tableWrap: ".table-wrap, [role=region]", answer: null, nav: "nav a", ...(config.selectors || {}) };
const widths = flag("widths", (profile.widths || [1440, 900, 375]).join(",")).split(",").map(Number);
const out = resolve(flag("out", "shot"));
const submit = flag("submit", null);
const click = flag("click", null);
const offset = Number(flag("offset", 0));
const base = flag("base", config.base || "http://localhost:3000");
const user = flag("user", config.login?.user);
const target = argv[0];
if (!target) {
  console.error("usage: shoot.mjs <path> [--profile file] [--out dir] [--widths 1440,900,375] [--submit N] [--click selector] [--offset Y] [--base url] [--user name]");
  process.exit(2);
}
mkdirSync(out, { recursive: true });

function chromium() {
  if (process.env.CHROME) return { path: process.env.CHROME, shell: false };
  for (const cache of [join(homedir(), "Library/Caches/ms-playwright"), join(homedir(), ".cache/ms-playwright")]) {
    if (!existsSync(cache)) continue;
    const dirs = readdirSync(cache).filter((d) => d.startsWith("chromium_headless_shell-")).sort();
    if (!dirs.length) continue;
    const dir = join(cache, dirs.at(-1));
    const sub = readdirSync(dir).find((d) => d.startsWith("chrome-headless-shell"));
    if (sub) return { path: join(dir, sub, "chrome-headless-shell"), shell: true };
  }
  for (const path of ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"]) {
    if (existsSync(path)) return { path, shell: false };
  }
  throw new Error("No Chromium found: set CHROME, or run `npx playwright install chromium-headless-shell`.");
}

const browserProfile = mkdtempSync(join(tmpdir(), "ui-audit-"));
const browserBin = chromium();
const browser = spawn(browserBin.path, [...(browserBin.shell ? [] : ["--headless=new"]), "--remote-debugging-port=0", `--user-data-dir=${browserProfile}`, "--hide-scrollbars", "--no-first-run", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const endpoint = await new Promise((done, fail) => {
  let seen = "";
  browser.stderr.on("data", (chunk) => {
    seen += chunk;
    const found = seen.match(/DevTools listening on (ws:\S+)/);
    if (found) done(found[1]);
  });
  setTimeout(() => fail(new Error("Chromium did not start")), 15000).unref();
});
const socket = new WebSocket(endpoint);
await new Promise((done) => socket.addEventListener("open", done));
let next = 0;
const waiting = new Map();
const listeners = [];
socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (message.id && waiting.has(message.id)) {
    const { done, fail } = waiting.get(message.id);
    waiting.delete(message.id);
    message.error ? fail(new Error(message.error.message)) : done(message.result);
  } else if (message.method) {
    for (const listener of [...listeners]) listener(message);
  }
});
const send = (method, params = {}, sessionId) =>
  new Promise((done, fail) => {
    const id = ++next;
    waiting.set(id, { done, fail });
    socket.send(JSON.stringify({ id, method, params, sessionId }));
  });
const once = (method, ms = 15000) =>
  new Promise((done) => {
    const listener = (message) => {
      if (message.method !== method) return;
      listeners.splice(listeners.indexOf(listener), 1);
      done(message.params);
    };
    listeners.push(listener);
    setTimeout(() => done(null), ms).unref();
  });

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
const page = (method, params) => send(method, params, sessionId);
await page("Page.enable");
await page("Runtime.enable");
const evaluate = async (expression) => {
  const result = await page("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || "evaluate failed");
  return result.result.value;
};
const go = async (url) => {
  const loaded = once("Page.loadEventFired");
  const { errorText } = await page("Page.navigate", { url });
  if (errorText) throw new Error(`navigation to ${url} failed: ${errorText}`);
  await loaded;
  await new Promise((r) => setTimeout(r, 250));
};
const size = (width, height = 900) =>
  page("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });

// Sign in through the app's own form, when the profile names one.
const login = config.login;
if (login && login.path) {
  const secret = readFileSync(login.secretFile, "utf8").trim();
  await size(widths[0]);
  await go(base + login.path);
  const afterLogin = once("Page.loadEventFired");
  await evaluate(`(() => { const f = (s) => document.querySelector(s);
    f(${JSON.stringify(login.userField || "input[name=username]")}).value = ${JSON.stringify(user || "")};
    f(${JSON.stringify(login.passwordField || "input[type=password]")}).value = ${JSON.stringify(secret)};
    f(${JSON.stringify(login.passwordField || "input[type=password]")}).form.submit(); })()`);
  await afterLogin;
}

// Record measurements without deciding which differences are defects.
function measurePeers(groups) {
  const visible = (el) => el.checkVisibility({ visibilityProperty: true, opacityProperty: true })
    && el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0;
  function measure(name, elements) {
    const members = elements.flatMap((el, index) => {
      if (!visible(el)) return [];
      const { left, right, top, bottom, width, height } = el.getBoundingClientRect();
      const { fontSize, fontWeight, lineHeight, padding, color, backgroundColor, gap } = getComputedStyle(el);
      return [{ index, left, right, top, bottom, width, height, fontSize, fontWeight,
        lineHeight, padding, color, backgroundColor, gap }];
    });
    const spread = {};
    if (members.length >= 2) {
      for (const key of ["left", "right", "top", "bottom", "width", "height"]) {
        const values = members.map(row => row[key]);
        spread[key] = Math.max(...values) - Math.min(...values);
      }
    }
    return { name, count: members.length, spread, members };
  }
  if (groups) {
    return Object.entries(groups).map(([name, selector]) =>
      measure(name, [...document.querySelectorAll(selector)]));
  }
  // Same control position within sibling rows is a candidate group. Reviewers
  // check the roles and split groups when rows have different layouts.
  const rows = "li, tr, [role=listitem], [role=row]";
  const lists = new Map();
  for (const row of document.querySelectorAll(rows)) {
    if (!lists.has(row.parentElement)) lists.set(row.parentElement, []);
    const columns = lists.get(row.parentElement);
    const controls = row.querySelectorAll("button, a[href], [role=button], input, select, textarea");
    [...controls].filter(el => el.closest(rows) === row && visible(el))
      .forEach((el, index) => (columns[index] ??= []).push(el));
  }
  return [...lists.values()].flatMap((columns, i) => columns.flatMap((elements, j) =>
    elements.length > 1 ? [measure("list-" + (i + 1) + "-control-" + (j + 1), elements)] : []));
}

const MEASURE = `(() => {
  const SEL = ${JSON.stringify(sel)};
  const main = document.querySelector(SEL.main) || document.body;
  const vw = document.documentElement.clientWidth;
  const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top + scrollY), Math.round(r.width), Math.round(r.height)]; };
  const text = (e, n = 60) => (e.innerText || e.value || '').replace(/\\s+/g, ' ').trim().slice(0, n);
  const hidden = (e) => e.closest('details:not([open]), [hidden], .visually-hidden, .sr-only');
  const sizes = {};
  const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode());) {
    if (!node.textContent.trim()) continue;
    const e = node.parentElement;
    if (hidden(e)) continue;
    const s = getComputedStyle(e);
    const key = parseFloat(s.fontSize) + '/' + s.fontWeight;
    sizes[key] = (sizes[key] || 0) + 1;
  }
  const wraps = [...main.querySelectorAll(SEL.tableWrap)];
  const firstTable = main.querySelector('table');
  const firstAnswer = SEL.answer ? main.querySelector(SEL.answer) : null;
  return {
    title: document.title,
    url: location.pathname + location.search,
    status: document.title,
    viewport: [vw, innerHeight],
    pageHeight: document.documentElement.scrollHeight,
    pageOverflowX: document.documentElement.scrollWidth - vw,
    firstTableTop: firstTable ? box(firstTable)[1] : null,
    firstAnswerTop: firstAnswer ? box(firstAnswer)[1] : null,
    typeCensus: sizes,
    peerGroups: (${measurePeers.toString()})(${JSON.stringify(config.peers ?? null)}),
    tablesScrolling: wraps.map((w) => ({ over: w.scrollWidth - w.clientWidth, head: text(w.querySelector('thead') || w, 80) })).filter((t) => t.over > 0),
    tallRows: [...main.querySelectorAll('tbody tr')].filter((r) => !hidden(r)).map((r) => ({ h: Math.round(r.getBoundingClientRect().height), row: text(r, 50) })).filter((r) => r.h > 120).slice(0, 6),
    wrappedHeads: [...main.querySelectorAll('th')].filter((th) => th.getBoundingClientRect().height > 60).map((th) => text(th, 50)).slice(0, 8),
    clippedText: [...main.querySelectorAll('*')].filter((e) => { const s = getComputedStyle(e); return !e.matches(SEL.tableWrap + ', pre, textarea') && !hidden(e) && s.overflowX !== 'visible' && e.scrollWidth > e.clientWidth + 1; }).slice(0, 8).map((e) => e.tagName.toLowerCase() + '.' + String(e.className).slice(0, 20) + ': ' + text(e, 40)),
    offscreen: [...main.querySelectorAll('*')].filter((e) => { if (hidden(e) || e.closest(SEL.tableWrap + ', pre')) return false; const r = e.getBoundingClientRect(); return r.width > 0 && r.right > vw + 1; }).slice(0, 6).map((e) => e.tagName.toLowerCase() + '.' + String(e.className).slice(0, 20) + ': ' + text(e, 40)),
    forms: [...main.querySelectorAll('form')].map((f, index) => ({ index, action: f.getAttribute('action'), method: f.method, box: box(f),
      fields: [...f.querySelectorAll('select, input:not([type=hidden]), textarea')].map((c) => ({ name: c.name, type: c.type, value: c.type === 'password' ? '' : c.tagName === 'SELECT' ? (c.selectedOptions[0] ? c.selectedOptions[0].text : '') : String(c.value).slice(0, 60), options: c.tagName === 'SELECT' ? c.options.length : undefined, box: box(c) })),
      buttons: [...f.querySelectorAll('button, input[type=submit]')].map((b) => ({ label: text(b), box: box(b) })) })),
    headings: [...main.querySelectorAll('h1, h2, h3')].map((h) => ({ tag: h.tagName, text: text(h), top: box(h)[1] })),
    links: [...new Set([...main.querySelectorAll('a[href^="/"]')].map((a) => a.getAttribute('href')))].slice(0, 80),
    nav: [...document.querySelectorAll(SEL.nav)].map((a) => ({ text: text(a, 30), current: a.getAttribute('aria-current') === 'page', visible: a.getBoundingClientRect().right <= vw && a.getBoundingClientRect().left >= 0 })),
  };
})()`;

const shoot = async (label) => {
  const report = {};
  for (const width of widths) {
    await size(width);
    await new Promise((r) => setTimeout(r, 150));
    await evaluate("document.fonts.ready.then(() => true)");
    const metrics = await evaluate(MEASURE);
    const tile = width < 600 ? 1400 : 1000;
    const tiles = Math.min(4, Math.ceil(Math.max(1, metrics.pageHeight - offset) / tile));
    metrics.tiles = [];
    for (let i = 0; i < tiles; i++) {
      const height = Math.min(tile, metrics.pageHeight - offset - i * tile);
      if (height <= 0) break;
      const { data } = await page("Page.captureScreenshot", { format: "png", captureBeyondViewport: true, clip: { x: 0, y: offset + i * tile, width, height, scale: 1 } });
      const file = join(out, `${label}-${width}${offset ? `-from${offset}` : ""}-${i + 1}.png`);
      writeFileSync(file, Buffer.from(data, "base64"));
      metrics.tiles.push(file);
    }
    if (offset + tiles * tile < metrics.pageHeight) metrics.tilesNote = `page is ${metrics.pageHeight}px tall; captured ${offset}-${offset + tiles * tile}px; pass --offset ${offset + tiles * tile} for the next part`;
    report[width] = metrics;
  }
  return report;
};

const result = { target };
await go(base + target);
result.page = await shoot("page");
if (click) {
  await size(widths[0]);
  const loaded = once("Page.loadEventFired", 4000);
  result.clicked = await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(click)}); if (!e) return null; const t = (e.innerText || '').trim().slice(0, 60); e.click(); return t; })()`);
  await loaded;
  await new Promise((r) => setTimeout(r, 300));
  result.afterClick = await shoot("click");
}
if (submit !== null) {
  // Submit the form exactly as the page offers it: nothing is filled in or changed. A GET form only
  // reads; any other form is submitted only when its action matches the profile's allow pattern.
  const allow = config.submitAllow || "^$";
  await go(base + target);
  await size(widths[0]);
  const loaded = once("Page.loadEventFired", 20000);
  result.submitted = await evaluate(`(() => { const f = (document.querySelector(${JSON.stringify(sel.main)}) || document).querySelectorAll('form')[${Number(submit)}]; if (!f) return null;
    const action = f.getAttribute('action') || location.pathname;
    if (f.method !== 'get' && !new RegExp(${JSON.stringify(allow)}).test(action)) return 'REFUSED: ' + action + ' changes stored data';
    const b = f.querySelector('button[type=submit], button:not([type]), input[type=submit]'); if (b) b.click(); else f.submit(); return action; })()`);
  if (!String(result.submitted).startsWith("REFUSED")) {
    await loaded;
    await new Promise((r) => setTimeout(r, 400));
    result.afterSubmit = await shoot("submit");
  }
}
writeFileSync(join(out, "report.json"), JSON.stringify(result, null, 1));
// The full report is in report.json; what is printed is what a reviewer needs to decide where to look.
const brief = (report) => Object.fromEntries(Object.entries(report).map(([width, m]) => [width, {
  title: m.title, url: m.url, pageHeight: m.pageHeight, pageOverflowX: m.pageOverflowX,
  firstTableTop: m.firstTableTop, firstAnswerTop: m.firstAnswerTop, typeCensus: m.typeCensus,
  peerGroups: m.peerGroups.map(({name, count, spread}) => ({name, count, spread})),
  tablesScrolling: m.tablesScrolling, tallRows: m.tallRows, wrappedHeads: m.wrappedHeads, clippedText: m.clippedText,
  offscreen: m.offscreen, headings: m.headings.map((h) => `${h.tag} ${h.text} @${h.top}`),
  forms: m.forms.map((f) => ({ index: f.index, action: f.action, method: f.method, fields: f.fields.map((c) => `${c.name}=${c.value}${c.options ? ` (${c.options} options)` : ""}`), buttons: f.buttons.map((b) => b.label) })),
  navHidden: m.nav.filter((n) => !n.visible).length, navCurrent: m.nav.filter((n) => n.current).map((n) => n.text),
  tiles: m.tiles, tilesNote: m.tilesNote,
}]));
const printed = { target, report: join(out, "report.json"), page: brief(result.page) };
if (result.afterClick) Object.assign(printed, { clicked: result.clicked, afterClick: brief(result.afterClick) });
if (result.submitted !== undefined) Object.assign(printed, { submitted: result.submitted });
if (result.afterSubmit) Object.assign(printed, { afterSubmit: brief(result.afterSubmit) });
console.log(JSON.stringify(printed, null, 1));
socket.close();
// Chromium keeps writing its profile until it has exited; remove the profile only after that.
const exited = new Promise((done) => browser.once("exit", done));
browser.kill();
await Promise.race([exited, new Promise((r) => setTimeout(r, 3000).unref())]);
rmSync(browserProfile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
