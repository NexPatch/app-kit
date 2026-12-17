/* The platform's top bar and footer on a page the kit does not render: a
 * front end such as the React app at /ui/ (infra plan 042 step 8, UX rule
 * L5: one navigation, the same in every app).
 *
 *   <link rel="stylesheet" href="/_brand/tokens.css">
 *   <link rel="stylesheet" href="/_brand/fonts.css">
 *   <link rel="stylesheet" href="/_kit/shell.css">
 *   <link rel="stylesheet" href="/_kit/app.css">
 *   <script src="/_kit/shell.js" defer></script>
 *
 * It asks the app for GET /_kit/shell (the same markup as the kit's
 * nexpatch/base.html, for the signed-in person, in the installation's
 * language) and puts the top bar first and the footer last in <body>. The
 * markup comes from the app itself, rendered and escaped by the kit; the
 * menus are <details>, so nothing else runs. Without an answer the page
 * stays as it is.
 */
(function () {
  "use strict";

  function nodes(html) {
    var t = document.createElement("template");
    t.innerHTML = html;
    return t.content;
  }

  function place(shell) {
    var root = document.documentElement;
    if (shell.lang) root.lang = shell.lang;
    if (shell.skin && !root.dataset.skin) {
      root.dataset.skin = shell.skin;
      var link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = "/_brand/skins/" + encodeURIComponent(shell.skin) + ".css";
      document.head.appendChild(link);
    }
    if (!document.querySelector("header.np-bar")) document.body.prepend(nodes(shell.header));
    if (!document.querySelector("footer.np-foot")) document.body.append(nodes(shell.footer));
  }

  fetch("/_kit/shell", { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (shell) {
      if (!shell) return;
      if (document.body) place(shell);
      else document.addEventListener("DOMContentLoaded", function () { place(shell); });
    })
    .catch(function () { /* no shell: the page still works */ });
})();
