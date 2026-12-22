"use client";

import { useState } from "react";
import { cambiarFormatoEvaluacion, cambiarFormatoFisica } from "../lib/api";
import { confirmar } from "../lib/preguntar";

const TIPOS = [["NOTAS", "Con notas"], ["TEXTO", "De texto"]];

/**
 * El grupo amarillo elige cómo evalúa (22/12/2026): con notas o con un texto
 * libre, mientras la evaluación está a medias. Lo guardado en el otro tipo no
 * se borra: si se vuelve, sigue ahí.
 */
export default function TipoInforme({ evaluacion: ev, parte, onCambio }) {
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  if (!ev.elige_formato || !ev.puede_editar) return null;

  async function elegir(formato) {
    if (formato === ev.formato) return;
    // El asistente de notas guarda al pulsar «Siguiente»; el de texto, solo.
    if (ev.formato === "NOTAS" && !await confirmar(
      "¿Pasar a informe de texto? Las notas de los pasos ya guardados se conservan por si vuelves, pero no salen en el informe. Lo que no hayas guardado en este paso se pierde.")) return;
    setOcupado(true); setError("");
    try {
      onCambio(await (parte === "fisica" ? cambiarFormatoFisica : cambiarFormatoEvaluacion)(ev.id, formato));
    } catch (e) { setError(e.message); }
    setOcupado(false);
  }

  return (
    <div className="eval-tipo">
      <span id="eval-tipo-lbl">Tipo de informe</span>
      <div className="tabs-inv" role="radiogroup" aria-labelledby="eval-tipo-lbl">
        {TIPOS.map(([k, t]) => (
          <button key={k} type="button" role="radio" aria-checked={ev.formato === k} disabled={ocupado}
            className={`chip${ev.formato === k ? " on" : ""}`} onClick={() => elegir(k)}>{t}</button>
        ))}
      </div>
      {error && <p className="err" role="alert">{error}</p>}
    </div>
  );
}
