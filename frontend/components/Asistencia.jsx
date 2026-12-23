"use client";

import Link from "next/link";
import { BLOQUE, diaSemana, esFecha, mesDe, nombrePeriodo } from "../lib/asistencia";
import { fmtCorta } from "../lib/torneos";

/** Lo que comparten «Por periodo» y «Por persona» de Asistencia. */

/** El mes con sus flechas y las dos fechas para afinar. */
export function Periodo({ periodo, setPeriodo, children }) {
  // Al mover una punta más allá de la otra, las dos se quedan en ese día.
  const desde = (v) => esFecha(v) && setPeriodo((p) => ({ desde: v, hasta: p.hasta < v ? v : p.hasta }));
  const hasta = (v) => esFecha(v) && setPeriodo((p) => ({ desde: p.desde > v ? v : p.desde, hasta: v }));
  return (
    <div className="as-periodo">
      <div className="as-mes">
        <button type="button" className="fd-flecha" aria-label="Mes anterior" onClick={() => setPeriodo((p) => mesDe(p.desde, -1))}>‹</button>
        <b>{nombrePeriodo(periodo)}</b>
        <button type="button" className="fd-flecha" aria-label="Mes siguiente" onClick={() => setPeriodo((p) => mesDe(p.desde, 1))}>›</button>
      </div>
      <div className="as-fechas">
        <label>Del <input type="date" value={periodo.desde} onChange={(e) => desde(e.target.value)} /></label>
        <label>al <input type="date" value={periodo.hasta} onChange={(e) => hasta(e.target.value)} /></label>
      </div>
      {children}
    </div>
  );
}

const ESTADO_J = { ENTRENA: ["ok", "Entrena"], FALTA: ["bad", "Falta"], SIN_PISTA: ["pend", "Sin pista"] };
const ESTADO_E = { DA_CLASE: ["ok", "Da clase"], NO_ESTA: ["bad", "No está"], SIN_PISTA: ["info", "Libre"] };

/** Una sesión de un jugador o una clase de un entrenador, en una línea. */
export function Sesion({ s, deEntrenador }) {
  const [tono, texto] = (deEntrenador ? ESTADO_E : ESTADO_J)[s.estado];
  const pista = deEntrenador ? s.pistas : s.pista;
  const partes = deEntrenador
    ? [pista && `pista ${pista}`, s.estado === "DA_CLASE" && `${s.jugadores} ${s.jugadores === 1 ? "jugador" : "jugadores"}`, s.motivo]
    : [pista && `${s.sede ? `${s.sede}, ` : ""}pista ${pista}`, s.entrenador, s.motivo, s.nota, s.tardia && "avisada tarde",
      s.apuntada_por && `la apuntó ${s.apuntada_por}`];
  return (
    <li>
      <Link href={`/asistencia/dia?fecha=${s.fecha}`} className="as-fecha">
        {diaSemana(s.fecha).slice(0, 3)} {fmtCorta(s.fecha)}
      </Link>
      <span className="as-franja">
        {s.hora_inicio ? `${s.turno} · ${s.hora_inicio}–${s.hora_fin}` : BLOQUE[s.bloque]}
      </span>
      <span><span className={`res-chip ${tono}`}>{texto}</span></span>
      <span className="as-detalle-txt">{partes.filter(Boolean).join(" · ")}</span>
    </li>
  );
}
