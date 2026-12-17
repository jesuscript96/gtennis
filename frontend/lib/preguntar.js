"use client";

/**
 * Las ventanas de la aplicación, en lugar de las del navegador (confirm,
 * alert, prompt). Esas no las ven los asistentes de IA que manejan la web
 * —pulsaban «Quitar falta» y no pasaba nada— y en Safari del Mac a Iván no le
 * respondía «Aceptar» al rehacer (17/12/2026). Estas son botones normales de
 * la página; Intro acepta y Esc cancela, como antes.
 */

let cuantas = 0;

/**
 * Una pregunta con varias respuestas, en una ventana encima de la página.
 * Devuelve el `valor` de la opción elegida, o null si se cierra. Con `campo`,
 * lleva una casilla de texto y la opción de `valor: true` devuelve lo escrito.
 * No depende de React: se llama también desde lib/api.
 */
export function preguntar({ titulo, texto = "", lista = [], opciones, campo = null }) {
  return new Promise((resolver) => {
    const fondo = document.createElement("div");
    fondo.className = "pregunta-fondo";
    const caja = document.createElement("div");
    caja.className = "pregunta-caja";
    caja.setAttribute("role", "dialog");
    caja.setAttribute("aria-modal", "true");
    const h = document.createElement("h3");
    h.id = `pregunta-${++cuantas}`;
    caja.setAttribute("aria-labelledby", h.id);
    h.textContent = titulo;
    caja.appendChild(h);
    if (texto) {
      const p = document.createElement("p");
      p.textContent = texto;
      caja.appendChild(p);
    }
    if (lista.length) {
      const ul = document.createElement("ul");
      for (const linea of lista) {
        const li = document.createElement("li");
        li.textContent = linea;
        ul.appendChild(li);
      }
      caja.appendChild(ul);
    }
    let casilla = null;
    if (campo) {
      casilla = document.createElement("input");
      casilla.type = "text";
      casilla.className = "pregunta-campo";
      casilla.value = campo.valor || "";
      casilla.setAttribute("aria-label", campo.etiqueta || titulo);
      casilla.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); cerrar(casilla.value); }
      });
      caja.appendChild(casilla);
    }
    const botones = document.createElement("div");
    botones.className = "pregunta-botones";
    const cerrar = (valor) => {
      document.removeEventListener("keydown", tecla);
      fondo.remove();
      resolver(valor);
    };
    const tecla = (e) => { if (e.key === "Escape") cerrar(null); };
    for (const o of opciones) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = `btn${o.tipo ? " " + o.tipo : ""}`;
      b.textContent = o.texto;
      if (o.ayuda) b.title = o.ayuda;
      b.onclick = () => cerrar(casilla && o.valor === true ? casilla.value : o.valor);
      botones.appendChild(b);
    }
    caja.appendChild(botones);
    fondo.appendChild(caja);
    fondo.addEventListener("click", (e) => { if (e.target === fondo) cerrar(null); });
    document.addEventListener("keydown", tecla);
    document.body.appendChild(fondo);
    (casilla || botones.querySelector("button"))?.focus();
  });
}

// Un texto de varios párrafos: el primero de título y el resto debajo.
function partir(texto) {
  const [titulo, ...resto] = String(texto).split("\n\n");
  return { titulo, texto: resto.join("\n\n") };
}

/** Lo que era window.confirm: true si se pulsa «Aceptar» (o lo que diga `si`). */
export async function confirmar(texto, { si = "Aceptar", no = "Cancelar" } = {}) {
  const r = await preguntar({
    ...partir(texto),
    opciones: [{ valor: true, texto: si }, { valor: false, texto: no, tipo: "ghost" }],
  });
  return r === true;
}

/** Lo que era window.alert. */
export async function avisar(texto) {
  await preguntar({ ...partir(texto), opciones: [{ valor: true, texto: "Aceptar" }] });
}

/** Lo que era window.prompt: lo escrito, o null si se cancela. */
export async function pedirTexto(texto, valor = "") {
  const r = await preguntar({
    ...partir(texto),
    campo: { valor },
    opciones: [{ valor: true, texto: "Aceptar" }, { valor: null, texto: "Cancelar", tipo: "ghost" }],
  });
  return typeof r === "string" ? r : null;
}
