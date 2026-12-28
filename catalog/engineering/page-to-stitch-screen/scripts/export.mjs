#!/usr/bin/env node
// Export one rendered page as a single HTML file and compare it with the page it came from.
//
//   node export.mjs <url> --out <dir>/<name> [--title text] [--size 1280x1024] [--lang zh-CN]
//        [--setup file.js] [--ready 'js expression'] [--act file.js] [--css file.css] [--max-diff 0.5]
//
//   --setup  runs in the page once, then the URL is opened again: store a test sign-in, set a cookie
//   --ready  polled until it is truthy; the export fails when it stays false for 45 seconds
//   --act    runs in the page once it is ready: open a tab, expand a panel
//   --css    is appended to the exported file only: let an inner scroll area grow to its full height
//
// Setup and act files are the body of an async function. Writes <out>.html and four screenshots:
// <out>-source.png and <out>-export.png (first viewport, compared), and the -full.png of each.
// Exits 1 when the first viewport differs by --max-diff percent or more.
//
// No npm dependency: it drives a headless Chromium over the DevTools protocol (Node 22+). The browser
// is $CHROME, else the newest Chromium in the Playwright cache, else an installed Chrome.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

const string = { type: "string" };
const { values: opt, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    out: string, title: string, setup: string, ready: string, act: string, css: string,
    size: { ...string, default: "1280x1024" }, lang: { ...string, default: "zh-CN" }, "max-diff": { ...string, default: "0.5" },
  },
});
const url = positionals[0];
const [width, height] = opt.size.split("x").map(Number);
const maxDiff = Number(opt["max-diff"]);
if (positionals.length !== 1 || !opt.out || !(width > 0 && height > 0 && maxDiff > 0)) {
  console.error("usage: export.mjs <url> --out <dir>/<name> [--title text] [--size 1280x1024] [--lang zh-CN] [--setup file.js] [--ready expression] [--act file.js] [--css file.css] [--max-diff 0.5]");
  process.exit(2);
}
const out = resolve(opt.out);
const text = (path) => (path ? readFileSync(path, "utf8") : "");
const [setup, act, extraCss] = [text(opt.setup), text(opt.act), text(opt.css)];
mkdirSync(dirname(out), { recursive: true });
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

function chromium() {
  if (process.env.CHROME) return process.env.CHROME;
  for (const cache of [join(homedir(), "Library/Caches/ms-playwright"), join(homedir(), ".cache/ms-playwright")]) {
    if (!existsSync(cache)) continue;
    const newest = readdirSync(cache).filter((d) => d.startsWith("chromium_headless_shell-"))
      .sort((a, b) => a.localeCompare(b, "en", { numeric: true })).at(-1);
    const sub = newest && readdirSync(join(cache, newest)).find((d) => d.startsWith("chrome-headless-shell"));
    if (sub) return join(cache, newest, sub, "chrome-headless-shell");
  }
  const installed = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(existsSync);
  if (installed) return installed;
  throw new Error("No Chromium found: set CHROME, or run `npx playwright install chromium-headless-shell`.");
}

