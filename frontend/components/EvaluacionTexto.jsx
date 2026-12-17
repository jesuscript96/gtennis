"use client";

import { useRef, useState } from "react";
import {
  formatearEvaluacion, formatearEvaluacionFisica, guardarEvaluacion, guardarEvaluacionFisica,
  terminarEvaluacion, terminarEvaluacionFisica,
} from "../lib/api";
import { fmtLarga } from "../lib/torneos";
import { confirmar } from "../lib/preguntar";

const API = {
  tenis: { guardar: guardarEvaluacion, formatear: formatearEvaluacion, terminar: terminarEvaluacion },
  fisica: { guardar: guardarEvaluacionFisica, formatear: formatearEvaluacionFisica, terminar: terminarEvaluacionFisica },
};

const AYUDA = {
  tenis: "Cuenta con tus palabras lo que quieras decir del jugador: cómo juega, en qué ha mejorado, qué tiene que trabajar, cómo compite…",
  fisica: "Cuenta con tus palabras cómo está físicamente: en qué ha mejorado, qué tiene que trabajar, molestias o lesiones…",
};

const parrafos = (texto) => (texto || "").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);

/** Los apartados de un informe de texto, para leerlos. */
export function InformeTexto({ apartados }) {
  const llenos = (apartados || []).filter((a) => (a.texto || "").trim());
  if (!llenos.length) return <p className="eval-nota">Todavía no hay texto pasado a limpio.</p>;
  return (
    <div className="eval-informe">
      <section className="card eval-informe-bloque eval-texto-informe">
        {llenos.map((a, i) => (
          <div key={i} className="eval-apartado">
            {a.titulo && <h2>{a.titulo}</h2>}
            {parrafos(a.texto).map((p, j) => <p key={j}>{p}</p>)}
          </div>
        ))}
      </section>
    </div>
  );
}

/**
 * El informe de texto (grupo amarillo, 03/12/2026): el evaluador escribe o
 * dicta lo que quiere contar, Claude lo pasa a limpio en apartados sin añadir
 * nada, y él lo revisa y retoca antes de terminar. Su texto se guarda al salir
 * del cuadro; lo retocado, al salir de cada apartado.
 */
