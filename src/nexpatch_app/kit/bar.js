/* The top bar's behaviour (infra plan 064, D478, D481), the same on every page
 * that draws the shell: an app loads /_kit/bar.js, a platform page the copy
 * infra pins, /_brand/bar.js. The bar itself is always in the page's HTML
 * (D313); without this script it works, only without the search.
 *
 * - The person, on a page whose HTML is the same for everyone (home, docs:
 *   the macro's `later`): who is signed in comes from the page's own sign-in
 *   (data-np-person, oauth2-proxy's /oauth2/userinfo). Then the entries of
 *   their groups and their menu are shown. Nobody signed in, or no answer:
 *   the bar stays as it was drawn, with the logo and Home. Hiding an entry
 *   is a courtesy: every service checks the person itself.
 * - The search in the Apps menu: Ctrl K or ⌘K opens the menu there, Enter
 *   goes to the first match, the arrow keys walk through the matches. A page
 *   with a search of its own keeps the keys (data-np-own-search).
 * - The menus close with a press anywhere else and with Escape.
 */
(function () {
  "use strict";

  var bar = document.querySelector(".np-bar");
  if (!bar || bar.hasAttribute("data-np-ready")) return;
  bar.setAttribute("data-np-ready", "");
  var apps = bar.querySelector(".np-apps");
  var find = bar.querySelector(".np-apps-find");

  function all(selector, from) {
    return Array.prototype.slice.call((from || bar).querySelectorAll(selector));
  }

  // ── The person, where the page's HTML is the same for everyone ──────────
  function showEntries(groups) {
    all("li[data-np-groups]").forEach(function (li) {
      var needed = li.getAttribute("data-np-groups").split(" ").filter(Boolean);
      li.hidden = needed.length > 0 && !needed.some(function (g) { return groups.indexOf(g) !== -1; });
    });
    if (!apps) return;
    var any = false;
    all(".np-apps-section", apps).forEach(function (section) {
      section.hidden = !all("li", section).some(function (li) { return !li.hidden; });
      any = any || !section.hidden;
    });
    apps.hidden = !any;
    apps.removeAttribute("data-np-later"); // pins.js waits for this
  }

  function showPerson(person) {
    var menu = bar.querySelector(".np-menu[data-np-later]");
    if (!menu) return;
    var user = person.preferredUsername || (person.email || "").split("@")[0] || person.user || "";
    // "anna.berg" → "Anna Berg", "AB"
    var parts = user.split(/[._-]+/).filter(Boolean).map(function (part) {
      return part.charAt(0).toUpperCase() + part.slice(1);
    });
    var name = parts.join(" ") || person.email || "";
    var face = menu.querySelector("summary");
    face.textContent = parts.map(function (part) { return part.charAt(0); }).join("").slice(0, 2) || "?";
    face.title = name;
    menu.querySelector(".np-menu-who strong").textContent = name;
    var email = menu.querySelector(".np-menu-who span");
    if (email && person.email && person.email !== name) email.textContent = person.email;
    else if (email) email.remove();
    menu.removeAttribute("data-np-later");
    menu.hidden = false;
  }

  var address = bar.getAttribute("data-np-person");
  if (address) {
    fetch(address, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error(String(response.status));
        return response.json();
      })
      .then(function (person) {
        showPerson(person);
        showEntries(Array.isArray(person.groups) ? person.groups : []);
      })
      .catch(function () { /* not signed in here, or no answer: as drawn */ });
  }

  // ── The search in the Apps menu ─────────────────────────────────────────
  function plain(text) {
    return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  }

  function matches() {
    return all(".np-apps-section:not([hidden]):not([data-np-off]) li:not([hidden]):not([data-np-off]) > a", apps);
  }

  function search() {
    var wanted = plain(find.value).split(/\s+/).filter(Boolean);
    all(".np-apps-section", apps).forEach(function (section) {
      var head = plain(section.querySelector(".np-apps-head").textContent);
      var left = 0;
      all("li", section).forEach(function (li) {
        var link = li.querySelector("a");
        var text = plain(link.textContent + " " + (link.title || "")) + " " + head;
        var found = wanted.every(function (word) { return text.indexOf(word) !== -1; });
        li.toggleAttribute("data-np-off", !found);
        if (found && !li.hidden) left += 1;
      });
      section.toggleAttribute("data-np-off", left === 0);
    });
    apps.querySelector(".np-apps-none").hidden = matches().length > 0;
  }

  function closeAll(except) {
    all("details[open]").forEach(function (menu) {
      if (!except || !menu.contains(except)) menu.removeAttribute("open");
    });
  }

  if (apps && find) {
    apps.querySelector(".np-apps-search").hidden = false;
    find.addEventListener("input", search);
    apps.addEventListener("toggle", function () {
      // A menu opens whole, and a press on it lands in the search; not on a
      // touch screen, where the keyboard would cover the entries.
      if (!apps.open) { find.value = ""; search(); return; }
      if (window.matchMedia("(hover: hover)").matches) find.focus();
    });
    apps.addEventListener("keydown", function (event) {
      var links = matches();
      var at = links.indexOf(document.activeElement);
      if (event.key === "Enter" && event.target === find && !event.isComposing) {
        event.preventDefault();
        if (links.length && find.value.trim()) links[0].click();
      } else if (event.key === "ArrowDown" && links.length) {
        event.preventDefault();
        links[Math.min(at + 1, links.length - 1)].focus();
      } else if (event.key === "ArrowUp" && at !== -1) {
        event.preventDefault();
        (at === 0 ? find : links[at - 1]).focus();
      }
    });
    if (!bar.hasAttribute("data-np-own-search")) {
      document.addEventListener("keydown", function (event) {
        if (event.key.toLowerCase() !== "k" || !(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey) return;
        if (event.defaultPrevented || apps.hidden) return;
        event.preventDefault();
        closeAll(apps);
        // Opened anew it is whole (the toggle event of a quick close comes late).
        if (!apps.open) { find.value = ""; search(); }
        apps.open = true;
        find.focus();
        find.select();
      });
    }
  }

  // ── Closing ─────────────────────────────────────────────────────────────
  document.addEventListener("click", function (event) { closeAll(event.target); });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    var open = bar.querySelector("details[open]");
    if (!open) return;
    event.preventDefault(); // the agent's window stays as it is
    open.removeAttribute("open");
    open.querySelector("summary").focus();
  }, true); // before the page's own Escape
})();
