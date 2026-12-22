"use client";

// A qué satélite se ha ido (22/12/2026). El cuadrante solo dice «Satélites»;
// quien lo toca indica cuál: una vez por mañana (o tarde) y, si hubo dos, pista
// a pista. `AvisoSatelites` lo pide con una ventana, solo por el día de hoy.

import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { getSatelitesPendientes, guardarSatelite } from "../lib/api";
import { puede } from "../lib/perms";
import { fechaTxt } from "./NoDisponibles";

const BLOQUE = { MANANA: "mañana", TARDE: "tarde" };
const mayus = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const hoyIso = () => new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Madrid" });
const OTRO = "__otro__";

/** «Mas Camarena · P2: Sta. Bárbara», o "" si no se ha indicado. */
export function textoSatelite(b) {
  if (!b.nombre) return "";
  const otras = b.pistas.filter((p) => p.nombre && p.nombre !== b.nombre);
  return [b.nombre, ...otras.map((p) => `P${p.numero}: ${p.nombre}`)].join(" · ");
}

function Formulario({ fecha, info, opciones, onHecho, onCerrar, cerrarTxt = "Cancelar" }) {
  const [elegido, setElegido] = useState(info.nombre || "");
  const [otro, setOtro] = useState("");
  const [propias, setPropias] = useState(() => Object.fromEntries(
    info.pistas.filter((p) => p.nombre && p.nombre !== info.nombre).map((p) => [p.id, p.nombre])));
  const [porPista, setPorPista] = useState(Object.keys(propias).length > 0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const nombre = elegido === OTRO ? otro.trim() : elegido;

  async function guardar(borrar = false) {
    if (!borrar && !nombre) { setError(elegido === OTRO ? "Escribe el nombre del satélite." : "Elige el satélite."); return; }
    setError(null);
    setBusy(true);
    try {
      const r = await guardarSatelite({
        fecha, bloque: info.bloque, nombre: borrar ? "" : nombre, pistas: borrar || !porPista ? {} : propias,
      });
      window.dispatchEvent(new Event("gt-satelite"));
      onHecho?.(r);
    } catch (e) {
      setError(String(e.message || e));
      setBusy(false);
    }
  }

  const lista = [...new Set([...opciones, ...(elegido === OTRO && otro.trim() ? [otro.trim()] : [])])];
  return (
    <form onSubmit={(e) => { e.preventDefault(); guardar(); }}>
      <ul className="sat-gente">
        {info.pistas.map((p) => <li key={p.id}><b>P{p.numero}</b> {p.jugadores.join(", ")}</li>)}
      </ul>
      <div className="sat-opciones" role="radiogroup" aria-label="Satélite">
        {[...opciones.map((o) => [o, o]), [OTRO, "Otro…"]].map(([v, t]) => (
          <label key={v} className={`chip-ambito${elegido === v ? " activo" : ""}`}>
            <input type="radio" name="satelite" checked={elegido === v} onChange={() => setElegido(v)} />
            {t}
          </label>
        ))}
      </div>
      {elegido === OTRO && (
        <input className="pregunta-campo" type="text" maxLength={80} value={otro} autoFocus
          aria-label="Nombre del satélite" placeholder="Nombre del satélite" onChange={(e) => setOtro(e.target.value)} />
      )}
      {info.pistas.length > 1 && (porPista ? (
        <div className="sat-pistas">
          <span className="sat-nota">Cambia solo la pista que fue a otro sitio:</span>
          {info.pistas.map((p) => (
            <label key={p.id}>
              <span>P{p.numero}</span>
              <select value={propias[p.id] || ""} onChange={(e) => setPropias({ ...propias, [p.id]: e.target.value })}>
                <option value="">El mismo{nombre ? ` (${nombre})` : ""}</option>
                {lista.filter((o) => o !== nombre).map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            </label>
          ))}
        </div>
      ) : (
        <button type="button" className="link-menor" onClick={() => setPorPista(true)}>Se han usado dos satélites distintos</button>
      ))}
      {error && <p className="err">{error}</p>}
      <div className="pregunta-botones">
        {info.nombre && <button type="button" className="btn ghost sat-borrar" disabled={busy} onClick={() => guardar(true)}>Borrar lo indicado</button>}
        <button type="button" className="btn ghost" disabled={busy} onClick={onCerrar}>{cerrarTxt}</button>
        <button type="submit" className="btn" disabled={busy}>{busy ? "Guardando…" : "Guardar"}</button>
      </div>
    </form>
  );
}

/** La ventana para indicarlo. `info` es un bloque de `satelites.bloques`. */
export function VentanaSatelite({ titulo, texto, ...props }) {
  const { onCerrar } = props;
  const t = titulo || `Satélite · ${fechaTxt(props.fecha)} por la ${BLOQUE[props.info.bloque]}`;
  useEffect(() => {
    const tecla = (e) => { if (e.key === "Escape") onCerrar(); };
    window.addEventListener("keydown", tecla);
    return () => window.removeEventListener("keydown", tecla);
  }, [onCerrar]);
  return (
    <div className="pregunta-fondo">
      <div className="pregunta-caja nd-caja" role="dialog" aria-modal="true" aria-label={t}>
        <h3>{t}</h3>
        {texto && <p>{texto}</p>}
        <Formulario {...props} />
      </div>
    </div>
  );
}

/** En la fila «Satélites» del cuadrante: cuál es, y el botón para indicarlo. */
export function SateliteDelDia({ datos, bloque, editable, onAbrir }) {
  const bloques = (datos?.bloques || []).filter((b) => !bloque || b.bloque === bloque);
  return bloques.map((b) => {
    const txt = textoSatelite(b);
    const cuando = mayus(BLOQUE[b.bloque]);
    if (!editable) return (txt || b.falta_indicar) && (
      <span key={b.bloque} className={`sat-dia${txt ? "" : " falta"}`}>{cuando}: {txt || "satélite sin indicar"}</span>
    );
    return (
      <button key={b.bloque} type="button" className={`sat-dia${b.falta_indicar ? " falta" : ""}`}
        title={b.puesto_por ? `Lo indicó ${b.puesto_por}. Pulsa para cambiarlo.` : "Indicar a qué satélite se va"}
        onClick={() => onAbrir(b)}>
        {cuando}: {txt || "¿qué satélite?"}
      </button>
    );
  });
}

// «Ahora no» lo deja estar un rato: se vuelve a preguntar al abrir la app otra
// vez, o al volver a ella pasada una hora.
const PAUSA_MS = 60 * 60 * 1000;

/** La ventana de hoy, en cualquier pantalla, a quien toca el cuadrante. */
export function AvisoSatelites() {
  const pathname = usePathname();
  const [datos, setDatos] = useState(null);
  const pausa = useRef(0);
  const ultimo = useRef(0);

  const mirar = useCallback(async () => {
    const ahora = Date.now();
    if (!puede("toca_cuadrante") || ahora < pausa.current) return;
    if (ahora - ultimo.current < 60 * 1000) return;
    ultimo.current = ahora;
    try {
      const d = await getSatelitesPendientes();
      // Si ya está abierta con lo mismo no se toca: puede estar eligiendo.
      setDatos((antes) => (antes && JSON.stringify(antes) === JSON.stringify(d) ? antes : d));
    } catch { /* sin conexión: ya se preguntará */ }
  }, []);

  useEffect(() => { mirar(); }, [mirar, pathname]);
  useEffect(() => {
    const visible = () => { if (document.visibilityState === "visible") mirar(); };
    document.addEventListener("visibilitychange", visible);
    return () => document.removeEventListener("visibilitychange", visible);
  }, [mirar]);

  const cerrar = useCallback(() => { pausa.current = Date.now() + PAUSA_MS; setDatos(null); }, []);
  const info = datos?.bloques?.[0];
  if (!info || datos.fecha !== hoyIso()) return null;
  const n = info.jugadores.length;
  return (
    <VentanaSatelite key={`${datos.fecha}-${info.bloque}`} titulo="¿A qué satélite se va hoy?"
      texto={`Hoy por la ${BLOQUE[info.bloque]} ${n === 1 ? "va 1 jugador" : `van ${n} jugadores`} a Satélites y no se ha indicado a cuál.`}
      fecha={datos.fecha} info={info} opciones={datos.opciones} cerrarTxt="Ahora no" onCerrar={cerrar}
      onHecho={() => setDatos((d) => d && { ...d, bloques: d.bloques.slice(1) })} />
  );
}
