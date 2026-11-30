/* ShopVoice browser shim. Injected into Streamlit's index.html, before Streamlit's own scripts, by
 * deploy/inject_browser_shim.py when the service starts. Plain ES2017, no modules: it must run on old browsers.
 *
 * 1. Polyfills for APIs Streamlit's frontend may use that older browsers lack (Safari 16 has none of these).
 * 2. Reports start-up errors to the server: GET ./_diag/browser?k=...&m=... shows up in the Caddy access log
 *    (~/Services/caddy/logs/access.log) with the browser's User-Agent. Streamlit answers 404; that is fine.
 * 3. If the page is still blank after 15 s, says so to the visitor (update the browser, or use Chrome).
 */
(function () {
  "use strict";

  // ---- 1. polyfills --------------------------------------------------------------------------------------
  function define(obj, name, fn) {
    if (obj && typeof obj[name] !== "function") {
      try { Object.defineProperty(obj, name, { value: fn, writable: true, configurable: true }); } catch (e) { /* frozen */ }
    }
  }
  define(Promise, "withResolvers", function () {                         // Safari 17.4
    var resolve, reject;
    var promise = new Promise(function (a, b) { resolve = a; reject = b; });
    return { promise: promise, resolve: resolve, reject: reject };
  });
  define(Object, "groupBy", function (items, key) {                       // Safari 17.4
    var out = Object.create(null), i = 0;
    for (var it = items[Symbol.iterator](), s = it.next(); !s.done; s = it.next()) {
      var k = key(s.value, i++);
      (out[k] || (out[k] = [])).push(s.value);
    }
    return out;
  });
  if (typeof Map !== "undefined") define(Map, "groupBy", function (items, key) {   // Safari 17.4
    var out = new Map(), i = 0;
    for (var it = items[Symbol.iterator](), s = it.next(); !s.done; s = it.next()) {
      var k = key(s.value, i++);
      if (!out.has(k)) out.set(k, []);
      out.get(k).push(s.value);
    }
    return out;
  });
  if (typeof URL !== "undefined") define(URL, "canParse", function (url, base) {   // Safari 17
    try { new URL(url, base); return true; } catch (e) { return false; }
  });
  if (typeof AbortSignal !== "undefined") define(AbortSignal, "any", function (signals) {   // Safari 17.4
    var c = new AbortController();
    Array.prototype.forEach.call(signals, function (s) {
      if (c.signal.aborted) return;
      if (s.aborted) { c.abort(s.reason); return; }
      s.addEventListener("abort", function () { c.abort(s.reason); }, { once: true });
    });
    return c.signal;
  });
  if (typeof Set !== "undefined") {                                        // Safari 17: the set methods
    var keys = function (other) { var out = []; var it = other.keys(); for (var s = it.next(); !s.done; s = it.next()) out.push(s.value); return out; };
    define(Set.prototype, "union", function (o) { var r = new Set(this); keys(o).forEach(function (v) { r.add(v); }); return r; });
    define(Set.prototype, "intersection", function (o) { var r = new Set(); this.forEach(function (v) { if (o.has(v)) r.add(v); }); return r; });
    define(Set.prototype, "difference", function (o) { var r = new Set(); this.forEach(function (v) { if (!o.has(v)) r.add(v); }); return r; });
    define(Set.prototype, "symmetricDifference", function (o) {
      var self = this, r = new Set(this);
      keys(o).forEach(function (v) { if (self.has(v)) r.delete(v); else r.add(v); });
      return r;
    });
    define(Set.prototype, "isSubsetOf", function (o) { var ok = true; this.forEach(function (v) { if (!o.has(v)) ok = false; }); return ok; });
    define(Set.prototype, "isSupersetOf", function (o) { var self = this; return keys(o).every(function (v) { return self.has(v); }); });
    define(Set.prototype, "isDisjointFrom", function (o) { var ok = true; this.forEach(function (v) { if (o.has(v)) ok = false; }); return ok; });
  }

  // The RegExp "v" flag (Safari 17). Streamlit builds regexes like RegExp(`%`, `gv`) when its code loads; Safari 16
  // throws "Invalid flags supplied to RegExp constructor" and the page stays blank. Where "v" is unsupported, a
  // pattern that fails with it is retried with "u" instead: the same meaning for every pattern that does not use the
  // v-only syntax (set operations, \q{}), which Streamlit's do not. Browsers that know "v" are left untouched.
  var hasV = true;
  try { new RegExp("", "v"); } catch (e) { hasV = false; }
  if (!hasV) {
    var NativeRegExp = RegExp;
    var PatchedRegExp = function RegExp(pattern, flags) {
      // RegExp(re) without `new` returns re itself, as the native constructor does
      if (!new.target && pattern instanceof NativeRegExp && flags === undefined) return pattern;
      try {
        return new NativeRegExp(pattern, flags);
      } catch (err) {
        if (typeof flags !== "string" || flags.indexOf("v") === -1) throw err;
        var f = flags.replace("v", "");
        return new NativeRegExp(pattern, f.indexOf("u") === -1 ? f + "u" : f);
      }
    };
    PatchedRegExp.prototype = NativeRegExp.prototype;     // instanceof RegExp keeps working
    try { Object.setPrototypeOf(PatchedRegExp, NativeRegExp); } catch (e) { /* statics like RegExp.$1 */ }
    window.RegExp = PatchedRegExp;
  }

  // ---- 2. report start-up errors ---------------------------------------------------------------------------
  var sent = 0;
  function report(kind, message) {
    if (sent++ >= 6) return;                                   // a handful per page load is enough to diagnose
    try {
      new Image().src = "./_diag/browser?k=" + encodeURIComponent(kind) +
                        "&m=" + encodeURIComponent(String(message || "").slice(0, 600));
    } catch (e) { /* never break the page */ }
  }
  window.addEventListener("error", function (e) {
    var t = e && e.target;
    if (t && t !== window && (t.src || t.href)) {
      report("resource", t.tagName + " " + (t.src || t.href));          // a script or stylesheet failed to load
    } else {
      var where = (e.filename || "").split("/").pop() + ":" + e.lineno + ":" + e.colno;
      report("error", (e.message || "") + " @ " + where);
    }
  }, true);
  window.addEventListener("unhandledrejection", function (e) {
    var r = e && e.reason;
    report("rejection", r && (r.stack || r.message) || String(r));
  });

  // ---- 3. never a silent blank page ------------------------------------------------------------------------
  setTimeout(function () {
    var root = document.getElementById("root");
    if (root && root.children.length) return;
    report("blank", "root is empty after 15 s");
    var box = document.createElement("div");
    box.setAttribute("role", "alert");
    box.style.cssText = "max-width:520px;margin:15vh auto;padding:24px 28px;border:1px solid #e0e3e8;border-radius:16px;" +
      "font:16px/1.5 -apple-system,system-ui,'Segoe UI',sans-serif;color:#1b2430;background:#fff;box-shadow:0 4px 18px rgba(20,40,80,.08)";
    box.innerHTML = "<div style='font-size:1.25rem;font-weight:700;margin-bottom:8px'>ShopVoice could not start in this browser</div>" +
      "<div>Please update your browser (Safari 17 or newer), or open this page in Chrome, Edge or Firefox.</div>" +
      "<div style='margin-top:12px;color:#5b6472'>此浏览器无法打开 ShopVoice。请把浏览器更新到最新版本（Safari 17 或更新），" +
      "或改用 Chrome、Edge、Firefox 打开。</div>";
    document.body.appendChild(box);
  }, 15000);
})();
