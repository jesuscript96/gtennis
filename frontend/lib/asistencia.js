// Registro de asistencia (18/12/2026): lo que pasó cada día de entreno.
import { MESES, fmtCorta } from "./torneos";

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
const deIso = (s) => { const [a, m, d] = s.split("-").map(Number); return new Date(a, m - 1, d); };
const iso = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export const esFecha = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s || "") && !Number.isNaN(deIso(s).getTime());
export const diaSemana = (s) => DIAS[deIso(s).getDay()];

/** El mes de una fecha, entero: { desde, hasta }. `n` meses antes o después. */
export function mesDe(s, n = 0) {
  const d = deIso(s);
  return {
    desde: iso(new Date(d.getFullYear(), d.getMonth() + n, 1)),
    hasta: iso(new Date(d.getFullYear(), d.getMonth() + n + 1, 0)),
  };
}

/** «Noviembre de 2026» si el periodo es un mes justo; si no, las dos fechas. */
export function nombrePeriodo({ desde, hasta }) {
  const m = mesDe(desde);
  if (m.desde === desde && m.hasta === hasta) {
    const [a, mes] = desde.split("-").map(Number);
    return `${MESES[mes - 1][0].toUpperCase()}${MESES[mes - 1].slice(1)} de ${a}`;
  }
  const anio = (s) => (desde.slice(0, 4) === hasta.slice(0, 4) ? "" : ` ${s.slice(0, 4)}`);
  return `${fmtCorta(desde)}${anio(desde)} – ${fmtCorta(hasta)} ${hasta.slice(0, 4)}`;
}

export const SIN_ENTRENO = { DIA: "todo el día", MANANA: "por la mañana", TARDE: "por la tarde" };
export const BLOQUE = { MANANA: "Mañana", TARDE: "Tarde" };

/** «75,5 h». */
export const horas = (minutos) =>
  `${(minutos / 60).toLocaleString("es-ES", { maximumFractionDigits: 2 })} h`;

/** «Torneo 8, Lesión 2». */
export const listaMotivos = (m) => Object.entries(m).map(([k, n]) => `${k} ${n}`).join(", ");

/** La temporada: del 1 de septiembre a hoy. */
export function temporadaDe(hoy) {
  const [a, m] = hoy.split("-").map(Number);
  return { desde: `${m >= 9 ? a : a - 1}-09-01`, hasta: hoy };
}

/** «8 dic (Inmaculada), 24 dic por la tarde». */
export const listaFestivos = (l) => l.map((f) =>
  `${fmtCorta(f.fecha)}${f.ambito === "DIA" ? "" : ` ${SIN_ENTRENO[f.ambito]}`}${f.nombre ? ` (${f.nombre})` : ""}`).join(", ");

/** La página de alguien; sin ficha va por su nombre. */
export const enlacePersona = ({ tipo, id, nombre }) =>
  `/asistencia/persona?${new URLSearchParams(id ? { [tipo]: id } : { [tipo]: "", nombre })}`;

/** Los meses de un periodo, con sus semanas de lunes a domingo:
 * [{ mes: "2026-11", nombre, dias: [null, …, "2026-11-01", …] }]. */
export function mesesDe({ desde, hasta }) {
  const out = [];
  for (let m = mesDe(desde); m.desde <= hasta; m = mesDe(m.desde, 1)) {
    const [a, mes, ultimo] = m.hasta.split("-").map(Number);
    const hueco = (deIso(m.desde).getDay() + 6) % 7;
    out.push({
      mes: m.desde.slice(0, 7), nombre: nombrePeriodo(m),
      dias: [...Array(hueco).fill(null), ...Array.from({ length: ultimo }, (_, i) => iso(new Date(a, mes - 1, i + 1)))],
    });
  }
  return out;
}
