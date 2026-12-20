/* The kit's form behaviour for every container page (infra plan 042,
 * contract/UX.md F1, F4). base.html loads it; no framework, no dependency.
 *
 *   <form method="post" data-np-busy>            on submit the button is
 *     <button data-np-busy-label="Starting …">    disabled and shows its busy
 *                                                  word (default: <html
 *                                                  data-np-busy>); Back gives it back
 *   <select data-np-only-with="channel">         an option with data-only="x"
 *     <option data-only="linkedin">…               is offered only while the
 *                                                  field "channel" is x; the
 *                                                  element in aria-describedby
 *                                                  is shown while one is off
 *   <button data-np-copy="text">                 copies the text (or
 *   <button data-np-copy-url="/path">            the file at the path) and says
 *                                                  so in a short status line
 *   <div data-np-focus>                          gets the focus on load (the
 *                                                  error summary)
 *   <form data-np-filters>                       a list's filter bar: a new
 *                                                  choice applies at once; the
 *                                                  search on Enter (its button
 *                                                  only for readers then)
 *
 * Errors never vanish: only the "Copied" line fades; problems stay on the page.
 */
(function () {
  "use strict";

  var root = document.documentElement;
  var BUSY = root.getAttribute("data-np-busy") || "…";
  var COPIED = root.getAttribute("data-np-copied") || "✓";
  var COPY_FAILED = root.getAttribute("data-np-copy-failed") || "×";

  // F1: the click answers at once, and a second click sends nothing.
  document.querySelectorAll("form[data-np-busy]").forEach(function (form) {
    var buttons = form.querySelectorAll("button[type=submit], button:not([type])");
    // The button's own nodes (an agent's face, an icon), not only its text:
    // pageshow runs on every load and must give back exactly what was there.
    var labels = Array.prototype.map.call(buttons, function (b) {
      return Array.prototype.map.call(b.childNodes, function (n) { return n.cloneNode(true); });
    });
    form.addEventListener("submit", function (event) {
      if (form.dataset.npSending) { event.preventDefault(); return; }
      form.dataset.npSending = "1";
      var pressed = event.submitter || buttons[0];
      buttons.forEach(function (b) {
        b.disabled = true;
        if (b === pressed) { b.textContent = b.dataset.npBusyLabel || BUSY; }
      });
      // A disabled submitter is not sent: keep its name and value.
      if (pressed && pressed.name) {
        var keep = document.createElement("input");
        keep.type = "hidden";
        keep.name = pressed.name;
        keep.value = pressed.value;
        form.appendChild(keep);
      }
    });
    window.addEventListener("pageshow", function () {
      delete form.dataset.npSending;
      buttons.forEach(function (b, i) {
        b.disabled = false;
        b.replaceChildren.apply(b, labels[i].map(function (n) { return n.cloneNode(true); }));
      });
    });
  });

  // An option only with another field's value (a constraint, not an error).
  document.querySelectorAll("select[data-np-only-with]").forEach(function (select) {
    var other = select.form && select.form.elements[select.dataset.npOnlyWith];
    var note = document.getElementById(select.getAttribute("aria-describedby") || "");
    if (!other) { return; }
    function apply() {
      var limited = false;
      Array.prototype.forEach.call(select.options, function (option) {
        var only = option.dataset.only;
        option.disabled = Boolean(only) && only !== other.value;
        if (option.disabled) {
          limited = true;
          if (option.selected) { select.value = select.options[0].value; }
        }
      });
      if (note) { note.hidden = !limited; }
    }
    other.addEventListener("change", apply);
    apply();
  });

  // Copy, with a status line screen readers hear (role="status").
  var status = null;
  var timer = null;
  function say(text) {
    if (!status) {
      status = document.createElement("p");
      status.className = "np-toast";
      status.setAttribute("role", "status");
      document.body.appendChild(status);
    }
    status.textContent = text;
    status.classList.add("on");
    clearTimeout(timer);
    timer = setTimeout(function () { status.classList.remove("on"); }, 1800);
  }
  function copy(text) {
    if (!navigator.clipboard) { say(COPY_FAILED); return; }
    navigator.clipboard.writeText(text).then(function () { say(COPIED); }, function () { say(COPY_FAILED); });
  }
  document.addEventListener("click", function (event) {
    var t = event.target.closest("[data-np-copy],[data-np-copy-url]");
    if (!t) { return; }
    if (t.hasAttribute("data-np-copy")) { copy(t.getAttribute("data-np-copy")); return; }
    fetch(t.getAttribute("data-np-copy-url"), { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.text(); })
      .then(copy, function () { say(COPY_FAILED); });
  });

  // F4: the error summary takes the focus, so it is read first.
  var focus = document.querySelector("[data-np-focus]");
  if (focus) { focus.focus(); }

  // The filter bar (ui.html filter_bar): a choice applies at once.
  document.querySelectorAll("form[data-np-filters]").forEach(function (form) {
    form.setAttribute("data-np-live", "");
    form.addEventListener("change", function (event) {
      if (event.target.matches("select")) {
        if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
      }
    });
  });
})();
