"use strict";

const shell = document.querySelector(".admin-shell");
const toggle = document.querySelector("[data-sidebar-toggle]");
if (shell && toggle) {
  const update = (collapsed) => {
    shell.classList.toggle("is-collapsed", collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.setAttribute("aria-label", collapsed ? "Развернуть боковую панель" : "Свернуть боковую панель");
    toggle.textContent = collapsed ? "»" : "«";
  };
  let collapsed = false;
  try { collapsed = localStorage.getItem("elixir.admin.sidebar") === "collapsed"; } catch (_) { /* storage unavailable */ }
  update(collapsed);
  toggle.hidden = false;
  toggle.addEventListener("click", () => {
    const next = !shell.classList.contains("is-collapsed");
    update(next);
    try { localStorage.setItem("elixir.admin.sidebar", next ? "collapsed" : "expanded"); } catch (_) { /* storage unavailable */ }
  });
}

let announcementTimer;
function announce(message) {
  const region = document.getElementById("admin-announcement");
  if (!region) return;
  window.clearTimeout(announcementTimer);
  region.textContent = message;
  announcementTimer = window.setTimeout(() => { region.textContent = ""; }, 5000);
}

const dropdowns = Array.from(document.querySelectorAll(".admin-dropdown"));
dropdowns.forEach((menu) => menu.addEventListener("toggle", () => {
  if (menu.open) dropdowns.forEach((other) => { if (other !== menu) other.open = false; });
}));
document.addEventListener("click", (event) => {
  dropdowns.forEach((menu) => { if (!menu.contains(event.target)) menu.open = false; });
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    dropdowns.forEach((menu) => {
      if (menu.open) { menu.open = false; menu.querySelector("summary")?.focus(); }
    });
  }
});

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  const question = form.dataset.confirm || event.submitter?.dataset.confirm;
  if (question && !window.confirm(question)) event.preventDefault();
});

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-target]");
  if (button) {
    const id = button.dataset.copyTarget.replace(/^#/, "");
    const target = document.getElementById(id);
    if (!target) return;
    const text = target.value ?? target.textContent;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        if (!target.select) throw new Error("Clipboard unavailable");
        target.select();
        if (!document.execCommand("copy")) throw new Error("Copy failed");
      }
      announce("Ссылка скопирована.");
    } catch (_) {
      target.focus();
      target.select?.();
      announce("Не удалось скопировать автоматически. Скопируйте выделенный текст.");
    }
  }
  const opener = event.target.closest("[data-dialog-open]");
  if (opener) {
    const dialog = document.getElementById(opener.dataset.dialogOpen);
    if (dialog instanceof HTMLDialogElement) dialog.showModal();
  }
});

const periodSelect = document.querySelector("[data-period-select]");
if (periodSelect) {
  const form = periodSelect.form;
  ["start", "end"].forEach((name) => form.elements[name].addEventListener("change", () => {
    periodSelect.value = "custom";
  }));
}
