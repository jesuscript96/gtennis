// Baja y vuelta de un jugador (30/12/2026). La baja es el último día que
// entrena; la vuelta, el día que vuelve. Comparar el texto ISO basta.
const fmtFecha = (v) => String(v).split("-").reverse().join("/");

export const hoyIso = () => new Date().toLocaleDateString("sv-SE");

const vuelve = (j) => Boolean(j.fecha_baja && j.fecha_vuelta && j.fecha_vuelta > j.fecha_baja);

/** ¿Está hoy de baja? */
export const estaFuera = (j, hoy = hoyIso()) =>
  Boolean(j.fecha_baja && j.fecha_baja < hoy && !(vuelve(j) && j.fecha_vuelta <= hoy));

/** «No entrena · vuelve el …», «Baja el …» o "" si no hay nada que decir. */
export function textoBaja(j, hoy = hoyIso()) {
  if (!j.fecha_baja) return "";
  const vuelta = vuelve(j) ? `, vuelve el ${fmtFecha(j.fecha_vuelta)}` : "";
  if (estaFuera(j, hoy)) return `No entrena${vuelta || ` (baja el ${fmtFecha(j.fecha_baja)})`}`;
  return j.fecha_baja >= hoy ? `Sí, hasta el ${fmtFecha(j.fecha_baja)}${vuelta}` : "";
}
