"use strict";

document.addEventListener("DOMContentLoaded", () => {
  const bulk = document.querySelector("[data-bulk-products]");
  if (bulk) {
    const all = bulk.querySelector("[data-select-all]");
    const boxes = [...bulk.querySelectorAll("[data-select-item]")];
    const count = bulk.querySelector("[data-selected-count]");
    const refresh = () => {
      const checked = boxes.filter((b) => b.checked).length;
      count.textContent = `Выбрано: ${checked}`;
      all.checked = boxes.length > 0 && checked === boxes.length;
      all.indeterminate = checked > 0 && checked < boxes.length;
    };
    all?.addEventListener("change", () => {
      boxes.forEach((b) => { b.checked = all.checked; });
      refresh();
    });
    boxes.forEach((box) => box.addEventListener("change", refresh));
    bulk.addEventListener("submit", (event) => {
      if (!boxes.some((b) => b.checked)) {
        event.preventDefault();
        count.textContent = "Выберите хотя бы один товар";
      }
    });
    refresh();
  }

  const editor = document.querySelector("[data-admin-product-editor]");
  if (!editor) return;

  const name = editor.querySelector("#product-name");
  const slug = editor.querySelector("#product-slug");
  const seoName = editor.querySelector("[data-seo-title]");
  const seoUrl = editor.querySelector("[data-seo-url]");
  const seoDesc = editor.querySelector("[data-seo-description]");
  const previewName = editor.querySelector("[data-product-preview-name]");
  const title = editor.querySelector("#product-meta-title");
  const description = editor.querySelector("#product-meta-description");
  const short = editor.querySelector("#product-short");
  const rawDescription = editor.querySelector("#product-desc");
  const transliteration = {"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"e","ж":"zh","з":"z","и":"i","й":"i","к":"k","л":"l","м":"m","н":"n","о":"o","п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"h","ц":"ts","ч":"ch","ш":"sh","щ":"sch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"};
  const slugify = (value) => [...value.toLowerCase()].map((ch) => transliteration[ch] ?? ch).join("").normalize("NFKD").replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"");
  let slugEdited = !!slug?.value;
  slug?.addEventListener("input", () => { slugEdited = !!slug.value.trim(); });
  name?.addEventListener("input", () => {
    if (slug && !slugEdited) slug.value = slugify(name.value).slice(0, 180);
  });
  const refreshPreview = () => {
    if (seoName) seoName.textContent = title?.value.trim() || name?.value.trim() || "Название аромата";
    if (seoUrl) seoUrl.textContent = `/product/${slug?.value.trim() || "slug"}`;
    if (seoDesc) seoDesc.textContent = description?.value.trim() || short?.value.trim() || rawDescription?.value.trim().slice(0, 155) || "Описание аромата";
    if (previewName) previewName.textContent = name?.value.trim() || "Новый аромат";
  };
  [name, slug, title, description, short, rawDescription].forEach((field) => field?.addEventListener("input", refreshPreview));
  refreshPreview();

  const form = editor.querySelector("[data-dirty-form]");
  const indicator = editor.querySelector("[data-unsaved-indicator]");
  let dirty = false;
  if (form) {
    const mark = () => {
      dirty = true;
      if (indicator) { indicator.textContent = "Есть несохранённые изменения"; indicator.classList.add("unsaved"); }
    };
    form.addEventListener("input", mark);
    form.addEventListener("change", mark);
    form.addEventListener("submit", () => { dirty = false; });
    window.addEventListener("beforeunload", (event) => {
      if (!dirty) return;
      event.preventDefault();
      event.returnValue = "";
    });
  }

  editor.querySelectorAll("[data-dropzone]").forEach((zone) => {
    const input = zone.querySelector("input[type=file]");
    const status = zone.querySelector("[data-upload-status]");
    const submit = zone.querySelector('button[type="submit"]');
    ["dragenter", "dragover"].forEach((type) => zone.addEventListener(type, (event) => {
      if (!event.dataTransfer?.types.includes("Files")) return;
      event.preventDefault();
      zone.dataset.dragging = "true";
    }));
    ["dragleave", "drop"].forEach((type) => zone.addEventListener(type, (event) => {
      event.preventDefault();
      delete zone.dataset.dragging;
    }));
    zone.addEventListener("drop", (event) => {
      if (event.dataTransfer?.files.length && input) input.files = event.dataTransfer.files;
    });
    zone.addEventListener("submit", async (event) => {
      if (!window.fetch || !input?.files.length) return;
      event.preventDefault();
      const gallery = editor.querySelector("[data-product-images]");
      if (!gallery) return;
      submit.disabled = true;
      if (status) status.textContent = "Загружаем и обрабатываем фотографии…";
      try {
        const response = await fetch(zone.action, {
          method: "POST",
          body: new FormData(zone),
          headers: { "X-Requested-With": "XMLHttpRequest" },
          credentials: "same-origin",
        });
        const html = await response.text();
        if (!response.ok) throw new Error(html.slice(0, 250) || "Сервер отклонил файл");
        gallery.innerHTML = html;
        const count = editor.querySelector("[data-photo-count]");
        if (count) count.textContent = gallery.querySelectorAll(".admin-photo-card").length + " файлов";
        const preview = editor.querySelector(".admin-preview-cover");
        const primaryImage = gallery.querySelector(".admin-photo-card img");
        if (primaryImage && preview) preview.src = primaryImage.src;
        zone.reset();
        if (status) status.textContent = "Фотографии добавлены в товар.";
      } catch (error) {
        if (status) status.textContent = "Не удалось загрузить фотографии: " + error.message;
      } finally {
        submit.disabled = false;
      }
    });
  });
});
