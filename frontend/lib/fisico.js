// Cuentas de Físico en el navegador (17/12/2026), para enseñar la nota mientras
// se marca. Son las mismas que backend/fisico/calculo.py: lo que se guarda y se
// enseña después lo calcula el servidor.

const FRACCION = { 0: 0, 1: 0.5, 2: 1 };
const LADOS = ["I", "D"];
const redondear = (x) => Math.round(x * 10 + 1e-9) / 10;
const nivel = (v) => (FRACCION[v] !== undefined ? Number(v) : 0);

/** Nota sobre 10 de un test: {nota, I, D} (I y D si tiene ítems por lado). */
export function notaTest(items, marcas = {}) {
  const total = items.reduce((a, i) => a + i.peso, 0);
  if (!total) return null;
  const conLado = items.some((i) => i.por_lado);
  const perdidos = (lado) => items.reduce((a, i) => {
    const m = marcas[i.codigo];
    let n;
    if (i.por_lado) n = nivel(m && typeof m === "object" ? m[lado] : m);
    else n = nivel(m && typeof m === "object" ? Math.max(0, ...Object.values(m).map(nivel)) : m);
    return a + i.peso * FRACCION[n];
  }, 0);
  if (!conLado) return { nota: redondear(10 * (1 - perdidos(null) / total)) };
  const r = Object.fromEntries(LADOS.map((l) => [l, redondear(10 * (1 - perdidos(l) / total))]));
  return { nota: Math.min(r.I, r.D), ...r };
}

/** {tests: {codigo: {nota…}}, global} con los tests que tienen alguna marca. */
export function notasValoracion(catalogo, marcas = {}) {
  const tests = {};
  let suma = 0;
  let pesos = 0;
  for (const t of catalogo) {
    if (!(t.codigo in marcas)) continue;
    const r = notaTest(t.items, marcas[t.codigo]);
    if (!r) continue;
    tests[t.codigo] = r;
    suma += r.nota * t.peso;
    pesos += t.peso;
  }
  return { tests, global: pesos ? redondear(suma / pesos) : null };
}

/** «10:31», «10,31» o «631» → segundos (o null si no se entiende). */
export function segundos(texto) {
  const s = String(texto ?? "").trim().replace(/[,.']/g, ":").replace(/"$/, "");
  if (!s) return null;
  if (s.includes(":")) {
    const [mm, ss = "0"] = s.split(":");
    if (!/^\d+$/.test(mm) || !/^\d+$/.test(ss) || Number(ss) >= 60) return null;
    return Number(mm) * 60 + Number(ss);
  }
  return /^\d+$/.test(s) ? Number(s) : null;
}

export const mmss = (s) => (s == null ? "" : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);

/** Velocidad final de la carrera incremental (km/h). */
export function vam(v0, t, incremento = 1, etapa = 60) {
  const v = Number(v0);
  if (!t || Number.isNaN(v)) return null;
  const completas = Math.floor(t / etapa);
  const resto = t - completas * etapa;
  if (completas === 0) return resto ? redondear((v * resto) / etapa) : null;
  return redondear(v + (completas - 1) * incremento + (incremento * resto) / etapa);
}

export const num = (x, dec = 1) => (x == null || x === "" ? "—"
  : Number(x).toLocaleString("es-ES", { maximumFractionDigits: dec }));

export const dm = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : "");
export const dma = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}` : "");
export const hoyIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Tono de una nota de movilidad para pintarla. */
export const tonoNota = (n) => (n == null ? "" : n >= 8 ? "ok" : n >= 6 ? "pend" : "bad");

export const MARCAS = [
  [0, "No"],
  [1, "Leve"],
  [2, "Marcado"],
];
