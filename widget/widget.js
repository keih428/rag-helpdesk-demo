/*
 * Help-desk chat widget. One file, no dependencies, no build step.
 *
 * Embed on any page:
 *   <script src="https://your-host/widget/widget.js" data-api="https://your-host" defer></script>
 *
 * Optional attributes: data-title (panel title), data-greeting (first bot message),
 * data-position ("right" | "left").
 *
 * Everything renders inside a shadow root, so the host page's CSS cannot break the widget and the
 * widget's CSS cannot leak into the page. Bot text is inserted with textContent only (never
 * innerHTML), and citation links are only rendered for http(s) URLs returned by the API.
 */
(function () {
  "use strict";
  if (window.__helpdeskWidgetLoaded) return;
  window.__helpdeskWidgetLoaded = true;

  var script = document.currentScript || (function () {
    var s = document.getElementsByTagName("script");
    return s[s.length - 1];
  })();
  var API = (script.getAttribute("data-api") || new URL(script.src, location.href).origin).replace(/\/$/, "");
  var TITLE = script.getAttribute("data-title") || "Help";
  var GREETING = script.getAttribute("data-greeting") ||
    "Ask about returns, shipping, warranties or whether two products work together. Answers come from our help center, with a link to the article.";
  var SIDE = script.getAttribute("data-position") === "left" ? "left" : "right";

  var CSS = [
    ":host{all:initial}",
    "*{box-sizing:border-box}",
    ".root{--ink:#1f2c33;--muted:#5d6a70;--line:#d3d9d8;--paper:#ffffff;--wash:#eef2f1;--signal:#e9a800;--link:#0c5f78;--err:#a1321f;",
    "font:15px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:var(--ink);position:fixed;bottom:20px;" + SIDE + ":20px;z-index:2147483000}",
    "@media (prefers-color-scheme:dark){.root{--ink:#e6ecea;--muted:#9aa7ab;--line:#34444b;--paper:#172126;--wash:#202d33;--link:#7cc3d8;--err:#ef8f7c}}",
    "button,input,textarea{font:inherit;color:inherit}",
    ".launch{display:flex;align-items:center;gap:10px;height:44px;padding:0 18px 0 14px;border:1px solid var(--ink);border-radius:22px;background:var(--ink);color:var(--paper);cursor:pointer;font-weight:600;letter-spacing:.01em}",
    ".launch:focus-visible,.send:focus-visible,.close:focus-visible,.cite a:focus-visible,.ho button:focus-visible,textarea:focus-visible,input:focus-visible{outline:2px solid var(--signal);outline-offset:2px}",
    ".led{width:8px;height:8px;border-radius:50%;background:var(--signal);box-shadow:0 0 0 3px rgba(233,168,0,.25)}",
    ".panel{position:absolute;bottom:56px;" + SIDE + ":0;width:min(380px,calc(100vw - 32px));height:min(560px,calc(100vh - 96px));display:none;flex-direction:column;background:var(--paper);border:1px solid var(--line);border-radius:8px;box-shadow:0 1px 3px rgba(20,30,35,.12);overflow:hidden}",
    ".open .panel{display:flex}",
    ".head{display:flex;align-items:center;justify-content:space-between;padding:12px 14px 12px 16px;border-bottom:1px solid var(--line)}",
    ".head h2{margin:0;font-size:16px;font-weight:650}",
    ".head p{margin:2px 0 0;font-size:12.5px;color:var(--muted)}",
    ".close{border:0;background:none;width:32px;height:32px;border-radius:4px;cursor:pointer;font-size:20px;line-height:1;color:var(--muted)}",
    ".close:hover{background:var(--wash)}",
    ".log{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:14px}",
    ".msg{max-width:92%;white-space:pre-wrap;overflow-wrap:anywhere}",
    ".bot{align-self:flex-start}",
    ".user{align-self:flex-end;background:var(--wash);padding:8px 12px;border-radius:8px 8px 2px 8px}",
    ".cite{margin-top:6px;font-size:13px;color:var(--muted)}",
    ".cite a{color:var(--link);text-decoration:underline;text-underline-offset:2px}",
    ".typing{color:var(--muted);font-size:13px}",
    ".ho{margin-top:8px;padding-top:10px;border-top:1px dashed var(--line);display:flex;flex-direction:column;gap:8px}",
    ".ho label{font-size:13px;color:var(--muted)}",
    ".ho .row{display:flex;gap:6px}",
    ".ho input{flex:1;min-width:0;height:36px;padding:0 10px;border:1px solid var(--line);border-radius:4px;background:var(--paper)}",
    ".ho button{height:36px;padding:0 12px;border:1px solid var(--ink);border-radius:4px;background:var(--paper);cursor:pointer;font-weight:600}",
    ".ho .err{color:var(--err);font-size:13px}",
    ".foot{display:flex;gap:8px;align-items:flex-end;padding:10px 12px;border-top:1px solid var(--line)}",
    "textarea{flex:1;resize:none;min-height:40px;max-height:120px;padding:9px 10px;border:1px solid var(--line);border-radius:6px;background:var(--paper)}",
    ".send{height:40px;padding:0 14px;border:0;border-radius:6px;background:var(--ink);color:var(--paper);cursor:pointer;font-weight:600}",
    ".send[disabled]{opacity:.5;cursor:default}",
    ".note{padding:0 16px 10px;font-size:11.5px;color:var(--muted)}",
    "@media (max-width:480px){.root{bottom:12px;" + SIDE + ":12px}.panel{height:calc(100vh - 80px)}}",
    "@media (prefers-reduced-motion:no-preference){.panel{transition:opacity .12s ease}}"
  ].join("\n");

  var host = document.createElement("div");
  host.setAttribute("data-helpdesk-widget", "");
  var shadow = host.attachShadow({ mode: "open" });
  var style = document.createElement("style");
  style.textContent = CSS;
  shadow.appendChild(style);

  function el(tag, attrs, text) {
    var n = document.createElement(tag);
    if (attrs) for (var k in attrs) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    return n;
  }

  var root = el("div", { "class": "root" });
  var launch = el("button", { "class": "launch", type: "button", "aria-expanded": "false", "aria-controls": "hd-panel" });
  launch.appendChild(el("span", { "class": "led", "aria-hidden": "true" }));
  launch.appendChild(el("span", null, TITLE));

  var panel = el("section", { "class": "panel", id: "hd-panel", role: "dialog", "aria-label": TITLE });
  var head = el("div", { "class": "head" });
  var titles = el("div");
  titles.appendChild(el("h2", null, TITLE));
  titles.appendChild(el("p", null, "Answers from our help center"));
  var close = el("button", { "class": "close", type: "button", "aria-label": "Close" }, "×");
  head.appendChild(titles);
  head.appendChild(close);

  var log = el("div", { "class": "log", "aria-live": "polite" });
  var form = el("form", { "class": "foot" });
  var input = el("textarea", { rows: "1", maxlength: "1500", placeholder: "Type your question", "aria-label": "Your question" });
  var send = el("button", { "class": "send", type: "submit" }, "Send");
  form.appendChild(input);
  form.appendChild(send);
  var note = el("div", { "class": "note" }, "Automated answers. For order-specific help, leave your email and a person will reply.");

  panel.appendChild(head);
  panel.appendChild(log);
  panel.appendChild(form);
  panel.appendChild(note);
  root.appendChild(panel);
  root.appendChild(launch);
  shadow.appendChild(root);

  var greeted = false;
  function setOpen(open) {
    root.classList.toggle("open", open);
    launch.setAttribute("aria-expanded", String(open));
    if (open) {
      if (!greeted) { addBot({ answer: GREETING, citations: [] }); greeted = true; }
      input.focus();
    } else {
      launch.focus();
    }
  }
  launch.addEventListener("click", function () { setOpen(!root.classList.contains("open")); });
  close.addEventListener("click", function () { setOpen(false); });
  root.addEventListener("keydown", function (e) { if (e.key === "Escape") setOpen(false); });

  function scroll() { log.scrollTop = log.scrollHeight; }

  function safeUrl(u) {
    try { var p = new URL(u); return p.protocol === "https:" || p.protocol === "http:" ? p.href : null; }
    catch (e) { return null; }
  }

  function addUser(text) {
    log.appendChild(el("div", { "class": "msg user" }, text));
    scroll();
  }

  function addBot(res, question) {
    var box = el("div", { "class": "msg bot" });
    box.appendChild(el("div", null, res.answer));
    var cites = (res.citations || []).filter(function (c, i, a) {
      return a.findIndex(function (x) { return x.url === c.url; }) === i;
    });
    if (cites.length) {
      var line = el("div", { "class": "cite" });
      line.appendChild(document.createTextNode(cites.length > 1 ? "Sources: " : "Source: "));
      cites.forEach(function (c, i) {
        var href = safeUrl(c.url);
        if (i) line.appendChild(document.createTextNode(", "));
        if (href) {
          var a = el("a", { href: href, target: "_blank", rel: "noopener noreferrer" }, c.title);
          line.appendChild(a);
        } else {
          line.appendChild(document.createTextNode(c.title));
        }
      });
      box.appendChild(line);
    }
    if (res.needs_human && question) box.appendChild(handoffForm(question, res.answer));
    log.appendChild(box);
    scroll();
  }

  function handoffForm(question, botAnswer) {
    var wrap = el("form", { "class": "ho", novalidate: "" });
    var id = "hd-email-" + Math.random().toString(36).slice(2, 8);
    wrap.appendChild(el("label", { "for": id }, "Email address"));
    var row = el("div", { "class": "row" });
    var email = el("input", { id: id, type: "email", autocomplete: "email", placeholder: "you@example.com", required: "" });
    var btn = el("button", { type: "submit" }, "Send to support");
    row.appendChild(email);
    row.appendChild(btn);
    wrap.appendChild(row);
    var err = el("div", { "class": "err", role: "alert" });
    wrap.appendChild(err);
    wrap.addEventListener("submit", function (e) {
      e.preventDefault();
      err.textContent = "";
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email.value.trim())) {
        err.textContent = "Enter an email address like name@example.com.";
        email.focus();
        return;
      }
      btn.disabled = true;
      post("/handoff", { email: email.value.trim(), question: question, bot_answer: botAnswer })
        .then(function (r) {
          wrap.replaceChildren(el("div", null,
            "Sent to support (ticket " + r.ticket_id + "). We reply by email within 1 business day."));
          scroll();
        })
        .catch(function (e2) {
          btn.disabled = false;
          err.textContent = e2.message || "Could not send. Check your connection and try again.";
        });
    });
    return wrap;
  }

  function post(path, body) {
    return fetch(API + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok) {
          var msg = typeof data.detail === "string" ? data.detail : "The help service returned an error (" + r.status + ").";
          throw new Error(msg);
        }
        return data;
      });
    });
  }

  var busy = false;
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var q = input.value.trim();
    if (!q || busy) return;
    busy = true;
    send.disabled = true;
    input.value = "";
    addUser(q);
    var typing = el("div", { "class": "typing" }, "Looking it up…");
    log.appendChild(typing);
    scroll();
    post("/chat", { message: q })
      .then(function (res) { typing.remove(); addBot(res, q); })
      .catch(function (err) {
        typing.remove();
        addBot({ answer: err.message || "The help service is unreachable. Try again in a moment.", citations: [] });
      })
      .then(function () { busy = false; send.disabled = false; input.focus(); });
  });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });
  input.addEventListener("input", function () {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 120) + "px";
  });

  (document.body || document.documentElement).appendChild(host);
})();