const browserBin = chromium();
const browserProfile = mkdtempSync(join(tmpdir(), "page-export-"));
const browser = spawn(browserBin, [...(browserBin.includes("headless-shell") ? [] : ["--headless=new"]), "--remote-debugging-port=0", `--user-data-dir=${browserProfile}`, "--hide-scrollbars", "--no-first-run", `--lang=${opt.lang}`, `--accept-lang=${opt.lang}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });

// Open a tab at the export size. `evaluate` runs an expression in it and returns the value.
async function openTab(send, listeners) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const page = (method, params) => send(method, params, sessionId);
  // Everything the page loads, by address; read back later instead of being requested again.
  const responses = new Map();
  listeners.set(sessionId, ({ method, params }) => {
    if (method === "Network.responseReceived") responses.set(params.response.url, params);
  });
  const body = async (address) => {
    const { requestId, response } = responses.get(address) || {};
    const found = response?.status < 400 && await page("Network.getResponseBody", { requestId }).catch(() => null);
    return found ? { mimeType: response.mimeType, bytes: Buffer.from(found.body, found.base64Encoded ? "base64" : "utf8") } : null;
  };
  await page("Page.enable");
  await page("Network.enable", { maxTotalBufferSize: 2e8, maxResourceBufferSize: 5e7 });
  await page("Network.setCacheDisabled", { cacheDisabled: true });
  await page("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  await page("Emulation.setLocaleOverride", { locale: opt.lang }).catch(() => {});
  await page("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  const evaluate = async (expression) => {
    const { result, exceptionDetails } = await page("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description || exceptionDetails.text);
    return result.value;
  };
  const until = async (expression, what) => {
    for (const end = Date.now() + 45000; Date.now() < end; await sleep(200)) {
      if (await evaluate(expression).catch(() => false)) return;
    }
    throw new Error(`${what} within 45 seconds`);
  };
  // The page has stopped changing: fonts are loaded and the markup is the same for one second.
  const settle = async () => {
    await evaluate("document.fonts.ready.then(() => true)");
    let seen, same = 0;
    for (let i = 0; i < 40 && same < 4; i++, await sleep(250)) {
      const now = await evaluate("document.documentElement.outerHTML");
      same = now === seen ? same + 1 : 0;
      seen = now;
    }
  };
  const go = async (to) => {
    await evaluate("void (window.__leaving = true)");
    const { errorText, loaderId } = await page("Page.navigate", { url: to });
    if (errorText) throw new Error(`cannot open ${to}: ${errorText}`);
    if (!loaderId) await page("Page.reload"); // Only the #fragment is the same document: load it again.
    await until("!window.__leaving && document.readyState === 'complete'", `${to} did not finish loading`);
    const status = await evaluate("performance.getEntriesByType('navigation')[0]?.responseStatus || 0");
    if (status >= 400) throw new Error(`${to} returned HTTP ${status}`);
  };
  const shot = async (file, full) => {
    const { cssContentSize } = await page("Page.getLayoutMetrics");
    const clip = { x: 0, y: 0, width, height: full ? Math.max(height, Math.ceil(cssContentSize.height)) : height, scale: 1 };
    const { data } = await page("Page.captureScreenshot", { format: "png", captureBeyondViewport: !!full, clip });
    writeFileSync(file, Buffer.from(data, "base64"));
    return data;
  };
  return { evaluate, until, settle, go, shot, body, responses };
}

// Runs in the page. Returns the document without scripts, with the CSS rules that can match it.
function snapshot(sheetTexts, title, extra) {
  const warnings = [];
  const absolute = (css, base) => css.replace(/url\((?:"((?:\\.|[^"\\])*)"|'((?:\\.|[^'\\])*)'|([^"')]*))\)/g, (all, a, b, c) => {
    const ref = (a ?? b ?? c).trim();
    if (!ref || /^(#|data:)/.test(ref)) return all;
    try { return `url("${new URL(ref, base).href}")`; } catch { return all; }
  });
  // Dropping a pseudo-class only widens what a selector matches, so a needed rule is never lost.
  const plain = (s) => s.replace(/(\[[^\]]*\])|(?<!\\)::?[\w-]+(\([^)]*\))?/g, "$1");
  const matches = (selector) => {
    try { return !!(document.querySelector(selector) || document.querySelector(plain(selector).trim() || "*")); } catch { return true; }
  };
  // Preferences such as dark mode are fixed to what the page shows now; width conditions stay.
  const media = (condition, body) => {
    if (/width|height|aspect-ratio|orientation/.test(condition)) return `@media ${condition}{${body}}\n`;
    return !condition || matchMedia(condition).matches ? body : "";
  };
  // Split CSS source into [prelude, block] and [statement] pairs. The source is used instead of
  // CSSRule.cssText, which loses a shorthand that holds a variable when a longhand follows it.
  const split = (css) => {
    const parts = [];
    let start = 0, open = 0, depth = 0;
    for (const { 0: token, index } of css.matchAll(/\\[\s\S]|"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|url\((?!\s*["'])[^)]*\)|[{}()[\];]/g)) {
      if (/^[{([]$/.test(token)) {
        if (token === "{" && !depth) open = index;
        depth++;
      } else if (/^[})\]]$/.test(token)) {
        depth = Math.max(0, depth - 1);
        if (token !== "}" || depth) continue;
        parts.push([css.slice(start, open), css.slice(open + 1, index)]);
        start = index + 1;
      } else if (token === ";" && !depth) {
        parts.push([css.slice(start, index)]);
        start = index + 1;
      }
    }
    return [...parts, [css.slice(start)]].map(([prelude, block]) => [prelude.replace(/^(\s|\/\*\*\/)+/, "").trim(), block]);
  };
  const links = new Set();
  const load = (href) => {
    if (new URL(href).host === "fonts.googleapis.com") links.add(href);
    else if (sheetTexts[href] === undefined) warnings.push(`stylesheet not readable: ${href}`);
    else return sheet(sheetTexts[href], href);
    return "";
  };
  const serialize = (css, base, nested) => split(css).map(([prelude, block]) => {
    const [, name, condition] = prelude.match(/^@([\w-]+)\s*([\s\S]*)$/) || [];
    if (block === undefined) {
      const [, , ref, rest] = (name === "import" && condition.match(/^(url\()?\s*["']?([^"')\s]+)["']?\s*\)?([\s\S]*)$/)) || [];
      if (!ref) return prelude && name !== "charset" ? prelude + ";" : "";
      const [, layer, , layerName, supports, query] = rest.trim().match(/^(layer(\(([^)]*)\))?)?\s*(supports\((?:[^()]|\([^()]*\))*\))?\s*([\s\S]*)$/);
      let body = load(new URL(ref, base).href);
      if (layer) body = `@layer ${layerName || ""}{${body}}\n`;
      if (supports) body = `@supports ${supports.slice(8)}{${body}}\n`;
      return media(query, body);
    }
    if (name === "media") return media(condition, serialize(block, base, nested));
    if (/^(layer|supports|container|scope|starting-style)$/.test(name)) return `${prelude}{${serialize(block, base, nested)}}\n`;
    if (name) return `${prelude}{${block}}\n`;
    return nested || matches(prelude) ? `${prelude}{${serialize(block, base, true)}}\n` : "";
  }).join("");
  const sheet = (source, base) => serialize(absolute(source.replace(/("(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|url\((?!\s*["'])[^)]*\))|\/\*[\s\S]*?\*\//g, (all, kept) => kept || "/**/"), base), base);
  const css = [...document.styleSheets, ...document.adoptedStyleSheets].filter((s) => !s.disabled).map((s) => {
    if (s.href) return media(s.media.mediaText, load(s.href));
    let source = s.ownerNode?.textContent || "";
    if (!source.includes("@import")) {
      // Rules added by script are not in the element's text.
      const written = new CSSStyleSheet();
      written.replaceSync(source);
      if (written.cssRules.length !== s.cssRules.length) source = [...s.cssRules].map((rule) => rule.cssText).join("\n");
    }
    return media(s.media.mediaText, sheet(source, document.baseURI));
  }).join("");

  const live = [document.documentElement, ...document.documentElement.querySelectorAll("*")];
  const root = document.documentElement.cloneNode(true);
  const copies = [root, ...root.querySelectorAll("*")];
  live.forEach((from, i) => {
    const to = copies[i];
    if (from.matches(":modal, :popover-open")) warnings.push(`${from.localName} is in the top layer: position it with --css`);
    if (from.shadowRoot) warnings.push(`shadow DOM not exported: ${from.localName}`);
    if (from.matches("input")) {
      if (/^(password|hidden|file)$/.test(from.type)) to.removeAttribute("value");
      else to.setAttribute("value", from.value);
      to.toggleAttribute("checked", from.checked);
    } else if (from.matches("textarea")) to.textContent = from.value;
    else if (from.matches("option")) to.toggleAttribute("selected", from.selected);
    else if (from.matches("img")) {
      if (from.currentSrc) to.setAttribute("src", from.currentSrc);
      to.removeAttribute("loading");
    } else if (from.matches("canvas")) {
      try { to.style.background = `url("${from.toDataURL()}") 0 0 / 100% 100% no-repeat`; } catch { warnings.push("canvas not readable"); }
    } else if (from.matches("video, audio, iframe, object, embed")) {
      warnings.push(`${from.localName} not exported`);
      for (const name of ["src", "srcdoc", "data"]) to.removeAttribute(name);
    }
    if (from.scrollTop || from.scrollLeft) warnings.push(`scroll position lost: ${from.localName}`);
    for (const { name, value } of [...to.attributes]) {
      if (/^on|^(srcset|sizes|action|formaction|nonce|integrity|ping|autofocus)$/.test(name) || (name.startsWith("data-") && !css.includes(`[${name}`))) to.removeAttribute(name);
      else if (/^(xlink:)?href$/.test(name) && !value.startsWith("#") && to.localName !== "image") {
        if (to.localName === "use") warnings.push(`external SVG symbol not exported: ${value}`);
        to.setAttribute(name, "#");
      }
      else if (name === "style") to.setAttribute(name, absolute(value, document.baseURI));
      else if (value && (name === "src" || name === "poster" || to.localName === "image" && /href$/.test(name))) to.setAttribute(name, new URL(value, document.baseURI).href);
    }
  });
  root.querySelectorAll("head, script, noscript, template, style, link, source, track, param").forEach((e) => e.remove());
  const comments = document.createTreeWalker(root, NodeFilter.SHOW_COMMENT);
  const drop = [];
  while (comments.nextNode()) drop.push(comments.currentNode);
  drop.forEach((c) => c.remove());

  const head = document.createElement("head");
  head.innerHTML = '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title></title>';
  head.querySelector("title").textContent = title ?? document.title;
  for (const href of links) head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href }));
  const style = document.createElement("style");
  style.textContent = (css + extra).replace(/<\/style/gi, "<\\/style");
  head.append(style);
  root.prepend(head);
  const doctype = document.doctype ? "<!DOCTYPE html>\n" : "";
  return { html: doctype + root.outerHTML, warnings: [...new Set(warnings)] };
}

// Put every image and font the browser has loaded into the file. A font it never loaded is not used.
async function inline(html, body) {
  const missing = [];
  const data = new Map();
  const load = async (ref) => {
    if (!data.has(ref)) {
      const found = await body(ref);
      data.set(ref, found && `data:${found.mimeType};base64,${found.bytes.toString("base64")}`);
    }
    return data.get(ref);
  };
  const swap = async (source, pattern, build) => {
    const parts = [];
    let last = 0;
    for (const match of source.matchAll(pattern)) {
      parts.push(source.slice(last, match.index), await build(match));
      last = match.index + match[0].length;
    }
    return parts.join("") + source.slice(last);
  };
  const plain = (ref) => ref.replace(/&amp;/g, "&");
  const remote = /url\((?:"|&quot;)((?:https?|blob|file):.*?)(?:"|&quot;)\)/g;
  html = await swap(html, /@font-face\s*\{[^}]*\}/g, async ([face]) => {
    for (const [source, ref] of face.matchAll(remote)) {
      const found = await load(plain(ref));
      if (found) return face.replace(/src:[^;}]*/, () => `src: ${source.replace(ref, () => found)}`);
    }
    return face.search(remote) < 0 ? face : "";
  });
  const asset = async (ref) => {
    const found = await load(plain(ref));
    if (!found) missing.push(plain(ref));
    return found || "data:,";
  };
  html = await swap(html, remote, async ([all, ref]) => all.replace(ref, await asset(ref)));
  html = await swap(html, /(<(?:img|input|image|video)\b[^>]*?\s(?:src|poster|(?:xlink:)?href)=")((?:https?|blob|file):[^"]*)"/g, async ([, before, ref]) => `${before}${await asset(ref)}"`);
  return { html, missing: [...new Set(missing)] };
}

// Runs in a blank page. A pixel differs when its red, green and blue differences add up to more than 60.
async function compare(images) {
  const [a, b] = await Promise.all(images.map(async (data) => {
    const bitmap = await createImageBitmap(await (await fetch(`data:image/png;base64,${data}`)).blob());
    const canvas = new OffscreenCanvas(bitmap.width, bitmap.height).getContext("2d");
    canvas.drawImage(bitmap, 0, 0);
    return canvas.getImageData(0, 0, bitmap.width, bitmap.height);
  }));
  let count = 0, top = null, bottom = null;
  for (let i = 0; i < a.data.length; i += 4) {
    if (Math.abs(a.data[i] - b.data[i]) + Math.abs(a.data[i + 1] - b.data[i + 1]) + Math.abs(a.data[i + 2] - b.data[i + 2]) <= 60) continue;
    count++;
    bottom = Math.floor(i / 4 / a.width);
    top ??= bottom;
  }
  return { percent: (400 * count) / a.data.length, rows: count ? [top, bottom] : null };
}

async function run() {
  const endpoint = await new Promise((done, fail) => {
    let seen = "";
    browser.stderr.on("data", (chunk) => {
      const found = (seen += chunk).match(/DevTools listening on (ws:\S+)/);
      if (found) done(found[1]);
    });
    browser.once("error", fail);
    setTimeout(() => fail(new Error("Chromium did not start")), 15000).unref();
  });
  const socket = new WebSocket(endpoint);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = () => fail(new Error("cannot reach Chromium")); });
  let next = 0;
  const waiting = new Map();
  const listeners = new Map();
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    const { id, error, result } = message;
    if (!waiting.has(id)) return listeners.get(message.sessionId)?.(message);
    const { done, fail } = waiting.get(id);
    waiting.delete(id);
    error ? fail(new Error(error.message)) : done(result);
  };
  const send = (method, params = {}, sessionId) => new Promise((done, fail) => {
    waiting.set(++next, { done, fail });
    socket.send(JSON.stringify({ id: next, method, params, sessionId }));
  });

  const source = await openTab(send, listeners);
  await source.go(url);
  if (setup) {
    // A sign-in redirect may have left the site: never hand the setup values to another origin.
    if (await source.evaluate("location.origin") !== await source.evaluate(`new URL(${JSON.stringify(url)}).origin`)) throw new Error("the page moved to another origin before --setup could run");
    await source.evaluate(`(async () => {${setup}\n})().then(() => true)`);
    await source.go(url);
  }
  const ready = async () => {
    if (opt.ready) await source.until(`(async () => !!(${opt.ready}))()`, "--ready did not become true");
    await source.settle();
  };
  await ready();
  if (act) {
    await source.evaluate(`(async () => {${act}\n})().then(() => true)`);
    await ready();
  }
  await source.evaluate("document.activeElement?.blur(), scrollTo(0, 0)");

  const sheetTexts = {};
  for (const [address, { type }] of source.responses) {
    if (type === "Stylesheet") sheetTexts[address] = (await source.body(address))?.bytes.toString();
  }
  const before = await source.shot(`${out}-source.png`);
  const { html: raw, warnings } = await source.evaluate(`(${snapshot})(${JSON.stringify(sheetTexts)}, ${JSON.stringify(opt.title)}, ${JSON.stringify(extraCss)})`);
  const { html, missing } = await inline(raw, source.body);
  const finalUrl = await source.evaluate("location.href");
  await source.shot(`${out}-source-full.png`, true);
  writeFileSync(`${out}.html`, html);

  const copy = await openTab(send, listeners);
  await copy.go(pathToFileURL(`${out}.html`).href);
  await copy.settle();
  const after = await copy.shot(`${out}-export.png`);
  await copy.shot(`${out}-export-full.png`, true);
  const blank = await openTab(send, listeners);
  const diff = await blank.evaluate(`(${compare})(${JSON.stringify([before, after])})`);
  socket.close();
  const passed = diff.percent < maxDiff;
  console.log(JSON.stringify({ html: `${out}.html`, bytes: Buffer.byteLength(html), finalUrl, diffPercent: +diff.percent.toFixed(3), diffRows: diff.rows, passed, missing, warnings }, null, 1));
  return passed;
}

try {
  process.exitCode = (await run()) ? 0 : 1;
} catch (error) {
  console.error(`export failed: ${error.message}`);
  process.exitCode = 1;
} finally {
  // Chromium keeps writing its profile until it has exited; remove the profile only after that.
  const exited = new Promise((done) => browser.once("exit", done));
  browser.kill();
  await Promise.race([exited, new Promise((done) => setTimeout(done, 3000).unref())]);
  rmSync(browserProfile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
