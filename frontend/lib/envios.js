// A quién va cada cosa (18/12/2026): a los padres, al jugador o a los dos. En
// la ficha están los contactos de los padres y los del jugador; los informes y
// los calendarios se eligen por separado y, si nadie elige, van a los padres.
export const A_QUIEN = [
  { value: "PADRES", label: "A los padres" },
  { value: "JUGADOR", label: "Al jugador" },
  { value: "AMBOS", label: "A los padres y al jugador" },
];

const FAMILIA = { email: "", quien: "Familia" };
const JUGADOR = { email: "", quien: "Jugador" };

/** Las filas para escribir los correos cuando la ficha no tiene ninguno. */
export const filasVacias = (a) => (a === "JUGADOR" ? [JUGADOR] : a === "AMBOS" ? [FAMILIA, JUGADOR] : [FAMILIA]);

export const correoDe = (a) => (a === "JUGADOR" ? "correo del jugador" : "correo de la familia");

/** La siguiente fila que se puede añadir, o null si ya están todas: dos de los padres y uno del jugador. */
export function otraFila(a, filas) {
  const delJugador = filas.filter((d) => d.quien === "Jugador").length;
  if (a !== "JUGADOR" && filas.length - delJugador < 2) return FAMILIA;
  return a !== "PADRES" && !delJugador ? JUGADOR : null;
}