export default function EvaluacionTexto({ evaluacion, parte, ia, onCambio, onTerminada }) {
  const api = API[parte];
  const [ev, setEv] = useState(evaluacion);
  const [texto, setTexto] = useState(evaluacion.texto_original || "");
  const [apartados, setApartados] = useState(evaluacion.texto || []);
  const [cambiados, setCambiados] = useState(false);
  const [ocupado, setOcupado] = useState("");
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");

  // Las peticiones van en fila: el guardado del cuadro al perder el foco
  // (al pulsar un botón) termina antes de pasar a limpio o de terminar.
  const cola = useRef(Promise.resolve());
  const enCola = (fn) => {
    const p = cola.current.then(fn, fn);
    cola.current = p.catch(() => {});
    return p;
  };

  const actualizar = (nuevo) => { setEv(nuevo); onCambio?.(nuevo); };
  const hayLimpio = apartados.some((a) => (a.texto || "").trim());
  // Lo pasado a limpio sale del texto que hay ahora en el cuadro.
  const alDia = hayLimpio && texto.trim() === (ev.texto_base || "");

  async function guardarTexto() {
    if (texto.trim() === (ev.texto_original || "")) return;
    try { actualizar(await enCola(() => api.guardar(ev.id, { texto_original: texto }))); } catch (e) { setError(e.message); }
  }

  async function guardarApartados(lista = apartados) {
    const nuevo = await enCola(() => api.guardar(ev.id, { texto: lista }));
    actualizar(nuevo);
    setCambiados(false);
  }

  async function pasarALimpio() {
    if (hayLimpio && !await confirmar("Se vuelve a pasar a limpio tu texto y se sustituye lo de abajo, con los retoques que le hayas hecho. ¿Seguir?")) return;
    setOcupado("formatear"); setError(""); setAviso("");
    try {
      const { aviso: a, ...nuevo } = await enCola(() => api.formatear(ev.id, texto));
      actualizar(nuevo);
      setTexto(nuevo.texto_original);
      setApartados(nuevo.texto);
      setCambiados(false);
      setAviso(a || "");
    } catch (e) { setError(e.message); }
    setOcupado("");
  }

  function cambia(i, campo, valor) {
    setApartados((xs) => xs.map((a, j) => (j === i ? { ...a, [campo]: valor } : a)));
    setCambiados(true);
  }

  async function quita(i) {
    const lista = apartados.filter((_, j) => j !== i);
    setApartados(lista);
    try { await guardarApartados(lista); } catch (e) { setError(e.message); }
  }

  async function alSalir() {
    if (!cambiados) return;
    try { await guardarApartados(); } catch (e) { setError(e.message); }
  }

  async function terminar() {
    setOcupado("terminar"); setError("");
    try {
      if (cambiados) await guardarApartados();
      // eslint-disable-next-line no-unused-vars
      const { avisos, ...nuevo } = await enCola(() => api.terminar(ev.id));
      actualizar(nuevo);
      onTerminada(nuevo);
    } catch (e) { setError(e.message); }
    setOcupado("");
  }

  const mensajes = (
    <>
      {aviso && <p className="eval-aviso" role="status">{aviso}</p>}
      {error && <p className="err" role="alert">{error}</p>}
    </>
  );

  return (
    <div className="eval-asistente">
      <p className="eval-cabecera">
        Informe{parte === "fisica" ? " físico" : ""}: <b>{ev.jugador_nombre}</b> — {fmtLarga(ev.fecha)}
      </p>

      <div className="card eval-paso">
        <h2>{parte === "fisica" ? "Tu valoración física" : "Tu valoración"}</h2>
        <p className="eval-nota">
          {AYUDA[parte]} {ia
            ? "La IA lo pasará a limpio en apartados, sin añadir nada que no digas."
            : "La IA no está activada: quedará tal como lo escribas."}
        </p>
        <textarea className="eval-texto-libre" rows={12} value={texto} aria-label="Tu valoración"
          placeholder="Escribe o dicta con el micrófono del teclado…"
          onChange={(e) => setTexto(e.target.value)} onBlur={guardarTexto} />
        {!hayLimpio && mensajes}
        <div className="eval-pie">
          <button type="button" className={alDia ? "btn ghost" : "btn"} disabled={!!ocupado || !texto.trim()}
            onClick={pasarALimpio}>
            {ocupado === "formatear" ? "Pasando a limpio…"
              : hayLimpio ? "Volver a pasar a limpio" : ia ? "Pasar a limpio" : "Siguiente"}
          </button>
        </div>
      </div>

      {hayLimpio && (
        <div className="card eval-paso">
          <h2>Así queda en el informe</h2>
          <p className="eval-nota">
            Revísalo y retócalo si hace falta. Los párrafos se separan con una línea en blanco; el título de cada
            apartado es opcional.
          </p>
          {!alDia && (
            <p className="eval-aviso" role="alert">
              Has cambiado tu texto después de pasarlo a limpio: vuelve a pasarlo a limpio para que el informe lo recoja.
            </p>
          )}
          {apartados.map((a, i) => (
            <div key={i} className="eval-apartado-edit">
              <div className="eval-apartado-cab">
                <input type="text" value={a.titulo} maxLength={120} placeholder="Título (opcional)"
                  aria-label={`Título del apartado ${i + 1}`}
                  onChange={(e) => cambia(i, "titulo", e.target.value)} onBlur={alSalir} />
                {apartados.length > 1 && (
                  <button type="button" className="btn ghost sm" disabled={!!ocupado} onClick={() => quita(i)}>
                    Quitar
                  </button>
                )}
              </div>
              <textarea rows={Math.min(14, Math.max(4, Math.ceil((a.texto || "").length / 50) + 1))} value={a.texto}
                aria-label={`Texto del apartado ${i + 1}`}
                onChange={(e) => cambia(i, "texto", e.target.value)} onBlur={alSalir} />
            </div>
          ))}
          {mensajes}
          <div className="eval-pie">
            <button type="button" className="btn" disabled={!!ocupado || !alDia} onClick={terminar}>
              {ocupado === "terminar" ? "Guardando…" : ev.estado === "TERMINADA" ? "Guardar cambios" : "Terminar"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
