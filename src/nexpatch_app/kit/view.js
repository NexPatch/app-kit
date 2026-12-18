/* A NexPatch app's view in the chat (infra plan 049, D349): the page an MCP
   Apps host (AgenticOS's web chat) draws with a tool's result.

   The host runs the view in a sandbox with no network: everything is in
   this one document, and the page talks to the host only through
   postMessage (JSON-RPC 2.0, MCP Apps 2026-01-26): ui/initialize, then
   ui/notifications/initialized; the host sends tool-input and tool-result;
   the page asks tools/call (a job's status, a button) and ui/open-link, and
   tells size-changed. Data is set only as text, never as HTML.

   The kit's layouts are card, table, state, job and media. An app's own
   view sets NPView.draw = function (data, kit) { ... } before this runs
   (nexpatch/views/base.html, block draw). */
(function () {
  "use strict";

  var PROTOCOL = "2026-01-26";
  var FINAL = { done: 1, needs_review: 1, failed: 1, cancelled: 1 };
  var ROWS_MAX = 200;
  var COLUMNS_MAX = 8;
  var POLL_FIRST_MS = 2000;
  var POLL_MAX_MS = 10000;
  var POLL_FOR_MS = 30 * 60 * 1000;
  var IMAGE = /^data:image\/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/;

  var config = JSON.parse(document.getElementById("np-view-config").textContent);
  var words = config.words || {};
  var root = document.getElementById("np-view");
  var host = window.parent;
  var nextId = 1;
  var pending = {};
  var lastHeight = 0;
  var poll = null;
  var started = 0;
  var custom = window.NPView && typeof window.NPView.draw === "function" ? window.NPView.draw : null;

  // --- talking to the host ----------------------------------------------------

  function send(message) {
    host.postMessage(message, "*");
  }

  function request(method, params) {
    return new Promise(function (resolve, reject) {
      var id = nextId++;
      pending[id] = { resolve: resolve, reject: reject };
      send({ jsonrpc: "2.0", id: id, method: method, params: params || {} });
    });
  }

  function notify(method, params) {
    send({ jsonrpc: "2.0", method: method, params: params || {} });
  }

  function callTool(name, args) {
    return request("tools/call", { name: name, arguments: args || {} }).then(function (result) {
      if (result && result.isError) {
        throw new Error(textOf(result) || say("view_failed_plain"));
      }
      return result ? result.structuredContent : null;
    });
  }

  function openApp(href) {
    var url = appUrl(href);
    if (url) request("ui/open-link", { url: url }).catch(function () {});
  }

  window.addEventListener("message", function (event) {
    if (event.source !== host) return;
    var message = event.data;
    if (!message || message.jsonrpc !== "2.0") return;
    if (message.id !== undefined && pending[message.id] && !message.method) {
      var waiting = pending[message.id];
      delete pending[message.id];
      if (message.error) waiting.reject(new Error(message.error.message || "error"));
      else waiting.resolve(message.result);
    } else if (message.method === "ui/notifications/tool-result") {
      draw(message.params || {});
    } else if (message.method === "ui/notifications/host-context-changed") {
      context(message.params || {});
    }
  });

  function context(found) {
    if (found && (found.theme === "light" || found.theme === "dark")) {
      document.documentElement.setAttribute("data-theme", found.theme);
    }
  }

  function tellSize() {
    var height = document.documentElement.scrollHeight;
    if (typeof height === "number" && height > 0 && height !== lastHeight) {
      lastHeight = height;
      notify("ui/notifications/size-changed", { height: height });
    }
  }

  // --- small helpers ----------------------------------------------------------

  function say(key, values) {
    var text = words[key] !== undefined ? String(words[key]) : key;
    for (var name in values || {}) {
      text = text.split("{" + name + "}").join(String(values[name]));
    }
    return text;
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function add(parent) {
    for (var i = 1; i < arguments.length; i++) {
      if (arguments[i]) parent.appendChild(arguments[i]);
    }
    return parent;
  }

  function isScalar(value) {
    return value === null || ["string", "number", "boolean"].indexOf(typeof value) >= 0;
  }

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  function label(key) {
    var named = words["field_" + key];
    if (named) return named;
    var text = String(key).replace(/[_-]+/g, " ").trim();
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function shown(value) {
    if (value === null || value === undefined) return "–";
    if (typeof value === "boolean") return value ? say("yes") : say("no");
    if (typeof value === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d/.test(value)) {
      var moment = new Date(value);
      if (!isNaN(moment.getTime())) {
        return moment.toLocaleString(config.language || "en", {
          dateStyle: "medium",
          timeStyle: "short",
        });
      }
    }
    return String(value);
  }

  function textOf(result) {
    var parts = (result && result.content) || [];
    for (var i = 0; i < parts.length; i++) {
      if (parts[i] && parts[i].type === "text") return String(parts[i].text || "");
    }
    return "";
  }

  function appUrl(href) {
    if (!config.base_url) return null;
    var path = typeof href === "string" && href.charAt(0) === "/" && href.charAt(1) !== "/" ? href : "/";
    return config.base_url + path;
  }

  function badge(state) {
    var node = el("span", "np-badge", words["state_" + state] || state);
    node.setAttribute("data-state", state);
    return node;
  }

  function button(text, onClick, primary) {
    var node = el("button", primary ? "np-button np-primary" : "np-button", text);
    node.setAttribute("type", "button");
    node.addEventListener("click", onClick);
    return node;
  }

  function span(seconds) {
    if (!seconds || seconds.length !== 2) return "";
    var low = Math.min(seconds[0], seconds[1]);
    var high = Math.max(seconds[0], seconds[1]);
    var a;
    var b;
    if (high < 90) {
      a = Math.max(10, Math.round(low / 10) * 10);
      b = Math.max(a, Math.ceil(high / 10) * 10);
      return a === b ? say("span_about_seconds", { a: a }) : say("span_seconds", { a: a, b: b });
    }
    a = Math.max(1, Math.round(low / 60));
    b = Math.max(a, Math.ceil(high / 60));
    return a === b ? say("span_about_minutes", { a: a }) : say("span_minutes", { a: a, b: b });
  }

  // --- the parts every layout shares (UX A2: what was used, what to check) ----

  function fields(data, skip) {
    var list = el("dl", "np-fields");
    var any = false;
    Object.keys(data).forEach(function (key) {
      if (skip[key]) return;
      var value = data[key];
      if (isScalar(value)) {
        add(list, el("dt", "", label(key)), el("dd", "", shown(value)));
        any = true;
      } else if (Array.isArray(value) && value.every(isScalar)) {
        add(list, el("dt", "", label(key)), el("dd", "", value.map(shown).join(", ")));
        any = true;
      } else if (isObject(value)) {
        var inner = el("dd");
        inner.appendChild(fields(value, {}));
        add(list, el("dt", "", label(key)), inner);
        any = true;
      }
    });
    return any ? list : null;
  }

  function usedAndCheck(data) {
    var box = el("div", "np-notes");
    var any = false;
    if (Array.isArray(data.used) && data.used.length) {
      box.appendChild(el("p", "np-muted", say("view_used", { list: data.used.map(String).join(", ") })));
      any = true;
    }
    if (typeof data.check === "string" && data.check) {
      var check = el("div", "np-check");
      add(check, el("strong", "", say("check_before")), el("p", "", data.check));
      box.appendChild(check);
      any = true;
    }
    return any ? box : null;
  }

  function media(value) {
    var src = typeof value === "string" ? value : isObject(value) ? value.src : null;
    if (typeof src !== "string" || !IMAGE.test(src)) return null;
    var figure = el("figure", "np-media");
    var image = el("img");
    image.setAttribute("src", src);
    image.setAttribute("alt", (isObject(value) && value.alt) || "");
    figure.appendChild(image);
    if (isObject(value) && value.caption) figure.appendChild(el("figcaption", "", value.caption));
    return figure;
  }

  // --- the layouts --------------------------------------------------------------

  var SHARED = { title: 1, name: 1, state: 1, href: 1, used: 1, check: 1 };

  function card(data) {
    var box = el("section", "np-card");
    var head = add(el("div", "np-head"), el("h2", "np-h", data.title || data.name || say("view_result")));
    if (typeof data.state === "string") head.appendChild(badge(data.state));
    add(box, head, fields(data, SHARED), usedAndCheck(data));
    return box;
  }

  function rowsOf(data) {
    if (Array.isArray(data.rows)) return { key: "rows", rows: data.rows };
    var keys = Object.keys(data);
    for (var i = 0; i < keys.length; i++) {
      var value = data[keys[i]];
      if (Array.isArray(value) && value.length && value.every(isObject)) {
        return { key: keys[i], rows: value };
      }
    }
    return { key: "", rows: [] };
  }

  function table(data) {
    var box = el("section", "np-card");
    var found = rowsOf(data);
    var title = data.title || (found.key ? label(found.key) : say("view_result"));
    box.appendChild(el("h2", "np-h", title));
    if (!found.rows.length) {
      box.appendChild(el("p", "np-muted", say("nothing_yet")));
      return box;
    }
    var columns = [];
    found.rows.slice(0, 20).forEach(function (row) {
      Object.keys(row).forEach(function (key) {
        if (key !== "href" && isScalar(row[key]) && columns.indexOf(key) < 0) columns.push(key);
      });
    });
    columns = columns.slice(0, COLUMNS_MAX);
    var order = { key: null, up: true };
    var wrap = el("div", "np-scroll");
    var grid = el("table", "np-table");
    var body = el("tbody");

    function fill() {
      var rows = found.rows.slice(0, ROWS_MAX);
      if (order.key) {
        rows.sort(function (a, b) {
          var x = a[order.key];
          var y = b[order.key];
          var result = x === y ? 0 : x === null || x === undefined ? 1 : y === null || y === undefined ? -1 : x > y ? 1 : -1;
          return order.up ? result : -result;
        });
      }
      while (body.firstChild) body.removeChild(body.firstChild);
      rows.forEach(function (row) {
        var line = el("tr");
        columns.forEach(function (key) {
          line.appendChild(el("td", "", shown(row[key])));
        });
        if (typeof row.href === "string" && config.base_url) {
          line.className = "np-link";
          line.addEventListener("click", function () {
            openApp(row.href);
          });
        }
        body.appendChild(line);
      });
    }

    var head = el("tr");
    columns.forEach(function (key) {
      var cell = el("th");
      cell.appendChild(
        button(label(key), function () {
          order = { key: key, up: order.key === key ? !order.up : true };
          fill();
        })
      );
      head.appendChild(cell);
    });
    add(grid, add(el("thead"), head), body);
    fill();
    add(box, add(wrap, grid));
    var count = found.rows.length;
    box.appendChild(el("p", "np-muted", say("view_rows", { n: count })));
    if (count > ROWS_MAX) box.appendChild(el("p", "np-muted", say("view_more", { n: count - ROWS_MAX })));
    add(box, usedAndCheck(data));
    return box;
  }

  function stateView(data) {
    var box = el("section", "np-card");
    box.appendChild(el("p", "np-summary", data.summary || say("nothing_yet")));
    var counts = data.counts || {};
    var chips = el("ul", "np-chips");
    Object.keys(counts).forEach(function (key) {
      chips.appendChild(el("li", "", label(key) + ": " + counts[key]));
    });
    if (chips.firstChild) box.appendChild(chips);
    var items = Array.isArray(data.attention) ? data.attention : [];
    if (items.length) {
      var list = el("ul", "np-list");
      items.forEach(function (item) {
        // app-kit issue 145: a failed item in the failed colour with its own word,
        // never read as "needs you".
        var failed = item.kind === "failed";
        var line = add(el("li", failed ? "np-item-failed" : "np-item-needs"), el("strong", "", item.title || ""));
        if (failed) line.appendChild(el("span", "np-badge-failed", say("view_item_failed")));
        if (item.why) line.appendChild(el("span", "np-muted", " · " + item.why));
        if (item.since) line.appendChild(el("span", "np-muted", " · " + shown(item.since)));
        if (item.href && config.base_url) {
          line.appendChild(
            button(say("view_open_item"), function () {
              openApp(item.href);
            })
          );
        }
        list.appendChild(line);
      });
      box.appendChild(list);
    }
    return box;
  }

  function job(data, kit) {
    var box = el("section", "np-card");
    var state = data.state || "queued";
    var head = add(el("div", "np-head"), el("h2", "np-h", data.title || say("job")), badge(state));
    box.appendChild(head);
    if (data.step) box.appendChild(el("p", "", say("job_now", { step: data.step })));
    if (!FINAL[state] && data.typical) box.appendChild(el("p", "np-muted", say("job_typical", { span: span(data.typical) })));
    if (Array.isArray(data.steps) && data.steps.length) {
      var steps = el("ol", "np-steps");
      data.steps.forEach(function (step) {
        add(steps, add(el("li"), el("span", "", step.name), badge(step.state)));
      });
      box.appendChild(steps);
    }
    var result = data.result;
    if (isObject(result)) {
      if (result.failure) box.appendChild(el("p", "np-error", result.failure));
      add(box, media(result.media || result.image));
      if (typeof result.text === "string") box.appendChild(el("p", "np-text", result.text));
      var rest = {};
      Object.keys(result).forEach(function (key) {
        if (["failure", "media", "image", "text"].indexOf(key) < 0) rest[key] = result[key];
      });
      add(box, fields(rest, {}), usedAndCheck(result));
    }
    if (state === "needs_review") box.appendChild(el("p", "", say("job_review_note")));
    if (!FINAL[state] && data.job) {
      box.appendChild(el("p", "np-muted", say("view_job_follows")));
      box.appendChild(
        button(say("cancel_job"), function (event) {
          event.target.textContent = say("cancelling");
          callTool("job_cancel", { job: data.job }).then(
            function () {
              follow(data, kit, 0);
            },
            function (error) {
              kit.problem(error.message);
            }
          );
        })
      );
      follow(data, kit, POLL_FIRST_MS);
    }
    return box;
  }

  function follow(data, kit, wait) {
    if (poll) clearTimeout(poll);
    if (!started) started = Date.now();
    if (Date.now() - started > POLL_FOR_MS) return;
    poll = setTimeout(function () {
      poll = null;
      callTool("job_status", { job: data.job }).then(
        function (status) {
          if (status) kit.redraw(status, Math.min(POLL_MAX_MS, Math.max(POLL_FIRST_MS, wait * 1.5)));
        },
        function (error) {
          kit.problem(error.message + " " + say("view_follow_in_app"));
        }
      );
    }, wait);
  }

  function mediaView(data) {
    var box = el("section", "np-card");
    if (data.title) box.appendChild(el("h2", "np-h", data.title));
    add(box, media(data.media || data.image));
    if (typeof data.text === "string") box.appendChild(el("p", "np-text", data.text));
    var skip = { title: 1, media: 1, image: 1, text: 1, href: 1, used: 1, check: 1 };
    add(box, fields(data, skip), usedAndCheck(data));
    return box;
  }

  var LAYOUTS = { card: card, table: table, state: stateView, job: job, media: mediaView };

  // --- drawing a result -----------------------------------------------------------

  function footer(data) {
    if (!config.base_url) return null;
    var href = isObject(data) && typeof data.href === "string" ? data.href : "/";
    return add(
      el("footer", "np-foot"),
      button(say("view_open", { app: config.title }), function () {
        openApp(href);
      })
    );
  }

  function problemBox(text) {
    var box = el("p", "np-error", text);
    box.setAttribute("role", "alert");
    return box;
  }

  function show(nodes) {
    while (root.firstChild) root.removeChild(root.firstChild);
    nodes.forEach(function (node) {
      if (node) root.appendChild(node);
    });
    tellSize();
  }

  function render(data) {
    var kit = {
      el: el,
      add: add,
      say: say,
      fields: fields,
      media: media,
      callTool: callTool,
      openApp: openApp,
      problem: function (text) {
        root.appendChild(problemBox(text));
        tellSize();
      },
      redraw: function (next, wait) {
        if (poll) clearTimeout(poll);
        render(next);
        if (next && !FINAL[next.state] && next.job) follow(next, kit, wait || POLL_FIRST_MS);
      },
    };
    var drawn;
    try {
      drawn = custom ? custom(data, kit) : (LAYOUTS[config.layout] || card)(data, kit);
    } catch (error) {
      drawn = problemBox(say("view_failed", { text: String(error && error.message) }));
    }
    show([drawn, footer(data)]);
  }

  function draw(result) {
    if (result.isError) {
      show([problemBox(say("view_failed", { text: textOf(result) || "–" })), footer(null)]);
      return;
    }
    var data = result.structuredContent;
    if (!isObject(data)) {
      var text = textOf(result);
      show([el("p", "np-text", text || say("nothing_yet")), footer(null)]);
      return;
    }
    render(data);
  }

  // --- start --------------------------------------------------------------------------

  root.appendChild(el("p", "np-muted", say("view_loading")));
  request("ui/initialize", {
    protocolVersion: PROTOCOL,
    appInfo: { name: config.app, version: config.version },
    appCapabilities: {},
  }).then(
    function (answer) {
      context((answer && answer.hostContext) || {});
      notify("ui/notifications/initialized");
      tellSize();
    },
    function () {
      show([problemBox(say("view_no_host"))]);
    }
  );
})();
