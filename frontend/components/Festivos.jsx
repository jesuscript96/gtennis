"use client";

// Festivos (22/12/2026): dirección declara un día, una mañana o una tarde y no
// entrena nadie. El motor no coloca a nadie; a mano, desde el cuadrante de ese
// día, sí se puede poner a jugadores y entrenadores.

import { useState } from "react";
import { crearFestivos } from "../lib/api";

export const AMBITOS = [["DIA", "Todo el día"], ["MANANA", "Mañana"], ["TARDE", "Tarde"]];
export const CUANDO = { DIA: "todo el día", MANANA: "por la mañana", TARDE: "por la tarde" };

/** ¿Es festiva esta franja? `f` es el festivo del día, o null. */
export const esFestivo = (f, turno) => Boolean(f && turno && f.bloques?.includes(turno.bloque));

/** La banda de aviso en el cuadrante de un día festivo. */
export function AvisoFestivo({ f, editable, onQuitar }) {
  if (!f) return null;
  return (
    <div className="festivo-banda" role="status">
      <span>
        <b>Festivo {CUANDO[f.ambito]}{f.nombre ? ` · ${f.nombre}` : ""}.</b>{" "}
        El motor no coloca a nadie.
        {editable && " Si alguien viene, ponlo tú desde el banquillo: se queda aunque se rehaga."}
      </span>
      {onQuitar && <button type="button" className="btn ghost sm" onClick={onQuitar}>Quitar festivo</button>}
    </div>
  );
}

/** Un día que aún no se ha generado (30/12/2026): sin esto parecía que toda la
 * academia se había quedado en el banquillo. `cuando`: a qué hora se genera. */
export function AvisoSinGenerar({ cuando, editable }) {
  if (!cuando) return null;
  const d = new Date(cuando);
  const dia = d.toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long", timeZone: "Europe/Madrid" });
  const hora = d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Madrid" });
  return (
    <div className="festivo-banda" role="status">
      <span>
        <b>Este día todavía no se ha generado.</b>{" "}
        Se genera solo el {dia} a las {hora}.
        {editable && " Si lo quieres antes, usa «Rehacer»."}
      </span>
    </div>
  );
}

/** El domingo no le toca a nadie: se pone a mano a quien entrene (30/12/2026). */
export function AvisoDomingo({ editable }) {
  return (
    <div className="festivo-banda" role="status">
      <span>
        <b>El domingo solo se llena a mano.</b>{" "}
        No se genera solo ni cambia al rehacer.
        {editable && " Pon en una pista a quien entrene y después a su entrenador."}
      </span>
    </div>
  );
}

/** Formulario para declarar festivo: un día o varios seguidos. */
export function FormFestivo({ fecha = "", fijarFecha = false, onHecho, onCancelar }) {
  const [desde, setDesde] = useState(fecha);
  const [hasta, setHasta] = useState("");
  const [ambito, setAmbito] = useState("DIA");
  const [nombre, setNombre] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  async function guardar(e) {
    e.preventDefault();
    if (!desde) return setError("Elige el día.");
    setError(null);
    setBusy(true);
    try {
      const r = await crearFestivos({ desde, hasta: hasta || undefined, ambito, nombre });
      if (!r) return; // ha preferido no vaciar el cuadrante
      if (!fijarFecha) { setDesde(""); setHasta(""); }
      setNombre("");
      onHecho?.(r);
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form-nd" onSubmit={guardar}>
      {!fijarFecha && (
        <div className="fila-form">
          <label>Día
            <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} />
          </label>
          <label>Hasta (si son varios días)
            <input type="date" value={hasta} min={desde || undefined} onChange={(e) => setHasta(e.target.value)} />
          </label>
        </div>
      )}
      <div className="bloque-ambitos">
        <span className="etiqueta">No se entrena</span>
        <div className="chips-ambito" role="radiogroup" aria-label="No se entrena">
          {AMBITOS.map(([v, t]) => (
            <label key={v} className={`chip-ambito${ambito === v ? " activo" : ""}`}>
              <input type="radio" name="festivo-ambito" checked={ambito === v} onChange={() => setAmbito(v)} />
              {t}
            </label>
          ))}
        </div>
      </div>
      <div className="fila-form">
        <label className="crece">Nombre (opcional)
          <input type="text" value={nombre} maxLength={80} onChange={(e) => setNombre(e.target.value)}
            placeholder="Por ejemplo: Reyes" />
        </label>
      </div>
      {error && <p className="err">{error}</p>}
      <div className="pregunta-botones">
        {onCancelar && <button type="button" className="btn ghost" onClick={onCancelar}>Cancelar</button>}
        <button type="submit" className="btn" disabled={busy}>{busy ? "Guardando…" : "Declarar festivo"}</button>
      </div>
    </form>
  );
}

export function VentanaFestivo({ titulo, onCerrar, ...props }) {
  return (
    <div className="pregunta-fondo" onClick={(e) => { if (e.target === e.currentTarget) onCerrar(); }}>
      <div className="pregunta-caja nd-caja" role="dialog" aria-modal="true" aria-label={titulo}>
        <h3>{titulo}</h3>
        <FormFestivo {...props} fijarFecha onCancelar={onCerrar} />
      </div>
    </div>
  );
}

/** Los que entrenarían en la parte festiva: se arrastran (o se tocan) para
 *  ponerles pista. `chip(p)` pinta a cada uno como en el banquillo. */
export function BanquilloFestivo({ jugadores, chip, className = "bench-col-items" }) {
  if (!jugadores.length) return null;
  return (
    <div className="bench-festivo">
      <div className="bench-title sm">Banquillo · festivo <span className="bench-count">{jugadores.length}</span></div>
      <div className={className}>{jugadores.map(chip)}</div>
    </div>
  );
}
