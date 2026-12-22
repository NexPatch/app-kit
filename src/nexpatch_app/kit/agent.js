/* The agent window (nexpatch/agent.html, infra plan 057, D405–D409).
 *
 * The launcher opens the window (a manual popover: it stays open while the
 * person works on the page; the close button, the launcher and Escape close
 * it). A message is sent without leaving the page: POST /_kit/agent/send
 * answers JSON with the person's message drawn by the server and the URL of
 * its stream. The stream (Server-Sent Events) shows the answer as it is
 * written (`text`, `rewind` when the model takes words back) and the steps
 * (`step`); a delegate's work sends nothing, so "writing" stays as long as
 * it takes. Then comes the answer the job kept,
 * made safe on the server (`done`). Without a stream it polls the message
 * every 5 seconds (UX F3), and stops once it is answered.
 *
 * Text from the agent is only ever put in as text (textContent); HTML comes
 * only from the app's own server, which escapes it. The open conversation
 * and whether the window was open are kept for the tab (sessionStorage), so
 * a page that reloads itself (a job's page) keeps the window as it was.
 * Without JavaScript every form posts and /_kit/agent shows the window as a
 * page.
 */
(function () {
  "use strict";

  var POLL = 5000;
  var KEY_OPEN = "np-agent-open";
  var KEY_CONVERSATION = "np-agent-conversation";
  var KEY_DRAFT = "np-agent-draft";
  // The chips gathered so far (2026-12-22): they stay while a person goes
  // from page to page to gather more, until the message is sent.
  var KEY_CHIPS = "np-agent-chips";

  var win = document.querySelector("[data-np-agent]");
  if (!win || !window.fetch) { return; }
  var isPage = !win.hasAttribute("popover");
  var msgs = win.querySelector("[data-np-agent-msgs]");
  var welcome = win.querySelector("[data-np-agent-welcome]");
  var history = win.querySelector("#np-agent-history");
  var historyList = win.querySelector("[data-np-agent-history-list]");
  var historyButton = win.querySelector("[data-np-agent-history]");
  var composer = win.querySelector("[data-np-agent-composer]");
  var input = win.querySelector("[data-np-agent-input]");
  var conversationField = win.querySelector("[data-np-agent-conversation]");
  var errorLine = win.querySelector("[data-np-agent-error]");
  var chat = win.querySelector(".np-agent-chat");
  var following = {};
  // Bumped by every new conversation and every message: a conversation that
  // loads later than either is not drawn over them.
  var generation = 0;

  function store(key, value) {
    try {
      if (value === null) { sessionStorage.removeItem(key); } else { sessionStorage.setItem(key, value); }
    } catch (e) { /* private mode: nothing kept */ }
  }
  function stored(key) {
    try { return sessionStorage.getItem(key); } catch (e) { return null; }
  }

  // Server HTML (escaped by the app's templates) into a list.
  function fragment(html) {
    var t = document.createElement("template");
    t.innerHTML = html;
    return t.content;
  }
  function scrollDown() { if (chat) { chat.scrollTop = chat.scrollHeight; } }
  function showError(text) {
    if (!errorLine) { return; }
    errorLine.textContent = text || "";
    errorLine.hidden = !text;
  }
  function setConversation(id) {
    if (conversationField) { conversationField.value = id || ""; }
    if (!isPage) { store(KEY_CONVERSATION, id || null); }
  }
  function showChat(hasMessages) {
    if (welcome) { welcome.hidden = !!hasMessages; }
  }

  // --- what the next message is about (2026-12-21; several, 2026-12-22) ----------
  // One chip per item: from an ask button (a new conversation about it), an
  // "Add to …" button (one more, add_button) or a file given in the window
  // (agent_attach). Each carries its "about"; the card it came from stays
  // marked while the window is open.
  var chipList = win.querySelector("[data-np-agent-chips]");
  var chipTemplate = win.querySelector("[data-np-agent-chip-template]");
  function chips() { return chipList ? Array.prototype.slice.call(chipList.children) : []; }
  function syncChips() {
    if (chipList) { chipList.hidden = chips().length === 0; }
    if (!isPage) {
      var kept = chips().filter(function (li) { return !li.hasAttribute("data-pending"); }).map(function (li) {
        var pic = li.querySelector("img");
        return {
          about: li.querySelector("[name=about]").value,
          subject: li.querySelector("strong").textContent,
          picture: pic && !pic.hidden ? pic.getAttribute("src") : null
        };
      }).filter(function (c) { return c.about; });
      store(KEY_CHIPS, kept.length ? JSON.stringify(kept) : null);
    }
    var waiting = chips().some(function (li) { return li.hasAttribute("data-pending"); });
    var sendButton = composer && composer.querySelector(".np-agent-send");
    if (sendButton) { sendButton.disabled = waiting; }
  }
  function unmarkChip(li) {
    if (li && li._source) { li._source.classList.remove("np-agent-source"); li._source = null; }
  }
  function unmarkAll() { chips().forEach(unmarkChip); }
  function addChip(about, subject, picture, origin, note) {
    if (!chipList || !chipTemplate) { return null; }
    var same = about && chips().filter(function (li) { return li.querySelector("[name=about]").value === about; })[0];
    if (same) { return same; }
    var li = chipTemplate.content.firstElementChild.cloneNode(true);
    li.querySelector("[name=about]").value = about || "";
    setChip(li, subject, picture, note);
    li.querySelector("[data-np-agent-chip-clear]").addEventListener("click", function () {
      unmarkChip(li);
      li.remove();
      syncChips();
      if (input) { input.focus(); }
    });
    if (origin) {
      // The card the button is on: the nearest item of a list, else a .card.
      var card = origin.closest("li, .card, article");
      if (card) { card.classList.add("np-agent-source"); li._source = card; }
    }
    chipList.appendChild(li);
    syncChips();
    return li;
  }
  function setChip(li, subject, picture, note) {
    li.querySelector("strong").textContent = subject || "";
    li.querySelector(".np-agent-chip-note").textContent = note ? " · " + note : "";
    var pic = li.querySelector("img");
    if (picture) { pic.src = picture; pic.hidden = false; } else { pic.removeAttribute("src"); pic.hidden = true; }
  }
  function clearAbout() {
    unmarkAll();
    if (chipList) { chipList.replaceChildren(); }
    syncChips();
  }

  // The chips of the last page, back in the message (sessionStorage).
  if (!isPage) {
    try {
      (JSON.parse(stored(KEY_CHIPS) || "[]") || []).forEach(function (c) {
        if (c && c.about) { addChip(c.about, c.subject, c.picture, null); }
      });
    } catch (e) { store(KEY_CHIPS, null); }
  }

  // "Add to …" (add_button): one more chip, the conversation goes on.
  document.addEventListener("click", function (event) {
    var button = event.target.closest && event.target.closest("[data-np-agent-add]");
    if (!button || isPage) { return; }
    event.preventDefault();
    open();
    addChip(
      button.getAttribute("data-np-agent-add"),
      button.getAttribute("data-np-agent-subject"),
      button.getAttribute("data-np-agent-picture"),
      button
    );
    var label = button.querySelector("span");
    if (label && !button.dataset.npWas) {
      button.dataset.npWas = label.textContent;
      label.textContent = button.getAttribute("data-np-added") || label.textContent;
      setTimeout(function () { label.textContent = button.dataset.npWas; delete button.dataset.npWas; }, 1600);
    }
    if (input) { setTimeout(function () { input.focus(); }, 0); }
  });

  // --- files given in the window (agent_attach) ------------------------------------
  var attachUrl = win.getAttribute("data-np-attach") || "";
  var fileInput = win.querySelector("[data-np-agent-files]");
  function give(list) {
    if (!attachUrl) { return; }
    Array.prototype.slice.call(list || []).forEach(function (file) {
      var li = addChip("", file.name, null, null, (win.getAttribute("data-np-attaching") || "").replace("{name}", "").trim());
      if (!li) { return; }
      li.setAttribute("data-pending", "");
      syncChips();
      fetch(attachUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-File-Name": encodeURIComponent(file.name),
          "X-Np-Attach": "1"
        },
        body: file
      })
        .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); })
        .then(function (answer) {
          li.removeAttribute("data-pending");
          if (!answer.ok || !answer.data.about) { throw new Error(answer.data.error || ""); }
          var same = chips().filter(function (other) {
            return other !== li && other.querySelector("[name=about]").value === answer.data.about;
          })[0];
          if (same) { li.remove(); syncChips(); return; }
          li.querySelector("[name=about]").value = answer.data.about;
          setChip(li, answer.data.title || file.name, answer.data.picture || null,
            answer.data.existing ? win.getAttribute("data-np-already") : "");
          syncChips();
        })
        .catch(function (e) {
          li.remove();
          syncChips();
          showError(file.name + ": " + (e.message || win.getAttribute("data-np-attach-failed") || ""));
        });
    });
  }
  if (fileInput) {
    fileInput.addEventListener("change", function () { give(fileInput.files); fileInput.value = ""; open(); });
  }
  if (attachUrl) {
    var depth = 0;
    var hasFiles = function (event) {
      return event.dataTransfer && Array.prototype.indexOf.call(event.dataTransfer.types || [], "Files") >= 0;
    };
    win.addEventListener("dragenter", function (event) {
      if (!hasFiles(event)) { return; }
      depth++;
      win.classList.add("np-agent-dropping");
    });
    win.addEventListener("dragleave", function () {
      depth = Math.max(0, depth - 1);
      if (!depth) { win.classList.remove("np-agent-dropping"); }
    });
    win.addEventListener("dragover", function (event) { if (hasFiles(event)) { event.preventDefault(); } });
    win.addEventListener("drop", function (event) {
      if (!hasFiles(event)) { return; }
      event.preventDefault();
      event.stopPropagation();  // the page's own drop (an app's upload) does not take it too
      depth = 0;
      win.classList.remove("np-agent-dropping");
      give(event.dataTransfer.files);
    });
    if (input) {
      input.addEventListener("paste", function (event) {
        var files = event.clipboardData && event.clipboardData.files;
        if (files && files.length) { event.preventDefault(); give(files); }
      });
    }
  }

  // --- what the agent does in this app (2026-12-22) ---------------------------------
  // The status line under the name opens the activity; while the window is
  // open both are asked again every 15 s (GET /_kit/agent/now), and the
  // launcher's number follows what waits for you.
  var NOW_URL = "/_kit/agent/now";
  var NOW_EVERY = 15000;
  function since(root) {
    (root || win).querySelectorAll("time[data-np-since]").forEach(function (t) {
      var at = Date.parse(t.getAttribute("datetime"));
      if (isNaN(at)) { return; }
      var minutes = Math.max(0, Math.round((Date.now() - at) / 60000));
      var text = minutes < 1 ? win.getAttribute("data-np-for-now")
        : minutes < 60 ? (win.getAttribute("data-np-for-min") || "{n}").replace("{n}", String(minutes))
        : (win.getAttribute("data-np-for-hours") || "{h}:{m}").replace("{h}", String(Math.floor(minutes / 60))).replace("{m}", String(minutes % 60));
      if (text) { t.textContent = text; }
    });
  }
  function activity() { return win.querySelector("[data-np-agent-activity]"); }
  function toggleActivity(show) {
    var panel = activity();
    var button = win.querySelector("[data-np-agent-activity-toggle]");
    if (!panel || !button) { return; }
    var open_ = show === undefined ? panel.hidden : show;
    panel.hidden = !open_;
    button.setAttribute("aria-expanded", open_ ? "true" : "false");
    if (open_) { since(panel); }
  }
  win.addEventListener("click", function (event) {
    if (event.target.closest("[data-np-agent-activity-toggle]")) {
      toggleActivity();
      return;
    }
    // A click anywhere else in the window closes it (not a link of its own).
    var panel = activity();
    if (panel && !panel.hidden && !event.target.closest("[data-np-agent-activity]")) { toggleActivity(false); }
  });
  win.addEventListener("keydown", function (event) {
    var panel = activity();
    if (event.key === "Escape" && panel && !panel.hidden) {
      toggleActivity(false);
      var button = win.querySelector("[data-np-agent-activity-toggle]");
      if (button) { button.focus(); }
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
  var count = document.querySelector("[data-np-agent-count]");
  function refreshNow() {
    if (isPage || document.hidden || !isOpen()) { return; }
    fetch(NOW_URL, { credentials: "same-origin", headers: { Accept: "text/html" } })
      .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.text(); })
      .then(function (html) {
        var fresh = fragment(html).querySelector("[data-np-agent-now]");
        if (!fresh) { return; }
        var wasOpen = activity() && !activity().hidden;
        var oldStatus = win.querySelector(".np-agent-title .np-agent-status");
        var newStatus = fresh.querySelector(".np-agent-status");
        if (oldStatus && newStatus) { oldStatus.replaceWith(newStatus); }
        else if (!oldStatus && newStatus) { win.querySelector(".np-agent-title").appendChild(newStatus); }
        else if (oldStatus && !newStatus) { oldStatus.remove(); }
        var oldPanel = activity();
        var newPanel = fresh.querySelector("[data-np-agent-activity]");
        if (oldPanel && newPanel) { oldPanel.replaceWith(newPanel); }
        if (wasOpen) { toggleActivity(true); }
        var waits = Number(fresh.getAttribute("data-np-waits") || 0);
        if (count) { count.textContent = String(waits); count.hidden = waits === 0; }
      })
      .catch(function () { /* the next round asks again */ });
  }
  setInterval(refreshNow, NOW_EVERY);
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { refreshNow(); } });
  since(win);

  // --- open and close ------------------------------------------------------------
  function isOpen() { return isPage || win.matches(":popover-open"); }
  function open() {
    if (!isOpen() && win.showPopover) { try { win.showPopover(); } catch (e) { /* open */ } }
  }
  if (!isPage) {
    win.addEventListener("toggle", function (event) {
      var nowOpen = event.newState === "open";
      store(KEY_OPEN, nowOpen ? "1" : null);
      if (!nowOpen) { unmarkAll(); }
      if (nowOpen) {
        load();
        refreshNow();
        if (input) { setTimeout(function () { input.focus(); }, 0); }
      }
    });
    win.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !event.defaultPrevented) {
        if (menu && menu.open) { closeMenu(); }
        else if (history && !history.hidden) { toggleHistory(false); } else { win.hidePopover(); }
        event.preventDefault();
      }
    });
  }

  // --- a conversation ------------------------------------------------------------
  var loaded = false;
  function load() {
    if (loaded || isPage) { return; }
    loaded = true;
    var id = stored(KEY_CONVERSATION);
    if (id) { openConversation(id); }
  }
  function openConversation(id) {
    var mine = ++generation;
    fetch("/_kit/agent/c/" + encodeURIComponent(id), { credentials: "same-origin", headers: { Accept: "text/html" } })
      .then(function (r) {
        if (!r.ok) { throw new Error(String(r.status)); }
        return r.text();
      })
      .then(function (html) {
        if (mine !== generation) { return; }
        msgs.replaceChildren(fragment(html));
        setConversation(id);
        showChat(msgs.children.length > 0);
        follow(msgs);
        scrollDown();
      })
      .catch(function () { setConversation(null); });
  }
  function fresh() {
    generation++;
    clearAbout();
    Object.keys(following).forEach(function (k) { following[k].stop(); });
    following = {};
    msgs.replaceChildren();
    setConversation(null);
    showChat(false);
    showError("");
    if (input) { input.focus(); }
  }
  var newButton = win.querySelector("[data-np-agent-new]");
  if (newButton) { newButton.addEventListener("click", function () { toggleHistory(false); fresh(); }); }

  // --- the history -----------------------------------------------------------------
  var menu = win.querySelector(".np-agent-menu");
  function closeMenu() { if (menu) { menu.open = false; } }
  function toggleHistory(show) {
    if (!history || isPage) { return; }
    closeMenu();
    history.hidden = !show;
    if (!show) { return; }
    fetch("/_kit/agent/conversations", { credentials: "same-origin", headers: { Accept: "text/html" } })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) {
        if (html === null) { return; }
        historyList.replaceChildren(fragment(html));
        var current = conversationField ? conversationField.value : "";
        historyList.querySelectorAll("[data-np-conversation]").forEach(function (a) {
          if (a.getAttribute("data-np-conversation") === current) { a.setAttribute("aria-current", "true"); }
        });
        var first = historyList.querySelector("a");
        if (first) { first.focus(); }
      });
  }
  if (historyButton) {
    historyButton.addEventListener("click", function () { toggleHistory(true); });
  }
  var historyClose = win.querySelector("[data-np-agent-history-close]");
  if (historyClose) { historyClose.addEventListener("click", function () { toggleHistory(false); }); }
  // The ⋯ menu closes with a press anywhere else, and with Escape.
  document.addEventListener("pointerdown", function (event) {
    if (menu && menu.open && !menu.contains(event.target)) { closeMenu(); }
  });
  if (historyList && !isPage) {
    historyList.addEventListener("click", function (event) {
      var a = event.target.closest("[data-np-conversation]");
      if (!a) { return; }
      event.preventDefault();
      toggleHistory(false);
      openConversation(a.getAttribute("data-np-conversation"));
    });
  }

  // --- following an answer ---------------------------------------------------------
  function replaceAnswer(li, html) {
    var next = fragment(html);
    var answer = next.querySelector("[data-np-answer]");
    if (answer) { li.replaceWith(answer); follow(answer.parentNode); }
    scrollDown();
  }
  function poll(li, id) {
    var url = li.getAttribute("data-np-poll");
    var timer = setInterval(function () {
      if (document.hidden) { return; }
      fetch(url, { credentials: "same-origin", headers: { Accept: "text/html" } })
        .then(function (r) {
          if (!r.ok) { return null; }
          var state = r.headers.get("X-NP-State");
          return r.text().then(function (html) { return state === "pending" ? null : html; });
        })
        .then(function (html) {
          if (html === null) { return; }
          clearInterval(timer);
          delete following[id];
          replaceAnswer(li, html);
        })
        .catch(function () { /* offline for a moment: the next turn tries again */ });
    }, POLL);
    following[id] = { stop: function () { clearInterval(timer); } };
  }
  // A step's row as the server draws it: the state's icon and the tool's name.
  var ICONS = win.getAttribute("data-np-icons") || "/_kit/agent-icons.svg";
  var STEP_ICON = { running: "loader-circle", done: "check", failed: "circle-alert" };
  var SVG = "http://www.w3.org/2000/svg";
  function stepRow(id) {
    var row = document.createElement("li");
    row.className = "np-agent-step";
    row.setAttribute("data-np-step", id);
    var box = document.createElement("span");
    box.className = "np-agent-step-icon";
    var svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("class", "np-agent-icon");
    svg.setAttribute("aria-hidden", "true");
    svg.appendChild(document.createElementNS(SVG, "use"));
    box.appendChild(svg);
    var name = document.createElement("span");
    name.className = "np-agent-step-name";
    row.append(box, name);
    return row;
  }
  function stream(li, id) {
    var url = li.getAttribute("data-np-events");
    if (!window.EventSource || !url) { poll(li, id); return; }
    var text = li.querySelector("[data-np-agent-text]");
    var steps = li.querySelector("[data-np-agent-steps]");
    var typing = li.querySelector("[data-np-agent-typing]");
    var source = new EventSource(url);
    var ended = false;
    following[id] = { stop: function () { ended = true; source.close(); } };
    source.addEventListener("text", function (event) {
      var data = JSON.parse(event.data);
      if (text && typeof data.delta === "string") {
        text.appendChild(document.createTextNode(data.delta));
        scrollDown();
      }
    });
    // The model took words back: the text so far is cut to `length`
    // characters (code points, as the server counts them).
    source.addEventListener("rewind", function (event) {
      var data = JSON.parse(event.data);
      if (text && typeof data.length === "number") {
        text.textContent = Array.from(text.textContent).slice(0, data.length).join("");
      }
    });
    source.addEventListener("step", function (event) {
      var data = JSON.parse(event.data);
      if (!steps) { return; }
      var row = null;
      steps.querySelectorAll("[data-np-step]").forEach(function (r) {
        if (r.getAttribute("data-np-step") === data.id) { row = r; }
      });
      if (!row) {
        row = stepRow(data.id);
        steps.appendChild(row);
      }
      row.setAttribute("data-np-state", data.state);
      row.querySelector("use").setAttribute("href", ICONS + "#" + STEP_ICON[data.state]);
      if (data.name) { row.querySelector(".np-agent-step-name").textContent = data.name; }
      steps.hidden = false;
      var working = win.getAttribute("data-np-working");
      var line = typing && typing.querySelector(".np-agent-shimmer");
      if (line && working) { line.textContent = working; }
      scrollDown();
    });
    source.addEventListener("done", function (event) {
      ended = true;
      source.close();
      delete following[id];
      replaceAnswer(li, JSON.parse(event.data).html);
    });
    source.addEventListener("wait", function () {
      ended = true;
      source.close();
      poll(li, id);
    });
    source.onerror = function () {
      if (ended) { return; }
      // The stream dropped: the job keeps the answer; ask for it every 5 s.
      ended = true;
      source.close();
      poll(li, id);
    };
  }
  function follow(root) {
    root.querySelectorAll("[data-np-pending]").forEach(function (li) {
      var id = li.getAttribute("data-np-answer");
      if (following[id]) { return; }
      stream(li, id);
    });
  }

  // --- sending ---------------------------------------------------------------------
  function restore(form) {
    delete form.dataset.npSending;
    form.querySelectorAll("button").forEach(function (b) { b.disabled = false; });
  }
  function send(form) {
    var body = new URLSearchParams(new FormData(form));
    var startsFresh = form.hasAttribute("data-np-agent-fresh");
    generation++;
    if (startsFresh) {
      body.delete("conversation");
      loaded = true;  // no earlier conversation loads over this one
      fresh();
    }
    if (!form.closest("[data-np-agent]")) {
      // A button on the page (ask_button, ask_form): the window opens with it.
      open();
      if (!startsFresh && conversationField && conversationField.value) { body.set("conversation", conversationField.value); }
    } else if (!form.hasAttribute("data-np-agent-composer") && conversationField && conversationField.value && !form.querySelector("[name=message]")) {
      body.set("conversation", conversationField.value);
    }
    form.dataset.npSending = "1";
    form.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
    showError("");
    return fetch(form.getAttribute("action"), {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
      body: body.toString()
    })
      .then(function (r) { return r.json().then(function (data) { return { ok: r.ok, data: data }; }); })
      .then(function (answer) {
        restore(form);
        if (!answer.ok) { showError(answer.data.text || ""); return; }
        var data = answer.data;
        var replied = form.closest(".np-agent-question");
        if (replied) { replied.replaceWith(document.createTextNode("")); }
        setConversation(data.conversation);
        msgs.appendChild(fragment(data.html));
        showChat(true);
        follow(msgs);
        scrollDown();
        if (form.hasAttribute("data-np-agent-composer") && input) {
          input.value = "";
          store(KEY_DRAFT, null);
          // The chips went with the message; the cards are no longer marked.
          clearAbout();
        }
      })
      .catch(function () {
        restore(form);
        form.removeAttribute("data-np-agent-send");
        form.submit();  // the server answers with a page (no script needed)
      });
  }
  // ask_button(send=False): a new conversation about the button's item, its
  // words in the composer for the person to finish and send.
  function prefill(form) {
    var text = form.querySelector("[name=text]");
    var about = form.querySelector("[name=about]");
    toggleHistory(false);
    loaded = true;  // no earlier conversation loads over this one
    fresh();
    open();
    if (about && about.value) {
      addChip(about.value, form.getAttribute("data-np-agent-subject") || about.value,
        form.getAttribute("data-np-agent-picture"), form);
    }
    if (input) {
      input.value = text ? text.value : "";
      setTimeout(function () {
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      }, 0);
    }
  }
  // In the capture phase, before /_kit/forms.js turns the button busy for a
  // page load that does not come.
  window.addEventListener("submit", function (event) {
    var form = event.target;
    if (form.hasAttribute && form.hasAttribute("data-np-agent-prefill") && !isPage) {
      event.preventDefault();
      event.stopPropagation();
      prefill(form);
      return;
    }
    if (!form.hasAttribute || !form.hasAttribute("data-np-agent-send")) { return; }
    if (isPage && form.closest("[data-np-agent]") === null) { return; }
    event.preventDefault();
    event.stopPropagation();
    if (form.dataset.npSending) { return; }
    send(form);
  }, true);
  // A cancel inside the window: the answer's line says so, from the server.
  msgs.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form.hasAttribute("data-np-agent-cancel")) { return; }
    event.preventDefault();
    var li = form.closest("[data-np-answer]");
    fetch(form.getAttribute("action"), {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/json", "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams(new FormData(form)).toString()
    }).then(function () {
      var id = li.getAttribute("data-np-answer");
      if (following[id]) { following[id].stop(); delete following[id]; }
      poll(li, id);
    });
  }, true);

  // --- the composer ------------------------------------------------------------------
  if (input) {
    var draft = stored(KEY_DRAFT);
    if (draft && !isPage) { input.value = draft; }
    input.addEventListener("input", function () { store(KEY_DRAFT, input.value || null); });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (input.value.trim() && composer.requestSubmit) { composer.requestSubmit(); }
      }
    });
  }

  // --- a living face's eyes follow the pointer (AgenticOS's useBlobGaze) ------------
  var REACH_X = 3.2, REACH_Y = 2.2, FULL_REACH_PX = 240;
  var still = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");
  var faces = document.querySelectorAll(".np-agent-alive");
  if (faces.length && !(still && still.matches)) {
    var pointer = null, frame = 0;
    var aim = function () {
      frame = 0;
      if (!pointer) { return; }
      faces.forEach(function (face) {
        var box = face.getBoundingClientRect();
        if (!box.width) { return; }
        var dx = pointer.x - (box.left + box.width / 2);
        var dy = pointer.y - (box.top + box.height / 2);
        var distance = Math.hypot(dx, dy);
        var scale = distance === 0 ? 0 : Math.min(1, distance / FULL_REACH_PX) / distance;
        face.style.setProperty("--kit-ao-gaze-x", (dx * scale * REACH_X).toFixed(2));
        face.style.setProperty("--kit-ao-gaze-y", (dy * scale * REACH_Y).toFixed(2));
      });
    };
    window.addEventListener("pointermove", function (event) {
      pointer = { x: event.clientX, y: event.clientY };
      if (!frame) { frame = window.requestAnimationFrame(aim); }
    }, { passive: true });
    document.documentElement.addEventListener("pointerleave", function () {
      pointer = null;
      faces.forEach(function (face) {
        face.style.setProperty("--kit-ao-gaze-x", "0");
        face.style.setProperty("--kit-ao-gaze-y", "0");
      });
    });
  }

  // --- at the start --------------------------------------------------------------------
  if (isPage) {
    follow(msgs);
    scrollDown();
  } else if (stored(KEY_OPEN) === "1") {
    open();
  }
})();
