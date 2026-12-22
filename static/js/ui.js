// ============================================================
// ui.js — piezas de interfaz compartidas, sin dependencias:
//   · aviso breve con acción opcional ("Deshacer")
//   · botón de dos pasos para acciones destructivas
//   · un solo sonido a la vez en toda la aplicación
// ============================================================

export function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// ---- Aviso breve -------------------------------------------------------------

const toast = document.getElementById("appToast");
let toastTimer = null;

/** Muestra un aviso. Con `action` ({ label, run }) añade un botón y espera más. */
export function showToast(message, { action } = {}) {
  if (!toast) return;
  clearTimeout(toastTimer);
  toast.replaceChildren(el("span", "", message));
  if (action) {
    const button = el("button", "", action.label);
    button.type = "button";
    button.addEventListener("click", async () => {
      toast.classList.remove("is-visible");
      try {
        await action.run();
      } catch (error) {
        showToast(`No se pudo completar: ${error.message}`);
      }
    });
    toast.appendChild(button);
  }
  toast.classList.toggle("has-action", Boolean(action));
  toast.classList.add("is-visible");
  // Un texto largo necesita más tiempo de lectura.
  const reading = Math.min(6000, 1600 + message.length * 35);
  toastTimer = setTimeout(() => toast.classList.remove("is-visible"), action ? 9000 : reading);
}

// ---- Confirmación en dos pasos -----------------------------------------------

/** El primer clic pide confirmación y el segundo ejecuta. */
export function armConfirm(button, label, action) {
  let timer = null;
  const original = button.innerHTML;
  const reset = () => {
    clearTimeout(timer);
    button.classList.remove("confirming");
    button.innerHTML = original;
    button.dataset.armed = "";
  };
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    if (button.dataset.armed === "1") {
      reset();
      action();
      return;
    }
    button.dataset.armed = "1";
    button.classList.add("confirming");
    button.textContent = label;
    timer = setTimeout(reset, 3200);
  });
  button.addEventListener("blur", reset);
}

// ---- Un solo sonido a la vez ---------------------------------------------------
// Había seis reproductores (principal, recorte, tramo, voz aislada, adelanto y
// video) que podían sonar encima unos de otros.

document.addEventListener("play", (event) => {
  document.querySelectorAll("audio, video").forEach((media) => {
    if (media !== event.target && !media.paused) media.pause();
  });
}, true);

/** Pausa todo salvo el reproductor principal (al cambiar de vista). */
export function pauseSideAudio() {
  document.querySelectorAll("audio:not(#audioPlayer), video").forEach((media) => {
    if (!media.paused) media.pause();
  });
}

// ---- Descarga de un archivo generado por el servidor ---------------------------

export function downloadFrom(url) {
  const link = document.createElement("a");
  link.href = url;
  link.download = "";
  document.body.appendChild(link);
  link.click();
  link.remove();
}
