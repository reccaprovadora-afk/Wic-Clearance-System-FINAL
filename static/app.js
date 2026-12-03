here/* WIC Digital Clearance System — global UI behaviors (v3: robust modal + confirm) */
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

  /* ---------- modals (class-driven, focus-managed) ---------- */
  let lastFocus = null;
  function openModal(id) {
    const m = document.getElementById(id);
    if (!m) return;
    lastFocus = document.activeElement;
    m.hidden = false;
    m.classList.add("open");
    document.body.classList.add("modal-open");
    const f = m.querySelector("[data-autofocus]") ||
              m.querySelector("button, a[href], input, select, textarea");
    if (f) f.focus();
  }
  function closeModal(m) {
    if (!m) return;
    m.classList.remove("open");
    m.hidden = true;
    if (!$(".modal-backdrop.open")) document.body.classList.remove("modal-open");
    if (lastFocus && typeof lastFocus.focus === "function") lastFocus.focus();
  }
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-modal-open]");
    if (opener) { openModal(opener.dataset.modalOpen); return; }
    const closer = e.target.closest("[data-modal-close]");
    if (closer) { closeModal(closer.closest(".modal-backdrop")); return; }
    if (e.target.classList && e.target.classList.contains("modal-backdrop")) closeModal(e.target);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { $$(".modal-backdrop.open").forEach(closeModal); return; }
    if (e.key === "Tab") {
      const m = $(".modal-backdrop.open");
      if (!m) return;
      const foc = $$("button, a[href], input, select, textarea", m)
        .filter((el) => !el.disabled && el.offsetParent !== null);
      if (!foc.length) return;
      const first = foc[0], last = foc[foc.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });

  /* ---------- confirmation flow for critical forms ---------- */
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
    const form = pendingForm;
    pendingForm = null;
    closeModal($("#confirm-modal"));
    if (form) {
      form.dataset.confirmed = "1";
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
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

  /* ---------- logo fallback hardening ---------- */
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
