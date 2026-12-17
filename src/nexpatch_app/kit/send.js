/* The send button of a static NexPatch app (NexPatch/app-kit, infra plan 030,
 * part C). No dependencies; nexpatch-app bundle inlines it into the page.
 *
 *   <form data-np-send data-app="app_7kq2m9x4tc"
 *         data-form-url="https://agents.example/forms/...">   (public pages only)
 *     <input name="firma" required> ...
 *     <button type="submit">Senden</button>
 *     <p data-np-send-status></p>
 *   </form>
 *
 * On an AgenticOS page for members, agenticos.run("Senden", {app, data})
 * starts the shared send workflow "App-Ergebnis senden" (the viewer confirms
 * AgenticOS' dialog); data is the values as JSON text, because the
 * workflow's Manual trigger declares it as a text field. The workflow finds
 * the app by the page that started the run and delivers to the app's
 * registered recipient. The page never names the recipient.
 *
 * On a public page (data-audience="public", published with form=),
 * agenticos.submit({app, data}) sends the same to the page's one declared
 * Form trigger ("App-Ergebnis senden (öffentlich)").
 *
 * window.agenticos is the page bridge AgenticOS puts into every page;
 * window.AO (lib/agenticos-3.js) is used when a page loads it instead.
 * Where neither can send, or the bridge refuses with "unavailable" (a page
 * that cannot run actions or declares no form), and the form has
 * data-form-url, the button opens that Form trigger link with every value as
 * a query parameter of the same name, plus "app" (our fork's from_link);
 * links are limited to MAX_URL.
 *
 * Or from code: NexPatchSend.send({app, data, audience, formUrl}).
 *
 * Its words follow the page's language (lang="de" or "en", from the form's
 * closest [lang]); a form may set its own with data-np-say-<key>
 * (data-np-say-sent="Angebot gesendet."). Its own errors carry a code
 * (e.code: app_id, too_long, no_way) that the button says in those words.
 */
(function () {
  "use strict";

  var ACTION = "Senden";
  var MAX_URL = 4000;
  var WORDS = {
    de: {
      sending: "Wird gesendet …",
      sent: "Gesendet.",
      open_window: "Bitte im neuen Fenster auf Senden drücken.",
      failed: "Senden hat nicht geklappt. Bitte versuchen Sie es noch einmal.",
      app_id: "Diese Seite kann nicht senden: ihr fehlt die App-Kennung. Bitte sagen Sie einem Admin Bescheid.",
      too_long: "Zu viel Text zum Senden über einen Link. Bitte kürzen Sie die Eingaben.",
      no_way: "Senden ist auf dieser Seite nicht möglich."
    },
    en: {
      sending: "Sending …",
      sent: "Sent.",
      open_window: "Please press Send in the new window.",
      failed: "Sending did not work. Please try again.",
      app_id: "This page cannot send: it has no app id. Please tell an admin.",
      too_long: "Too much text to send through a link. Please shorten what you entered.",
      no_way: "Sending is not possible on this page."
    }
  };

  function failure(code, message) {
    var e = new Error(message);
    e.code = code;
    return e;
  }

  function wordsFor(form) {
    var holder = form.closest("[lang]") || document.documentElement;
    var lang = (holder.getAttribute("lang") || "en").slice(0, 2).toLowerCase();
    var base = WORDS[lang] || WORDS.en;
    return function (key) {
      var own = form.getAttribute("data-np-say-" + key.replace(/_/g, "-"));
      return own || base[key];
    };
  }

  function formLink(formUrl, app, data) {
    var url = new URL(formUrl, window.location.href);
    url.searchParams.set("app", app);
    Object.keys(data).forEach(function (key) {
      var value = data[key];
      if (value === undefined || value === null) return;
      url.searchParams.set(key, typeof value === "string" ? value : JSON.stringify(value));
    });
    var link = url.toString();
    if (link.length > MAX_URL) {
      throw failure("too_long", "Too much to send through a link (" + link.length + " characters).");
    }
    return link;
  }

  function send(options) {
    var app = options.app;
    var data = options.data || {};
    if (!/^app_[0-9a-hjkmnp-tv-z]{10}$/.test(app || "")) {
      return Promise.reject(failure("app_id", "The page has no valid app id."));
    }
    var bridge = window.agenticos || {};
    var ao = window.AO || {};
    var values = { app: app, data: JSON.stringify(data) };
    var sending = null;
    if (options.audience === "public") {
      if (typeof bridge.submit === "function") {
        sending = Promise.resolve(bridge.submit(values)).then(function (result) {
          return { via: "form", result: result };
        });
      }
    } else {
      var run = typeof bridge.run === "function" ? bridge.run : ao.run;
      if (typeof run === "function") {
        sending = Promise.resolve(run(ACTION, values)).then(function (result) {
          return { via: "agenticos", result: result };
        });
      }
    }
    if (sending === null) return openLink(options, app, data);
    // The bridge is on every AgenticOS page, but refuses with "unavailable"
    // where this page cannot run actions or has no form: then the link.
    return sending.catch(function (e) {
      if (options.formUrl && e && e.message === "unavailable") {
        return openLink(options, app, data);
      }
      throw e;
    });
  }

  function openLink(options, app, data) {
    if (options.formUrl) {
      try {
        var link = formLink(options.formUrl, app, data);
      } catch (e) {
        return Promise.reject(e);
      }
      window.open(link, "_blank", "noopener");
      return Promise.resolve({ via: "link", link: link });
    }
    return Promise.reject(failure("no_way", "Sending is not possible on this page."));
  }

  function formData(form) {
    var data = {};
    new FormData(form).forEach(function (value, key) {
      if (typeof value !== "string") return; // no files
      if (Object.prototype.hasOwnProperty.call(data, key)) {
        data[key] = [].concat(data[key], value);
      } else {
        data[key] = value;
      }
    });
    return data;
  }

  function wire(form) {
    var word = wordsFor(form);
    var status = form.querySelector("[data-np-send-status]");
    function say(text, isError) {
      if (!status) return;
      status.setAttribute("role", isError ? "alert" : "status");
      status.textContent = text;
      status.className = isError ? "error" : "ok";
    }
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = form.querySelector('button[type="submit"], button:not([type])');
      if (button) button.disabled = true;
      say(word("sending"), false);
      send({
        app: form.dataset.app,
        data: formData(form),
        audience: form.dataset.audience,
        formUrl: form.dataset.formUrl
      })
        .then(function (sent) {
          say(sent.via === "link" ? word("open_window") : word("sent"), false);
        })
        .catch(function (e) {
          // Our own errors in the page's words; anything else (the bridge's)
          // as the general failure, never an English technical message.
          say(e && e.code ? word(e.code) : word("failed"), true);
        })
        .then(function () {
          if (button) button.disabled = false;
        });
    });
  }

  window.NexPatchSend = { send: send, formLink: formLink };
  function start() {
    document.querySelectorAll("form[data-np-send]").forEach(wire);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
