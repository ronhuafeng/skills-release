// Exports made-up pages from two local servers. Needs Node 22+ and a Chromium (see scripts/export.mjs).
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, describe, test } from "node:test";

const dir = mkdtempSync(join(tmpdir(), "page-export-test-"));
const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><rect width="40" height="40" fill="#d33"/></svg>';
let site, cdn, base, other;

const page = () => `<!doctype html><html lang="zh-CN" data-look="calm"><head><title>合同清单</title>
<meta name="csrf-token" content="SECRET-META">
<link rel="stylesheet" href="/app.css"><link rel="stylesheet" href="${other}/lib.css">
<style>@media (prefers-color-scheme: dark){body{background:#000}} .never-used{color:red}
@layer base{.only-elsewhere{margin:0}} @layer late{.box{color:#246}} @layer base{.box{color:#c00}}</style></head>
<body data-user="SECRET-DATA" onclick="void 0">
<!-- SECRET-COMMENT --><h1 class="title">合同清单</h1>
<img class="logo" src="/logo.svg" alt="标志" loading="lazy"><div class="box photo">带底图</div><p class="lib">来自另一个域名的样式</p>
<form action="/save"><input id="name"><input type="password" value="SECRET-PASSWORD"><input type="hidden" value="SECRET-HIDDEN">
<input type="checkbox" id="check"><select id="pick"><option>甲</option><option>乙</option></select><textarea id="note"></textarea></form>
<canvas id="chart" width="200" height="80"></canvas>
<div class="scroll"><p>开头</p><div style="height:1500px"></div><p>结尾</p></div>
<a href="/detail/7?token=SECRET-LINK">详情</a><button id="more">展开</button><div id="late">正在读取</div>
<script>
const token = "SECRET-SCRIPT";
document.adoptedStyleSheets = [Object.assign(new CSSStyleSheet(), {})];
document.adoptedStyleSheets[0].replaceSync(".title{letter-spacing:4px}");
document.querySelector("#name").value = "填写的内容"; document.querySelector("#check").checked = true;
document.querySelector("#pick").selectedIndex = 1; document.querySelector("#note").value = "备注";
const c = document.querySelector("#chart").getContext("2d"); c.fillStyle = "#184"; c.fillRect(0, 0, 150, 80);
document.querySelector("#more").onclick = () => { document.querySelector("#late").append("，已展开"); };
fetch("/api/items").then((r) => r.text()).then((t) => { document.querySelector("#late").textContent = t; });
</script></body></html>`;

const listen = (handler) => new Promise((done) => { const s = createServer(handler).listen(0, "127.0.0.1", () => done(s)); });
before(async () => {
  cdn = await listen((q, r) => { r.setHeader("content-type", "text/css"); r.end(".lib{color:#639;font-size:20px} .lib-unused{color:red}"); });
  other = `http://127.0.0.1:${cdn.address().port}`;
  site = await listen((q, r) => {
    const signedIn = /session=ok/.test(q.headers.cookie || "");
    const send = (type, body, status = 200) => { r.writeHead(status, { "content-type": `${type}; charset=utf-8` }); r.end(body); };
    if (q.url === "/list") return signedIn ? send("text/html", page()) : send("text/html", "<title>登录</title>请登录");
    if (q.url === "/login") { r.setHeader("set-cookie", "session=ok; HttpOnly; Path=/"); return send("text/plain", "ok"); }
    if (q.url === "/away") { r.writeHead(302, { location: `${other}/` }); return r.end(); }
    if (q.url === "/api/items") return setTimeout(() => send("text/plain", "三份合同"), 1500);
    if (q.url === "/app.css") return send("text/css", `@import "/more.css"; :root{--ink:#123456} [data-look=calm] body{color:var(--ink)} .logo:hover{opacity:.5} .photo{--line:4px solid #07c;border:var(--line);border-left-width:9px;background:url(logo.svg) right no-repeat;height:40px;width:300px} .scroll{height:200px;overflow:auto}`);
    if (q.url === "/more.css") return send("text/css", "h1{font-size:30px}");
    if (q.url === "/logo.svg") return send("image/svg+xml", svg);
    if (q.url === "/unlike") return send("text/html", "<!doctype html><title>x</title><div id=a></div><script>a.attachShadow({mode:'open'}).innerHTML='<div style=\"height:900px;background:#000\"></div>'</script>");
    send("text/plain", "没有", 404);
  });
  base = `http://127.0.0.1:${site.address().port}`;
});
after(() => { site.close(); cdn.close(); if (process.env.KEEP) console.log(dir); else rmSync(dir, { recursive: true, force: true }); });

const file = (name, body) => { writeFileSync(join(dir, name), body); return join(dir, name); };
const setup = file("setup.js", "await fetch('/login', { method: 'POST' });");
const ready = "!document.body.innerText.includes('正在读取')";
const run = (...args) => new Promise((done) => {
  const child = spawn(process.execPath, [new URL("../scripts/export.mjs", import.meta.url).pathname, ...args]);
  let stdout = "", stderr = "";
  child.stdout.on("data", (d) => { stdout += d; });
  child.stderr.on("data", (d) => { stderr += d; });
  child.on("close", (code) => done({ code, stderr, report: stdout ? JSON.parse(stdout) : null }));
});

describe("export.mjs", { concurrency: true }, () => {
test("exports a signed-in page into one file that looks the same", async () => {
  const result = await run(`${base}/list`, "--out", join(dir, "list"), "--title", "合同清单（示例数据）",
    "--setup", setup, "--ready", ready,
    "--act", file("act.js", "document.querySelector('#more').click();"));
  assert.equal(result.code, 0, JSON.stringify(result));
  // Only the dots of the removed password differ.
  assert.ok(result.report.diffPercent < 0.05);
  assert.deepEqual([result.report.missing, result.report.warnings], [[], []]);
  const html = readFileSync(join(dir, "list.html"), "utf8");
  for (const part of ["三份合同，已展开", "填写的内容", "合同清单（示例数据）", "--ink", "letter-spacing", "data-look", "data:image/svg+xml;base64", "data:image/png;base64", ".lib{"]) assert.ok(html.includes(part), part);
  assert.doesNotMatch(html, /SECRET|<script|https?:\/\/127|never-used|lib-unused|prefers-color-scheme|onclick/);
});

test("--css lets an inner scroll area show its whole content in the export only", async () => {
  const args = [`${base}/list`, "--setup", setup, "--ready", ready];
  const result = await run(...args, "--out", join(dir, "tall"), "--css", file("tall.css", ".scroll{height:auto}"), "--max-diff", "50");
  assert.equal(result.code, 0, JSON.stringify(result));
  const pixels = (name) => readFileSync(join(dir, name)).readUInt32BE(20);
  assert.ok(pixels("tall-export-full.png") > pixels("tall-source-full.png") + 500);
});

test("rejects an export that does not look like the page", async () => {
  const { code, report } = await run(`${base}/unlike`, "--out", join(dir, "unlike"));
  assert.equal(code, 1);
  assert.ok(report.diffPercent > 50 && !report.passed);
  assert.deepEqual(report.warnings, ["shadow DOM not exported: div"]);
});

test("fails on an HTTP error and keeps --setup away from another origin", async () => {
  const missing = await run(`${base}/nowhere`, "--out", join(dir, "missing"));
  assert.match(missing.stderr, /HTTP 404/);
  const away = await run(`${base}/away`, "--out", join(dir, "away"), "--setup", setup);
  assert.match(away.stderr, /another origin/);
  assert.deepEqual([missing.code, away.code], [1, 1]);
});
});
