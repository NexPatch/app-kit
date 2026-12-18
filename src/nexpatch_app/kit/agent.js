/* The agent panel (nexpatch/agent.html, infra plan 051, D368).
 *
 * After a question (the 303 lands on #np-agent-thread) a panel that is a
 * bar on this page opens over it, so the person sees their question wait.
 * While a question waits for its answer, the thread reloads itself every 5
 * seconds (UX F3: never more often) from GET /_kit/agent/thread, and stops
 * once nothing waits. The rest of the page stays as it is, so nothing typed
 * is lost. Without JavaScript the panel opens with its bar, and a reload
 * shows the answer.
 */
(function () {
  "use strict";

  var EVERY = 5000;
  var panel = document.querySelector("[data-np-agent]");
  var thread = panel && panel.querySelector("[data-np-agent-thread]");
  var url = panel && panel.getAttribute("data-np-agent-thread-url");
  if (!thread || !url) { return; }

  var sheet = panel.closest("[popover]");
  if (location.hash === "#np-agent-thread" && sheet && sheet.showPopover &&
      getComputedStyle(sheet).display === "none") {
    try { sheet.showPopover(); } catch (e) { /* already open, or no popover */ }
  }

  function waiting() { return thread.querySelector("[data-np-pending]") !== null; }
  if (!waiting() || !window.fetch) { return; }

  var timer = setInterval(function () {
    if (document.hidden) { return; }
    fetch(url, { credentials: "same-origin", headers: { Accept: "text/html" } })
      .then(function (answer) { return answer.ok ? answer.text() : null; })
      .then(function (html) {
        // A cancel being sent keeps its button until the page answers.
        if (html === null || thread.querySelector("form[data-np-sending]")) { return; }
        thread.innerHTML = html;
        if (!waiting()) { clearInterval(timer); }
      })
      .catch(function () { /* offline for a moment: the next turn tries again */ });
  }, EVERY);
})();
