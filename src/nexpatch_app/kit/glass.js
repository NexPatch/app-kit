/* Liquid glass (D403): the layer above the content bends the light at its
 * rim. For each such surface an SVG filter is built to its size: a lens map
 * that is neutral in the middle and pushes at the rim, applied for red,
 * green and blue at slightly different strengths (the colour fringe of real
 * glass), as the surface's backdrop-filter. Only Chromium draws an SVG
 * filter there; elsewhere the surface keeps frosted glass with the same lit
 * rim (glass.css). Large surfaces that stay while the page scrolls get the
 * light without the bend: bending them halves the frame rate (measured 33
 * instead of 60 fps). A soft highlight follows the pointer over glass (a
 * light the person moves); it stays still with prefers-reduced-motion. With
 * prefers-reduced-transparency nothing here runs and glass.css is solid.
 *
 * Tokens only (D213): no colour here; the filter moves light, it adds none. */
(function () {
  "use strict";
  if (matchMedia("(prefers-reduced-transparency: reduce)").matches) { return; }
  var brands = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  var bends = brands.some(function (b) { return /Chromium/.test(b.brand); });
  document.documentElement.dataset.npGlass = bends ? "bend" : "frost";

  var NS = "http://www.w3.org/2000/svg";
  /* What bends, and how: the rim's width, the push, the frost in the middle. */
  var BEND = [
    [".np-bar", { edge: 14, scale: 28, blur: 2 }],
    [".np-band-panel", { edge: 18, scale: 34, blur: 3 }],
    [".np-media-glass", { edge: 10, scale: 26, blur: 3 }]
  ];
  /* Light without the bend (frosted glass with the lit rim): the agent's
   * panel, and since 2026-12-20 every sheet ("more glass"): a page's cards
   * (not one inside another: never glass on glass), the side bar and the
   * cards of a gallery. (The agent window of plan 057 looks like AgenticOS's
   * own, opaque: no glass, D410.) */
  var LIGHT = [
    ".np-agent-on > .np-agent",
    ".np-panel",
    ".card:not(.card .card)",
    ".np-side",
    ".np-gallery > li"
  ];

  var defs = document.createElementNS(NS, "svg");
  defs.setAttribute("aria-hidden", "true");
  defs.setAttribute("width", "0");
  defs.setAttribute("height", "0");
  defs.setAttribute("class", "np-glass-defs");
  document.body.appendChild(defs);
  var count = 0;

  /* A displacement value, not a colour: the filter reads the red channel as
   * the push sideways and the blue one as the push up or down (0 to 255; 128
   * pushes nothing). Nothing drawn here is ever shown. */
  function push(x, y) {
    return "#" + [x, 128, y].map(function (n) {
      return (n < 16 ? "0" : "") + n.toString(16);
    }).join("");
  }

  /* The lens: the push grows left to right and top to bottom, and is
   * neutral (128) over all but the rim, so only the edge bends. */
  function lensMap(w, h, r, edge) {
    var svg =
      '<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + " " + h + '">' +
      '<defs><linearGradient id="r" x1="100%" y1="0%" x2="0%" y2="0%"><stop offset="0%" stop-color="' + push(0, 0) + '"/><stop offset="100%" stop-color="' + push(255, 0) + '"/></linearGradient>' +
      '<linearGradient id="b" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="' + push(0, 0) + '"/><stop offset="100%" stop-color="' + push(0, 255) + '"/></linearGradient>' +
      '<filter id="s"><feGaussianBlur stdDeviation="' + (edge / 3) + '"/></filter></defs>' +
      '<rect width="' + w + '" height="' + h + '" fill="' + push(0, 0) + '"/>' +
      '<rect width="' + w + '" height="' + h + '" rx="' + r + '" fill="url(#r)"/>' +
      '<rect width="' + w + '" height="' + h + '" rx="' + r + '" fill="url(#b)" style="mix-blend-mode:difference"/>' +
      '<rect x="' + edge + '" y="' + edge + '" width="' + Math.max(w - 2 * edge, 1) + '" height="' + Math.max(h - 2 * edge, 1) +
      '" rx="' + Math.max(r - edge / 2, 0) + '" fill="' + push(128, 128) + '" filter="url(#s)"/>' +
      "</svg>";
    return "data:image/svg+xml," + encodeURIComponent(svg);
  }

  function node(name, attrs, parent) {
    var n = document.createElementNS(NS, name);
    Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
    if (parent) { parent.appendChild(n); }
    return n;
  }

  function channel(filter, scale, matrix, name) {
    node("feDisplacementMap", {
      in: "SourceGraphic", in2: "map", scale: String(scale),
      xChannelSelector: "R", yChannelSelector: "B", result: name + "-d"
    }, filter);
    node("feColorMatrix", { in: name + "-d", type: "matrix", values: matrix, result: name }, filter);
  }

  function build(el, opts) {
    var box = el.getBoundingClientRect();
    var w = Math.round(box.width), h = Math.round(box.height);
    if (w < 8 || h < 8) { return; }
    var radius = parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
    /* The lens stays at the rim: never more than a fifth of the short side. */
    var edge = Math.min(opts.edge, Math.min(w, h) / 5);
    var id = el.dataset.npGlassId || "np-glass-" + (++count);
    el.dataset.npGlassId = id;
    var old = document.getElementById(id);
    if (old) { old.remove(); }
    var f = node("filter", {
      id: id, x: "0", y: "0", width: String(w), height: String(h),
      filterUnits: "userSpaceOnUse", primitiveUnits: "userSpaceOnUse",
      "color-interpolation-filters": "sRGB"
    }, defs);
    node("feImage", {
      href: lensMap(w, h, radius, edge), x: "0", y: "0", width: String(w), height: String(h),
      result: "map", preserveAspectRatio: "none"
    }, f);
    var s = -opts.scale;
    channel(f, s, "1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0", "red");
    channel(f, s * 0.97, "0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0", "green");
    channel(f, s * 0.94, "0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0", "blue");
    node("feBlend", { in: "red", in2: "green", mode: "screen", result: "rg" }, f);
    node("feBlend", { in: "rg", in2: "blue", mode: "screen" }, f);
    var filter = "url(#" + id + ") blur(" + opts.blur + "px) saturate(1.6) brightness(1.04)";
    el.style.setProperty("-webkit-backdrop-filter", filter);
    el.style.setProperty("backdrop-filter", filter);
  }

  var watched = new Map();
  var sizes = typeof ResizeObserver === "function" ? new ResizeObserver(function (entries) {
    entries.forEach(function (e) { var o = watched.get(e.target); if (o) { build(e.target, o); } });
  }) : null;

  function take(root) {
    BEND.forEach(function (pair) {
      root.querySelectorAll(pair[0]).forEach(function (el) {
        if (watched.has(el)) { return; }
        el.classList.add("np-glass");
        watched.set(el, pair[1]);
        if (bends) { build(el, pair[1]); if (sizes) { sizes.observe(el); } }
      });
    });
    LIGHT.forEach(function (sel) {
      root.querySelectorAll(sel).forEach(function (el) { el.classList.add("np-glass", "np-glass-light"); });
    });
  }
  take(document);
  /* Parts that come later (the agent's window, a gallery that grows). */
  if (typeof MutationObserver === "function") {
    new MutationObserver(function (records) {
      records.forEach(function (r) {
        r.addedNodes.forEach(function (n) { if (n.nodeType === 1) { take(n.parentNode || document); } });
      });
    }).observe(document.body, { childList: true, subtree: true });
  }

  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.addEventListener("pointermove", function (e) {
      var el = e.target.closest && e.target.closest(".np-glass");
      if (!el) { return; }
      var r = el.getBoundingClientRect();
      el.style.setProperty("--kit-glass-x", ((e.clientX - r.left) / r.width * 100).toFixed(1) + "%");
      el.style.setProperty("--kit-glass-y", ((e.clientY - r.top) / r.height * 100).toFixed(1) + "%");
    }, { passive: true });
  }
})();
