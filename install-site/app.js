// IRA install guide: theme toggle, copy buttons, step progress, active step in sidebar, image zoom.
(function () {
  "use strict";
  var root = document.documentElement;
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };

  // Theme
  var toggle = document.getElementById("themeToggle");
  function setTheme(t) {
    root.dataset.theme = t;
    toggle.setAttribute("aria-label", t === "dark" ? "Switch to light mode" : "Switch to dark mode");
    document.querySelector('meta[name="theme-color"]').content = t === "dark" ? "#0b0d1f" : "#f6f7fc";
  }
  setTheme(root.dataset.theme || "dark");
  toggle.addEventListener("click", function () {
    var t = root.dataset.theme === "dark" ? "light" : "dark";
    setTheme(t); store.set("ira-theme", t);
  });

  // Copy buttons
  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", "");
    ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch (e) {}
    document.body.removeChild(ta);
  }
  document.querySelectorAll("pre > code").forEach(function (code) {
    var btn = document.createElement("button");
    btn.type = "button"; btn.className = "copy-btn"; btn.textContent = "Copy";
    btn.setAttribute("aria-label", "Copy command");
    btn.addEventListener("click", function () {
      var text = code.textContent.replace(/\n$/, "");
      var done = function () {
        btn.textContent = "Copied ✓"; btn.classList.add("done");
        setTimeout(function () { btn.textContent = "Copy"; btn.classList.remove("done"); }, 1600);
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, function () { fallbackCopy(text); done(); });
      } else { fallbackCopy(text); done(); }
    });
    code.parentElement.appendChild(btn);
  });

  // Progress ("I finished this step")
  var boxes = Array.prototype.slice.call(document.querySelectorAll("input[data-done]"));
  var total = boxes.length;
  var saved = {};
  try { saved = JSON.parse(store.get("ira-progress") || "{}") || {}; } catch (e) {}
  function render() {
    var n = 0;
    boxes.forEach(function (b) {
      var id = b.getAttribute("data-done");
      var sec = document.getElementById("step-" + id);
      var link = document.querySelector('.toc a[href="#step-' + id + '"]');
      if (sec) sec.classList.toggle("is-done", b.checked);
      if (link) link.classList.toggle("done", b.checked);
      if (b.checked) n++;
    });
    document.getElementById("progressFill").style.width = (n / total * 100) + "%";
    document.getElementById("progressLabel").textContent = n + " of " + total + " done";
    document.getElementById("celebrate").hidden = n !== total;
  }
  boxes.forEach(function (b) {
    b.checked = !!saved[b.getAttribute("data-done")];
    b.addEventListener("change", function () {
      saved[b.getAttribute("data-done")] = b.checked;
      store.set("ira-progress", JSON.stringify(saved));
      render();
    });
  });
  render();

  // Highlight the step on screen
  var links = {};
  document.querySelectorAll(".toc a").forEach(function (a) { links[a.getAttribute("href").slice(1)] = a; });
  if ("IntersectionObserver" in window) {
    var obs = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting && links[e.target.id]) {
          Object.keys(links).forEach(function (k) { links[k].classList.remove("active"); });
          links[e.target.id].classList.add("active");
        }
      });
    }, { rootMargin: "-30% 0px -60% 0px" });
    document.querySelectorAll("main section[id]").forEach(function (s) { obs.observe(s); });
  }

  // Tap an image to see it bigger
  document.querySelectorAll("figure img").forEach(function (img) {
    img.addEventListener("click", function () {
      var o = document.createElement("div");
      o.className = "zoom"; o.setAttribute("role", "dialog"); o.setAttribute("aria-label", img.alt);
      var big = document.createElement("img"); big.src = img.src; big.alt = img.alt;
      o.appendChild(big);
      var close = function () { o.remove(); document.removeEventListener("keydown", esc); };
      var esc = function (e) { if (e.key === "Escape") close(); };
      o.addEventListener("click", close); document.addEventListener("keydown", esc);
      document.body.appendChild(o);
    });
  });

  // Links to a help answer (e.g. #sac) open it
  function openFromHash() {
    var id = location.hash.slice(1);
    var el = id && document.getElementById(id);
    if (el && el.tagName === "DETAILS") { el.open = true; el.scrollIntoView({ block: "start" }); }
  }
  window.addEventListener("hashchange", openFromHash);
  if (document.readyState === "complete") openFromHash(); else window.addEventListener("load", openFromHash);
})();
