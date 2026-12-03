/* WIC Digital Clearance System — global UI behaviors (v2: mobile-safe PDF preview) */
(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  /* ---------- toasts ---------- */
  function toast(msg, type) {
    const stack = $("#toast-stack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = "toast " + (type || "info");
    el.textContent = (type === "success" ? "✓ " : type === "error" ? "⚠ " : "ℹ ") + msg;
    el.addEventListener("click", () => el.remove());
    stack.appendChild(el);
    setTimeout(() => { el.classList.add("fade"); setTimeout(() => el.remove(), 450); }, 5000);
  }
  const flashEl = $("#flash-data");
  if (flashEl) {
    try {
      JSON.parse(flashEl.dataset.messages || "[]").forEach(([cat, msg]) =>
        toast(msg, cat === "message" ? "info" : cat));
    } catch (e) { /* no flashes */ }
  }

  /* ---------- modals ---------- */
  function openModal(id) {
    const m = document.getElementById(id);
    if (m) { m.hidden = false; document.body.classList.add("modal-open"); }
  }
  function closeModal(m) {
    if (!m) return;
    m.hidden = true;
    if (m.id === "preview-modal") {
      previewToken++;
      destroyCurrentPdf();
      $("#preview-body").innerHTML = "";
    }
    if (!$$(".modal-backdrop:not([hidden])").length) document.body.classList.remove("modal-open");
  }
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-modal-open]");
    if (opener) { openModal(opener.dataset.modalOpen); return; }
    if (e.target.closest("[data-modal-close]")) { closeModal(e.target.closest(".modal-backdrop")); return; }
    if (e.target.classList && e.target.classList.contains("modal-backdrop")) closeModal(e.target);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $$(".modal-backdrop:not([hidden])").forEach(closeModal);
  });

  /* ---------- PDF.js lazy loader (CDN, with backup CDN) ---------- */
  const PDF_SOURCES = [
    { lib: "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js",
      worker: "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js" },
    { lib: "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js",
      worker: "https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js" }
    /* Offline option: save both files into static/vendor/ and add
       { lib: "/static/vendor/pdf.min.js", worker: "/static/vendor/pdf.worker.min.js" }
       as the FIRST entry above. */
  ];
  let pdfjsPromise = null;
  function loadPdfJs() {
    if (window.pdfjsLib) return Promise.resolve(window.pdfjsLib);
    if (pdfjsPromise) return pdfjsPromise;
    pdfjsPromise = new Promise((resolve, reject) => {
      function tryLoad(i) {
        if (i >= PDF_SOURCES.length) { reject(new Error("PDF engine unavailable")); return; }
        const s = document.createElement("script");
        s.src = PDF_SOURCES[i].lib;
        s.onload = () => {
          if (window.pdfjsLib) {
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = PDF_SOURCES[i].worker;
            resolve(window.pdfjsLib);
          } else { s.remove(); tryLoad(i + 1); }
        };
        s.onerror = () => { s.remove(); tryLoad(i + 1); };
        document.head.appendChild(s);
      }
      tryLoad(0);
    });
    pdfjsPromise.catch(() => { pdfjsPromise = null; });
    return pdfjsPromise;
  }

  /* ---------- file preview (canvas PDF rendering — works on phones) ---------- */
  let previewToken = 0;
  let currentPdfDoc = null;
  function destroyCurrentPdf() {
    if (currentPdfDoc) {
      try { currentPdfDoc.destroy(); } catch (e) { /* already destroyed */ }
      currentPdfDoc = null;
    }
  }
  function fallbackPanel(url) {
    const box = document.createElement("div");
    box.className = "preview-fallback";
    const p = document.createElement("p");
    p.textContent = "Inline preview is not available on this device or browser. " +
      "Open the file in a new tab or download it instead.";
    const open = document.createElement("a");
    open.className = "btn btn-ghost"; open.href = url;
    open.target = "_blank"; open.rel = "noopener"; open.textContent = "Open in New Tab";
    const dl = document.createElement("a");
    dl.className = "btn btn-gold"; dl.href = url + "?download=1"; dl.textContent = "Download";
    box.appendChild(p); box.appendChild(open); box.appendChild(dl);
    return box;
  }
  async function renderPdf(url, container, token) {
    const lib = await loadPdfJs();
    if (token !== previewToken) return;
    const doc = await lib.getDocument({ url: url }).promise;
    if (token !== previewToken) { try { doc.destroy(); } catch (e) {} return; }
    currentPdfDoc = doc;
    container.innerHTML = "";
    const wrap = document.createElement("div");
    wrap.className = "pdf-pages";
    container.appendChild(wrap);
    const cssWidth = wrap.clientWidth || 600;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const maxPages = Math.min(doc.numPages, 30);
    for (let n = 1; n <= maxPages; n++) {
      if (token !== previewToken) return;
      const page = await doc.getPage(n);
      if (token !== previewToken) return;
      const base = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: (cssWidth / base.width) * dpr });
      const canvas = document.createElement("canvas");
      canvas.className = "pdf-page";
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      wrap.appendChild(canvas);
      await page.render({ canvasContext: canvas.getContext("2d"), viewport: viewport }).promise;
    }
    if (doc.numPages > maxPages) {
      const note = document.createElement("div");
      note.className = "preview-note";
      note.textContent = "Showing the first " + maxPages + " of " + doc.numPages +
        " pages — use Open in New Tab or Download for the full document.";
      container.appendChild(note);
    }
  }
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-preview]");
    if (!btn) return;
    const url = btn.dataset.preview;
    previewToken++;
    const token = previewToken;
    destroyCurrentPdf();
    $("#preview-title").textContent = btn.dataset.name || "File Preview";
    $("#preview-download").href = url + "?download=1";
    const openBtn = $("#preview-open");
    if (openBtn) openBtn.href = url;
    const body = $("#preview-body");
    body.innerHTML = "";
    openModal("preview-modal");
    if (btn.dataset.kind === "pdf") {
      const loading = document.createElement("div");
      loading.className = "preview-loading";
      loading.textContent = "Loading PDF preview…";
      body.appendChild(loading);
      renderPdf(url, body, token).catch((err) => {
        if (token !== previewToken) return;
        console.error("PDF preview failed:", err);
        body.innerHTML = "";
        body.appendChild(fallbackPanel(url));
      });
    } else {
      const img = document.createElement("img");
      img.src = url;
      img.alt = btn.dataset.name || "Image preview";
      img.onerror = () => {
        if (token !== previewToken) return;
        body.innerHTML = "";
        body.appendChild(fallbackPanel(url));
      };
      body.appendChild(img);
    }
  });

  /* ---------- confirmation modals for critical forms ---------- */
  let pendingForm = null;
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (!form.matches("form[data-confirm]") || form.dataset.confirmed === "1") {
      if (form.dataset.confirmed === "1") delete form.dataset.confirmed;
      return;
    }
    e.preventDefault();
    pendingForm = form;
    $("#confirm-message").textContent = form.dataset.confirm;
    openModal("confirm-modal");
  });
  const yes = $("#confirm-yes");
  if (yes) yes.addEventListener("click", () => {
    closeModal($("#confirm-modal"));
    if (pendingForm) {
      pendingForm.dataset.confirmed = "1";
      if (pendingForm.requestSubmit) pendingForm.requestSubmit(); else pendingForm.submit();
      pendingForm = null;
    }
  });

  /* ---------- mobile drawer ---------- */
  const navToggle = $("#nav-toggle");
  if (navToggle) navToggle.addEventListener("click", () => $("#nav-drawer").classList.toggle("open"));

  /* ---------- notification bell ---------- */
  const bellBtn = $("#bell-btn"), bellPanel = $("#bell-panel"), bellList = $("#bell-list"), badge = $("#bell-badge");
  function setBadge(n) {
    if (!badge) return;
    badge.textContent = n; badge.hidden = !n;
  }
  function renderBell(items) {
    bellList.innerHTML = "";
    if (!items.length) {
      const d = document.createElement("div");
      d.className = "muted pad"; d.textContent = "No notifications yet.";
      bellList.appendChild(d); return;
    }
    items.forEach((it) => {
      const a = document.createElement("a");
      a.className = "bell-item" + (it.is_read ? "" : " unread");
      a.href = it.link || "/";
      const msg = document.createElement("span"); msg.textContent = it.message;
      const t = document.createElement("time"); t.textContent = it.created_at;
      a.appendChild(msg); a.appendChild(t); bellList.appendChild(a);
    });
  }
  function loadBell(markRead) {
    fetch("/api/notifications").then((r) => r.json()).then((d) => {
      setBadge(d.unread);
      if (bellPanel && !bellPanel.hidden) renderBell(d.items);
      if (markRead && d.unread > 0) {
        fetch("/notifications/read", { method: "POST" }).then(() => setBadge(0));
      }
    }).catch(() => {});
  }
  if (bellBtn) {
    bellBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      bellPanel.hidden = !bellPanel.hidden;
      if (!bellPanel.hidden) loadBell(true);
    });
    document.addEventListener("click", (e) => {
      if (bellPanel && !bellPanel.hidden && !e.target.closest(".bell-wrap")) bellPanel.hidden = true;
    });
    setInterval(() => loadBell(false), 30000);
  }

  /* ---------- instant search + multi-filters ---------- */
  function applyFilters(id) {
    const table = document.getElementById("tbl-" + id);
    if (!table) return;
    const searchEl = $('[data-table-search="' + id + '"]');
    const q = (searchEl ? searchEl.value : "").trim().toLowerCase();
    const selects = $$('[data-table-filter="' + id + '"]');
    let visible = 0;
    $$("tbody tr[data-search]", table).forEach((row) => {
      let show = !q || row.dataset.search.includes(q);
      selects.forEach((sel) => {
        if (sel.value && row.dataset[sel.dataset.filterKey] !== sel.value) show = false;
      });
      row.hidden = !show;
      if (show) visible++;
    });
    const empty = $('[data-empty-for="' + id + '"]');
    if (empty) empty.hidden = visible > 0;
  }
  $$("[data-table-search]").forEach((el) =>
    el.addEventListener("input", () => applyFilters(el.dataset.tableSearch)));
  $$("[data-table-filter]").forEach((el) =>
    el.addEventListener("change", () => applyFilters(el.dataset.tableFilter)));

  /* ---------- batch select-all + counter ---------- */
  $$("[data-check-all]").forEach((master) => {
    master.addEventListener("change", () => {
      $$('input[name="' + master.dataset.checkAll + '"]:not(:disabled)')
        .forEach((cb) => { cb.checked = master.checked; });
      updateCount();
    });
  });
  function updateCount() {
    const label = $("[data-selected-count]");
    if (label) label.textContent = $$('input[name="step_ids"]:checked').length;
  }
  document.addEventListener("change", (e) => {
    if (e.target.name === "step_ids") updateCount();
  });

  /* ---------- admin tabs ---------- */
  $$(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$(".tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      $$("[data-tab-panel]").forEach((p) =>
        p.classList.toggle("active", p.dataset.tabPanel === btn.dataset.tab));
      const url = new URL(location.href);
      url.searchParams.set("tab", btn.dataset.tab);
      history.replaceState(null, "", url);
    });
  });
  if ($$(".tab-btn").length && !$("[data-tab-panel].active")) {
    const first = $(".tab-btn"); if (first) first.click();
  }

  /* ---------- term switcher ---------- */
  $$("[data-term-switch]").forEach((sel) => {
    sel.addEventListener("change", () => {
      let url = sel.dataset.path + "?term=" + sel.value;
      if (sel.dataset.tab) url += "&tab=" + encodeURIComponent(sel.dataset.tab);
      location.href = url;
    });
  });

  /* ---------- dept → year level option syncing ---------- */
  function syncYears(form) {
    const dept = form.querySelector("[data-dept-select]");
    const year = form.querySelector("[data-year-select]");
    if (!dept || !year) return;
    const lvl = (dept.selectedOptions[0] || {}).dataset ? dept.selectedOptions[0].dataset.level : "";
    let firstVisible = null;
    Array.from(year.options).forEach((opt) => {
      const match = !lvl || !opt.dataset.level || opt.dataset.level === lvl;
      opt.hidden = !match; opt.disabled = !match;
      if (match && !firstVisible && opt.value !== "") firstVisible = opt;
      if (!match && opt.selected) year.value = "";
    });
    if (!year.value && firstVisible && year.required) year.value = firstVisible.value;
  }
  $$("[data-dept-select]").forEach((dept) => {
    const form = dept.closest("form");
    dept.addEventListener("change", () => syncYears(form));
    syncYears(form);
  });

  /* ---------- role-conditional staff fields ---------- */
  $$("[data-role-select]").forEach((sel) => {
    const form = sel.closest("form");
    function sync() {
      $$("[data-role-show]", form).forEach((el) => {
        el.hidden = !el.dataset.roleShow.split(" ").includes(sel.value);
      });
    }
    sel.addEventListener("change", sync); sync();
  });

  /* ---------- readiness checklist gating ---------- */
  $$("[data-checklist]").forEach((box) => {
    const form = box.closest("form");
    const gate = form.querySelector("[data-gate]");
    function sync() {
      const checks = $$(".gate-check", box);
      gate.disabled = !checks.every((c) => c.checked);
    }
    box.addEventListener("change", sync); sync();
  });

  /* ---------- logo fallback hardening (fixes broken-image icon) ---------- */
  $$("img[data-fallback]").forEach((img) => {
    function swap() {
      if (!img.dataset.fbDone && img.naturalWidth === 0) {
        img.dataset.fbDone = "1";
        img.src = img.dataset.fallback;
      }
    }
    if (img.complete) swap();
    img.addEventListener("error", swap);
  });

  /* ---------- misc ---------- */
  $$("[data-print]").forEach((b) => b.addEventListener("click", () => window.print()));
  $$("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const input = btn.parentElement.querySelector("input");
      input.type = input.type === "password" ? "text" : "password";
      btn.textContent = input.type === "password" ? "👁" : "🙈";
    });
  });
  $$(".js-now").forEach((el) => { el.textContent = new Date().toLocaleString(); });
})();
