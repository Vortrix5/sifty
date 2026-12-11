/* Sifty site. Vanilla JS: copy buttons, demo tabs, live star count. */
(function () {
  "use strict";

  /* ---------- copy buttons ---------- */
  document.querySelectorAll(".copy-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (!navigator.clipboard) return;
      navigator.clipboard.writeText(btn.dataset.copy).then(function () {
        btn.classList.add("copied");
        btn.textContent = "copied";
        setTimeout(function () {
          btn.classList.remove("copied");
          btn.textContent = "copy";
        }, 1600);
      });
    });
  });

  /* ---------- demo tabs (arrow keys move between them) ---------- */
  var tabs = Array.prototype.slice.call(document.querySelectorAll(".tab"));
  function select(tab) {
    tabs.forEach(function (t) {
      var on = t === tab;
      t.classList.toggle("is-active", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
    });
    document.querySelectorAll("[data-panel]").forEach(function (panel) {
      panel.hidden = panel.dataset.panel !== tab.dataset.tab;
    });
  }
  tabs.forEach(function (tab, i) {
    tab.tabIndex = tab.classList.contains("is-active") ? 0 : -1;
    tab.addEventListener("click", function () { select(tab); });
    tab.addEventListener("keydown", function (e) {
      var step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      var next = tabs[(i + step + tabs.length) % tabs.length];
      select(next);
      next.focus();
    });
  });

  /* ---------- live GitHub star count (static number stays on failure) ---------- */
  var starEls = document.querySelectorAll("[data-stars]");
  if (starEls.length && window.fetch) {
    fetch("https://api.github.com/repos/Vortrix5/sifty")
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (repo) {
        if (!repo || typeof repo.stargazers_count !== "number") return;
        var n = repo.stargazers_count.toLocaleString("en-US");
        starEls.forEach(function (el) { el.textContent = n; });
      })
      .catch(function () {});
  }

  /* ---------- tour video: no autoplay for people who asked for less motion ---------- */
  var tour = document.querySelector(".demo-video");
  if (tour && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    tour.removeAttribute("autoplay");
    tour.pause();
    tour.controls = true;
  }
})();
