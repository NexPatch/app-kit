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
 * On an AgenticOS page for members, AO.run("Senden", {app, data}) starts the
 * shared send workflow (the viewer confirms AgenticOS' dialog); the workflow
 * looks the app up in its registry and delivers to the app's recipient. The
 * page never names the recipient.
 *
 * Where AO.run is missing (a public link: actions are refused there), the
 * button opens the app's Form trigger link with every value as a query
 * parameter of the same name, plus "app"; the form fills its hidden fields
 * from the link, and the visitor presses Send there. Links are limited to
 * MAX_URL characters.
 *
 * Or from code: NexPatchSend.send({app, data, formUrl}) returns a promise.
 */
(function () {
  "use strict";

  var ACTION = "Senden";
  var MAX_URL = 4000;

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
      throw new Error("Too much to send through a link (" + link.length + " characters).");
    }
    return link;
  }

  function send(options) {
    var app = options.app;
    var data = options.data || {};
    if (!/^app_[0-9a-hjkmnp-tv-z]{10}$/.test(app || "")) {
      return Promise.reject(new Error("The page has no valid app id."));
    }
    var ao = window.AO;
    if (ao && typeof ao.run === "function") {
      return Promise.resolve(ao.run(ACTION, { app: app, data: data })).then(function (result) {
        return { via: "agenticos", result: result };
      });
    }
    if (options.formUrl) {
      try {
        var link = formLink(options.formUrl, app, data);
      } catch (e) {
        return Promise.reject(e);
      }
      window.open(link, "_blank", "noopener");
      return Promise.resolve({ via: "form", link: link });
    }
    return Promise.reject(new Error("Sending is not possible on this page."));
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
    var status = form.querySelector("[data-np-send-status]");
    function say(text, isError) {
      if (!status) return;
      status.textContent = text;
      status.className = isError ? "error" : "ok";
    }
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var button = form.querySelector('button[type="submit"], button:not([type])');
      if (button) button.disabled = true;
      say("Wird gesendet …", false);
      send({ app: form.dataset.app, data: formData(form), formUrl: form.dataset.formUrl })
        .then(function (sent) {
          say(sent.via === "form" ? "Bitte im neuen Fenster auf Senden drücken." : "Gesendet.", false);
        })
        .catch(function (e) {
          say(e && e.message ? e.message : "Senden hat nicht geklappt.", true);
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
