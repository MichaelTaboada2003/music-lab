// ============================================================
// dropdown.js — mejora visual para <select> nativos.
//
// Los <option> de un <select> nativo son un widget del sistema operativo que
// ignora casi cualquier estilo. Este módulo esconde el <select> real (que sigue
// siendo la fuente de verdad para su .value y su evento 'change') y superpone un
// desplegable propio con el patrón ARIA "combobox + listbox".
//
// Teclado: ↓/↑/Enter/Espacio abren; con el panel abierto, flechas, Inicio, Fin y
// escribir para buscar. En listas largas aparece un buscador.
//
// Uso:
//   import { enhanceSelect } from "./dropdown.js";
//   enhanceSelect(document.getElementById("miSelect"));
// ============================================================

import { normalizeText } from "./format.js";

const SEARCH_FROM = 10; // a partir de cuántas opciones compensa un buscador
let counter = 0;

export function enhanceSelect(sel) {
  if (!sel || sel.dataset.enhanced === "1") return;
  sel.dataset.enhanced = "1";
  const uid = `dropdown-${++counter}`;

  // Wrapper que ocupa el espacio original del select para no romper el layout.
  const wrapper = document.createElement("div");
  wrapper.className = "select-custom";
  sel.parentNode.insertBefore(wrapper, sel);
  wrapper.appendChild(sel);
  sel.classList.add("select-hidden");
  sel.tabIndex = -1;
  sel.setAttribute("aria-hidden", "true");

  const button = document.createElement("button");
  button.type = "button";
  button.className = "select-button";
  button.id = `${uid}-button`;
  button.setAttribute("aria-haspopup", "listbox");
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-controls", `${uid}-list`);
  wrapper.appendChild(button);

  // El nombre accesible sale de la <label> del select original.
  const label = sel.labels?.[0];
  if (label) {
    label.id ||= `${uid}-label`;
    button.setAttribute("aria-labelledby", `${label.id} ${button.id}`);
    label.addEventListener("click", (event) => { event.preventDefault(); button.focus(); });
  } else if (sel.getAttribute("aria-label")) {
    button.setAttribute("aria-label", sel.getAttribute("aria-label"));
  }

  const panel = document.createElement("div");
  panel.className = "select-panel";
  panel.hidden = true;
  const search = document.createElement("input");
  search.type = "search";
  search.className = "select-search";
  search.placeholder = "Buscar…";
  search.autocomplete = "off";
  search.setAttribute("aria-label", "Filtrar opciones");
  search.setAttribute("aria-controls", `${uid}-list`);
  const list = document.createElement("div");
  list.className = "select-list";
  list.id = `${uid}-list`;
  list.setAttribute("role", "listbox");
  const empty = document.createElement("div");
  empty.className = "select-empty";
  empty.textContent = "Sin coincidencias";
  empty.hidden = true;
  panel.append(search, list, empty);
  wrapper.appendChild(panel);

  let hovered = -1;
  let typed = "";
  let typedTimer = null;

  const items = () => [...list.children];
  const visible = () => items().filter((item) => !item.hidden);

  function render() {
    const current = sel.options[sel.selectedIndex];
    button.textContent = current ? current.textContent : "—";
    button.title = button.textContent;
    button.disabled = sel.disabled || sel.options.length === 0;
    list.replaceChildren(...Array.from(sel.options).map((option, index) => {
      const item = document.createElement("div");
      item.className = "select-item" + (index === sel.selectedIndex ? " selected" : "");
      item.id = `${uid}-option-${index}`;
      item.dataset.index = index;
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", String(index === sel.selectedIndex));
      item.textContent = option.textContent;
      item.title = option.textContent;
      return item;
    }));
    search.hidden = sel.options.length < SEARCH_FROM;
    if (!panel.hidden) filter();
  }

  function selectIndex(index) {
    if (index < 0 || index >= sel.options.length) return;
    const changed = sel.selectedIndex !== index;
    sel.selectedIndex = index;
    close({ focus: true });
    if (changed) sel.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function setHovered(index, { scroll = true } = {}) {
    hovered = index;
    const owner = search.hidden ? button : search;
    owner.removeAttribute("aria-activedescendant");
    items().forEach((item) => {
      const on = Number(item.dataset.index) === index;
      item.classList.toggle("hover", on);
      if (!on) return;
      owner.setAttribute("aria-activedescendant", item.id);
      if (scroll) item.scrollIntoView({ block: "nearest" });
    });
  }

  function filter() {
    const words = normalizeText(search.value).split(/\s+/).filter(Boolean);
    items().forEach((item) => {
      const text = normalizeText(item.textContent);
      item.hidden = !words.every((word) => text.includes(word));
    });
    const matches = visible();
    empty.hidden = matches.length > 0;
    if (!matches.some((item) => Number(item.dataset.index) === hovered)) {
      setHovered(matches.length ? Number(matches[0].dataset.index) : -1);
    }
  }

  function open() {
    if (!panel.hidden || button.disabled) return;
    document.querySelectorAll(".select-custom.open").forEach((other) => {
      if (other !== wrapper) other.dispatchEvent(new Event("close-me"));
    });
    search.value = "";
    panel.hidden = false;
    wrapper.classList.add("open");
    button.setAttribute("aria-expanded", "true");
    // Cerca del borde inferior se abre hacia arriba para no quedar cortado.
    const rect = button.getBoundingClientRect();
    const below = window.innerHeight - rect.bottom;
    wrapper.classList.toggle("opens-up", below < panel.offsetHeight + 16 && rect.top > below);
    filter();
    setHovered(sel.selectedIndex);
    // En táctil el buscador abriría el teclado y taparía la lista.
    if (!search.hidden && window.matchMedia("(hover: hover)").matches) search.focus({ preventScroll: true });
    document.addEventListener("pointerdown", handleOutside, true);
  }

  function close({ focus = false } = {}) {
    if (panel.hidden) return;
    panel.hidden = true;
    wrapper.classList.remove("open", "opens-up");
    button.setAttribute("aria-expanded", "false");
    button.removeAttribute("aria-activedescendant");
    document.removeEventListener("pointerdown", handleOutside, true);
    if (focus) button.focus({ preventScroll: true });
  }

  function handleOutside(event) {
    if (!wrapper.contains(event.target)) close();
  }

  function move(delta) {
    const options = visible();
    if (!options.length) return;
    const at = options.findIndex((item) => Number(item.dataset.index) === hovered);
    const next = Math.min(options.length - 1, Math.max(0, at + delta));
    setHovered(Number(options[next].dataset.index));
  }

  /** Escribir sobre el botón salta a la opción que empieza así. */
  function typeAhead(key) {
    clearTimeout(typedTimer);
    typedTimer = setTimeout(() => { typed = ""; }, 700);
    typed += normalizeText(key);
    const match = items().find((item) => normalizeText(item.textContent).startsWith(typed));
    if (!match) return;
    if (panel.hidden) selectIndex(Number(match.dataset.index));
    else setHovered(Number(match.dataset.index));
  }

  wrapper.addEventListener("keydown", (event) => {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const inSearch = event.target === search;
    const handled = () => { event.preventDefault(); event.stopPropagation(); };
    if (panel.hidden) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) { handled(); open(); }
      else if (event.key.length === 1) { event.stopPropagation(); typeAhead(event.key); }
      return;
    }
    if (event.key === "Escape") { handled(); close({ focus: true }); }
    else if (event.key === "ArrowDown") { handled(); move(1); }
    else if (event.key === "ArrowUp") { handled(); move(-1); }
    else if (event.key === "PageDown") { handled(); move(8); }
    else if (event.key === "PageUp") { handled(); move(-8); }
    else if (event.key === "Home" && !inSearch) { handled(); move(-Infinity); }
    else if (event.key === "End" && !inSearch) { handled(); move(Infinity); }
    else if (event.key === "Enter" || (event.key === " " && !inSearch)) { handled(); selectIndex(hovered); }
    else if (event.key === "Tab") close();
    else if (!inSearch && event.key.length === 1) { event.stopPropagation(); typeAhead(event.key); }
  });

  wrapper.addEventListener("close-me", () => close());
  button.addEventListener("click", () => (panel.hidden ? open() : close()));
  search.addEventListener("input", filter);
  list.addEventListener("click", (event) => {
    const item = event.target.closest(".select-item");
    if (item) selectIndex(Number(item.dataset.index));
  });
  list.addEventListener("pointermove", (event) => {
    const item = event.target.closest(".select-item");
    if (item && Number(item.dataset.index) !== hovered) setHovered(Number(item.dataset.index), { scroll: false });
  });

  // Asignar sel.value desde código no dispara eventos: se refleja igualmente.
  const native = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  Object.defineProperty(sel, "value", {
    configurable: true,
    get: () => native.get.call(sel),
    set: (value) => { native.set.call(sel, value); render(); },
  });
  sel.addEventListener("change", render);
  // Repoblar o deshabilitar el <select> desde cualquier módulo se refleja solo.
  new MutationObserver(render).observe(sel, {
    childList: true, attributes: true, attributeFilter: ["disabled"],
  });

  render();
}
