// Drives a view's document (infra plan 049, D349) the way an MCP Apps host
// does, without a browser: a small fake DOM, and a fake host that answers
// like AgenticOS's web chat (frontend/src/lib/mcp-app-host.ts): ui/initialize
// with the host context, then tool-input and tool-result after the page's
// initialized notification; tools/call from the answers given; ui/open-link
// recorded. Used by nexpatch_app.testing.render_view.
//
// stdin: {"document", "result", "theme", "answers": {"<tool>": [result, ...]},
//         "actions": [{"click": "<button text>"} | {"advance": <timers>}]}
// stdout: {"outline": [...], "calls": [...], "links": [...], "sizes": [...],
//          "theme", "initialized", "errors": [...]}
"use strict";

const vm = require("node:vm");

function read() {
  return new Promise((resolve) => {
    let text = "";
    process.stdin.setEncoding("utf8");
    process.stdin.on("data", (chunk) => (text += chunk));
    process.stdin.on("end", () => resolve(JSON.parse(text)));
  });
}

class Node {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = {};
    this.listeners = {};
    this.text = null;
    this.className = "";
  }
  get firstChild() {
    return this.children[0] || null;
  }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.text = null;
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    this.children = this.children.filter((c) => c !== child);
    child.parentNode = null;
    return child;
  }
  get textContent() {
    if (this.text !== null) return this.text;
    return this.children.map((c) => c.textContent).join("");
  }
  set textContent(value) {
    this.children = [];
    this.text = String(value);
  }
  set innerHTML(value) {
    throw new Error("innerHTML is not allowed in a view");
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  getAttribute(name) {
    return name in this.attributes ? this.attributes[name] : null;
  }
  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }
  click() {
    (this.listeners.click || []).forEach((fn) => fn({ target: this, preventDefault() {} }));
  }
  walk(fn) {
    fn(this);
    this.children.forEach((c) => c.walk(fn));
  }
}

function outline(root) {
  const lines = [];
  function line(node, depth) {
    const tag = node.tagName.toLowerCase();
    const name = tag + (node.className ? "." + node.className.split(" ").join(".") : "");
    const extra = [];
    if (node.attributes["data-state"]) extra.push("state=" + node.attributes["data-state"]);
    if (tag === "img") extra.push("src=" + (node.attributes.src || "").slice(0, 22) + "…", "alt=" + (node.attributes.alt || ""));
    const own = node.text !== null ? node.text : "";
    lines.push("  ".repeat(depth) + name + (extra.length ? " [" + extra.join(" ") + "]" : "") + (own ? ": " + own : ""));
    node.children.forEach((c) => line(c, depth + 1));
  }
  root.children.forEach((c) => line(c, 0));
  return lines;
}

async function main() {
  const input = await read();
  const doc = input.document;
  const config = (doc.match(/<script type="application\/json" id="np-view-config">([\s\S]*?)<\/script>/) || [])[1];
  const scripts = [...doc.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  const out = { outline: [], calls: [], links: [], sizes: [], theme: null, initialized: false, errors: [] };

  const html = new Node("html");
  const view = new Node("main");
  const configNode = new Node("script");
  configNode.textContent = config || "{}";
  html.appendChild(view);
  Object.defineProperty(html, "scrollHeight", { get: () => 40 + 20 * outline(view).length });
  const byId = { "np-view": view, "np-view-config": configNode };
  const document = {
    documentElement: html,
    createElement: (tag) => new Node(tag),
    getElementById: (id) => byId[id] || null,
  };

  const timers = [];
  let clock = 0;
  const listeners = [];
  const answers = input.answers || {};
  const host = {
    postMessage(message) {
      Promise.resolve().then(() => receive(message));
    },
  };
  const window = {
    parent: host,
    document,
    addEventListener: (type, fn) => type === "message" && listeners.push(fn),
  };
  window.window = window;

  function toPage(message) {
    Promise.resolve().then(() => listeners.forEach((fn) => fn({ source: host, data: message })));
  }

  function reply(id, result) {
    toPage({ jsonrpc: "2.0", id, result });
  }

  function receive(message) {
    const { id, method, params = {} } = message || {};
    if (method === "ui/initialize") {
      reply(id, {
        protocolVersion: "2026-01-26",
        hostInfo: { name: "AgenticOS", version: "1" },
        hostCapabilities: { serverTools: {}, serverResources: {}, openLinks: {} },
        hostContext: { theme: input.theme || "dark", locale: "en", displayMode: "inline" },
      });
    } else if (method === "ui/notifications/initialized") {
      out.initialized = true;
      toPage({ jsonrpc: "2.0", method: "ui/notifications/tool-input", params: { arguments: {} } });
      toPage({ jsonrpc: "2.0", method: "ui/notifications/tool-result", params: input.result });
    } else if (method === "ui/notifications/size-changed") {
      out.sizes.push(params.height);
    } else if (method === "tools/call") {
      out.calls.push({ name: params.name, arguments: params.arguments });
      const queue = answers[params.name];
      if (!queue || !queue.length) {
        toPage({ jsonrpc: "2.0", id, error: { code: -32000, message: "no answer for " + params.name } });
        return;
      }
      const next = queue.length > 1 ? queue.shift() : queue[0];
      if (next && next.error) toPage({ jsonrpc: "2.0", id, error: { code: -32000, message: next.error } });
      else reply(id, next);
    } else if (method === "ui/open-link") {
      out.links.push(params.url);
      reply(id, {});
    } else if (id !== undefined) {
      toPage({ jsonrpc: "2.0", id, error: { code: -32601, message: method + " is not supported here" } });
    }
  }

  const sandbox = {
    window,
    document,
    JSON,
    Math,
    Date,
    Promise,
    Object,
    Array,
    String,
    Number,
    Error,
    isNaN,
    setTimeout: (fn, ms) => {
      const id = timers.length + 1;
      timers.push({ id, at: clock + (ms || 0), fn, done: false });
      return id;
    },
    clearTimeout: (id) => {
      const found = timers.find((t) => t.id === id);
      if (found) found.done = true;
    },
  };
  vm.createContext(sandbox);
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  try {
    for (const script of scripts) vm.runInContext(script, sandbox);
  } catch (error) {
    out.errors.push(String(error && error.stack ? error.stack : error));
  }
  for (let i = 0; i < 20; i++) await settle();

  async function advance(count) {
    for (let n = 0; n < count; n++) {
      const next = timers.filter((t) => !t.done).sort((a, b) => a.at - b.at)[0];
      if (!next) return;
      next.done = true;
      clock = next.at;
      next.fn();
      for (let i = 0; i < 20; i++) await settle();
    }
  }

  for (const action of input.actions || []) {
    if (action.advance) await advance(action.advance);
    if (action.click) {
      let found = null;
      view.walk((node) => {
        if (!found && node.tagName === "BUTTON" && node.textContent === action.click) found = node;
      });
      if (found) found.click();
      else out.errors.push("no button " + JSON.stringify(action.click));
      for (let i = 0; i < 20; i++) await settle();
    }
  }
  out.theme = html.getAttribute("data-theme");
  out.outline = outline(view);
  process.stdout.write(JSON.stringify(out));
}

main().catch((error) => {
  process.stdout.write(JSON.stringify({ errors: [String(error && error.stack)] }));
});
