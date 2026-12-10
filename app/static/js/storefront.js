/* Progressive enhancement: every route and form works without this file. */
(() => {
  "use strict";
  const formatSom = (tiyyn) => {
    const whole = Math.floor(tiyyn / 100);
    const fractional = tiyyn % 100;
    const value = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(whole);
    return fractional ? value + "," + String(fractional).padStart(2, "0") + " сом" : value + " сом";
  };
  if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    document.documentElement.classList.add("js-motion");
  }

  function setup(root = document) {
    const resultCount = document.querySelector("#catalog-results[data-results-count]");
    const catalogCounter = document.querySelector("#catalog-count");
    if (resultCount && catalogCounter) {
      catalogCounter.textContent = "Найдено: " + resultCount.dataset.resultsCount;
    }
    const currentSortForm = document.querySelector("[data-sort-form]");
    if (currentSortForm) {
      currentSortForm.querySelectorAll('input[type="hidden"][data-filter-param]').forEach((input) => input.remove());
      new URLSearchParams(location.search).forEach((value, name) => {
        if (name === "sort" || name === "page") return;
        const hidden = document.createElement("input");
        hidden.type = "hidden";
        hidden.name = name;
        hidden.value = value;
        hidden.dataset.filterParam = "true";
        currentSortForm.append(hidden);
      });
    }
    root.querySelectorAll("[data-image-fallback]").forEach((image) => {
      if (image.dataset.fallbackReady) return;
      image.dataset.fallbackReady = "true";
      const showFallback = () => image.parentElement?.classList.add("is-missing");
      image.addEventListener("error", showFallback, { once: true });
      if (image.complete && !image.naturalWidth) showFallback();
    });

    root.querySelectorAll("[data-quantity-control]").forEach((control) => {
      if (control.dataset.ready) return;
      control.dataset.ready = "true";
      const input = control.querySelector('input[type="number"]');
      if (!input) return;
      control.querySelectorAll("[data-step]").forEach((button) => {
        button.addEventListener("click", () => {
          const delta = Number(button.dataset.step || 0);
          const current = Number(input.value) || 1;
          const min = Math.max(1, Number(input.min) || 1);
          const max = input.max ? Number(input.max) : Infinity;
          input.value = String(Math.min(max, Math.max(min, current + delta)));
          input.dispatchEvent(new Event("change", { bubbles: true }));
        });
      });
    });

    root.querySelectorAll("[data-gallery-thumb]").forEach((thumb) => {
      if (thumb.dataset.ready) return;
      thumb.dataset.ready = "true";
      thumb.addEventListener("click", (event) => {
        const image = document.querySelector("#product-main-photo");
        if (!image) return;
        event.preventDefault();
        image.src = thumb.href;
        image.alt = thumb.querySelector("img")?.alt || image.alt;
        image.parentElement.classList.remove("is-missing");
        document.querySelectorAll("[data-gallery-thumb]").forEach((link) => link.removeAttribute("aria-current"));
        thumb.setAttribute("aria-current", "true");
      });
    });

    root.querySelectorAll("select#product-variant").forEach((select) => {
      if (select.dataset.ready) return;
      select.dataset.ready = "true";
      const updateVariant = () => {
        const variant = select.selectedOptions[0];
        if (!variant) return;
        const price = document.querySelector("[data-product-price]");
        const availability = document.querySelector("[data-product-stock]");
        const quantity = document.querySelector("#product-quantity");
        const stock = Number(variant.dataset.stock || 0);
        if (price) price.textContent = formatSom(Number(variant.dataset.priceTyiyn || 0));
        if (availability) availability.textContent = stock > 0 ? "В наличии · Доступен к заказу" : "Временно нет в наличии";
        if (quantity) {
          quantity.max = String(Math.min(stock, 99));
          if (Number(quantity.value) > stock) quantity.value = String(Math.max(1, stock));
        }
      };
      select.addEventListener("change", updateVariant);
      updateVariant();
    });

    root.querySelectorAll("[data-sort-form] select").forEach((select) => {
      if (select.dataset.ready) return;
      select.dataset.ready = "true";
      select.addEventListener("change", () => select.form?.requestSubmit());
    });

    const filters = root.querySelector("details.catalog-sidebar");
    if (filters && !filters.dataset.ready) {
      filters.dataset.ready = "true";
      if (window.matchMedia("(max-width: 1024px)").matches) filters.open = false;
    }

    const delivery = root.querySelector('#checkout-form select[name="delivery_method"]');
    if (delivery && !delivery.dataset.ready) {
      delivery.dataset.ready = "true";
      const shipping = document.querySelector("[data-shipping-fee]");
      const shippingLabel = document.querySelector("[data-shipping-label]");
      const total = document.querySelector("[data-total-price]");
      const address = document.querySelector('#checkout-form input[name="address"]');
      const updateShipping = () => {
        const courier = delivery.value === "courier";
        const selected = delivery.selectedOptions[0];
        const fee = Number(selected?.dataset.feeTyiyn || 0);
        if (shipping) shipping.textContent = formatSom(fee);
        if (shippingLabel) shippingLabel.textContent = selected?.textContent || (courier ? "Доставка курьером" : "Самовывоз");
        if (total) total.textContent = formatSom(Number(total.dataset.totalTyiyn || 0) + fee);
        if (address) address.required = courier;
      };
      delivery.addEventListener("change", updateShipping);
      updateShipping();
    }
  }
  setup();
  document.body.addEventListener("htmx:configRequest", (event) => {
    const parameters = event.detail?.parameters;
    if (!parameters) return;
    for (const name of ["min_price", "max_price"]) {
      if (parameters[name] === "") delete parameters[name];
    }
  });
  document.body.addEventListener("htmx:afterSwap", (event) => setup(event.detail?.target || document));
  document.querySelectorAll(".mobile-nav__panel a").forEach((link) => {
    link.addEventListener("click", () => {
      const menu = link.closest("details");
      if (menu) menu.open = false;
    });
  });
})();
