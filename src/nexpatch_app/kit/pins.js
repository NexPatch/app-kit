/* Pinned apps on the top bar (shell_version 2, 2026-12-20), the same on home
 * (/_brand/pins.js) and in every app (/_kit/pins.js).
 *
 * The bar is drawn with the installation's pins (the Apps menu's entries
 * with pinned: true) and a pin button per entry that posts to the
 * installation's pins address (apphost's /_me/pins, synced per person):
 * without a script that works and returns to the page.
 *
 * With this script the bar shows the person's own pins at once (the last
 * ones this browser saw, kept for the address), then the ones the pins
 * address answers; a pin button changes them without a reload. A failure
 * leaves the bar as it was drawn. The app you are in is marked on the bar,
 * not repeated as its label, when it is pinned.
 */
(function () {
  "use strict";

  var bar = document.querySelector(".np-bar[data-np-pins-url]");
  if (!bar) return;
  var url = bar.getAttribute("data-np-pins-url");
  var current = bar.getAttribute("data-np-current") || "";
  var list = bar.querySelector(".np-pins");
  var label = bar.querySelector(".np-nav .np-app");
  var KEY = "np-pins:" + url;

  function entries() {
    // The Apps menu's entries the person may open, by pin key.
    var found = {};
    bar.querySelectorAll(".np-apps li[data-np-pin]").forEach(function (li) {
      var link = li.querySelector("a");
      if (!link || li.hidden) return;
      found[li.getAttribute("data-np-pin")] = { href: link.getAttribute("href"), title: link.textContent };
    });
    return found;
  }

  function show(pins) {
    if (!Array.isArray(pins) || !list) return;
    var known = entries();
    var shown = pins.filter(function (key) { return known[key]; });
    var items = shown.map(function (key) {
      var li = document.createElement("li");
      li.setAttribute("data-np-pin", key);
      var a = document.createElement("a");
      a.href = known[key].href;
      a.textContent = known[key].title;
      if (key === current) a.setAttribute("aria-current", "page");
      li.appendChild(a);
      return li;
    });
    list.replaceChildren.apply(list, items);
    list.hidden = items.length === 0;
    if (label) label.hidden = shown.indexOf(current) !== -1;
    bar.querySelectorAll(".np-apps li[data-np-pin]").forEach(function (li) {
      var on = pins.indexOf(li.getAttribute("data-np-pin")) !== -1;
      var button = li.querySelector(".np-pin");
      var value = li.querySelector('.np-pin-form input[name="pinned"]');
      if (!button || !value) return;
      button.setAttribute("aria-pressed", on ? "true" : "false");
      var word = button.getAttribute(on ? "data-np-pin-on" : "data-np-pin-off");
      button.title = word;
      button.setAttribute("aria-label", word + ": " + li.querySelector("a").textContent);
      value.value = on ? "0" : "1";
    });
  }

  function keep(pins) {
    try { localStorage.setItem(KEY, JSON.stringify(pins)); } catch (e) { /* private mode */ }
  }

  function answer(response) {
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  }

  function saved() {
    try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { return null; }
  }

  // The menu's entries of the person's groups are known only after home's
  // own script ran (later); the shell's apps have them at once.
  function start() {
    var last = saved();
    if (last) show(last);
    fetch(url, { credentials: "include", headers: { Accept: "application/json" } })
      .then(answer)
      .then(function (data) { show(data.pins); keep(data.pins); })
      .catch(function () { /* not signed in there yet, or down: as drawn */ });
  }

  bar.addEventListener("submit", function (event) {
    var form = event.target.closest(".np-pin-form");
    if (!form) return;
    event.preventDefault();
    var app = form.querySelector('input[name="app"]').value;
    var on = form.querySelector('input[name="pinned"]').value === "1";
    fetch(url, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ app: app, pinned: on }),
    })
      .then(answer)
      .then(function (data) { show(data.pins); keep(data.pins); })
      .catch(function () { form.submit(); });
  });

  if (document.querySelector(".np-apps[data-np-later]")) {
    // Home fills the menu for the person first: wait until it did.
    var watch = new MutationObserver(function () {
      if (!document.querySelector(".np-apps[data-np-later]")) { watch.disconnect(); start(); }
    });
    watch.observe(bar, { attributes: true, subtree: true, attributeFilter: ["data-np-later"] });
  } else {
    start();
  }
})();
