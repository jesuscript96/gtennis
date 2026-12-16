"use client";

// Apuntar a varios jugadores a un torneo de una vez (10/12/2026, Sergio:
// «debajo del desplegable de entrenadores un desplegable de jugadores, y que se
// puedan marcar varios a la vez»). Va en cada fila del calendario y en la
// ficha del torneo.
//
// La lista viene del servidor en el orden de Grupos: primero el grupo de quien
// mira, por columnas; luego los otros colores, sin grupo y tardes. Los de baja
// solo salen con «Ver también los de baja» (hay quien está fuera una temporada
// y hay que mandarle el calendario para cuando vuelva).

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { apuntarJugadores, getJugadoresApuntables } from "../lib/api";

const sinTildes = (s) => (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

export default function ApuntarJugadores({ torneoId, yaApuntados = [], onHecho, ayuda = "" }) {
  const [abierto, setAbierto] = useState(false);
  const [lista, setLista] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [marcados, setMarcados] = useState([]);
  const [verBaja, setVerBaja] = useState(false);
  const [notas, setNotas] = useState("");
  const [enviando, setEnviando] = useState(false);
  const caja = useRef(null);
  const buscar = useRef(null);
  // En el escritorio el panel flota pegado al botón (fijo en la ventana): el
  // calendario y la ficha van dentro de tarjetas que recortan lo que sale de
  // ellas, y en el último torneo de la lista no se veía. Se abre hacia arriba
  // si abajo no cabe. En el móvil va dentro de la tarjeta (CSS).
  const [pos, setPos] = useState(null);
  const colocar = useCallback(() => {
    const boton = caja.current?.querySelector(".apj-boton");
    if (!boton || window.matchMedia?.("(max-width: 760px)").matches) { setPos(null); return; }
    const r = boton.getBoundingClientRect();
    const ancho = 340;
    const abajo = window.innerHeight - r.bottom - 12;
    const arriba = r.top - 12;
    const haciaAbajo = abajo >= 420 || abajo >= arriba;
    const hueco = haciaAbajo ? abajo : arriba;
    setPos({
      left: Math.max(8, Math.min(r.left, window.innerWidth - ancho - 12)),
      ...(haciaAbajo ? { top: r.bottom + 6 } : { bottom: window.innerHeight - r.top + 6 }),
      lista: Math.max(120, Math.min(340, hueco - 230)),
    });
  }, []);
  useLayoutEffect(() => {
    if (!abierto) return undefined;
    colocar();
    window.addEventListener("scroll", colocar, true);
    window.addEventListener("resize", colocar);
    return () => {
      window.removeEventListener("scroll", colocar, true);
      window.removeEventListener("resize", colocar);
    };
  }, [abierto, colocar]);

  // La lista se pide al abrir (una vez): con cientos de filas en el
  // calendario no se pide para cada torneo al cargar.
  useEffect(() => {
    if (!abierto || lista) return;
    getJugadoresApuntables(torneoId, true).then(setLista).catch((e) => { setError(e.message); setLista([]); });
  }, [abierto, lista, torneoId]);

  useEffect(() => {
    if (!abierto) return undefined;
    const fuera = (e) => { if (caja.current && !caja.current.contains(e.target)) setAbierto(false); };
    const tecla = (e) => { if (e.key === "Escape") setAbierto(false); };
    document.addEventListener("mousedown", fuera);
    document.addEventListener("touchstart", fuera);
    document.addEventListener("keydown", tecla);
    // En el móvil no: sacaría el teclado tapando la lista.
    if (window.matchMedia?.("(pointer: fine)").matches) buscar.current?.focus();
    return () => {
      document.removeEventListener("mousedown", fuera);
      document.removeEventListener("touchstart", fuera);
      document.removeEventListener("keydown", tecla);
    };
  }, [abierto]);

  const ya = useMemo(() => new Set(yaApuntados), [yaApuntados]);
  const libres = useMemo(() => (lista || []).filter((j) => !ya.has(j.id)), [lista, ya]);
  const hayBajas = libres.some((j) => j.de_baja);
  const vistas = useMemo(() => {
    const t = sinTildes(q.trim());
    // Al escribir su nombre salen también los de baja, sin marcar la casilla
    // (16/12/2026: buscar «Arrow» decía «Nadie con Arrow»). Solo por el nombre:
    // buscar un entrenador no trae a los que ya no entrenan con él.
    return libres.filter((j) => (verBaja || !j.de_baja || marcados.includes(j.id) || (t && sinTildes(j.nombre).includes(t)))
      && (!t || sinTildes(`${j.nombre} ${j.columna} ${j.categoria || ""}`).includes(t)));
  }, [libres, q, verBaja, marcados]);

  const marcado = (id) => marcados.includes(id);
  const alternar = (id) => setMarcados((m) => (m.includes(id) ? m.filter((x) => x !== id) : [...m, id]));

  async function apuntar() {
    if (!marcados.length) return;
    setEnviando(true); setError("");
    try {
      const r = await apuntarJugadores(torneoId, marcados, {
        detalle: notas.trim(), con_baja: marcados.some((id) => lista.find((j) => j.id === id)?.de_baja),
      });
      setMarcados([]); setNotas(""); setAbierto(false);
      onHecho?.(r);
    } catch (e) { setError(e.message); }
    finally { setEnviando(false); }
  }

  // Por secciones (Alto rendimiento, después Competición de tardes y, al
  // final, los de baja) y, dentro, por grupos. Cada grupo va en su caja: su
  // cabecera se queda arriba al bajar solo mientras se ven sus jugadores.
  const secciones = [];
  for (const j of vistas) {
    let sec = secciones[secciones.length - 1];
    if (!sec || sec.clave !== j.seccion) {
      sec = { clave: j.seccion, nombre: j.seccion_nombre, grupos: [] };
      secciones.push(sec);
    }
    let g = sec.grupos[sec.grupos.length - 1];
    if (!g || g.clave !== j.grupo) {
      g = { clave: j.grupo, nombre: j.grupo_nombre, color: j.color, suyo: j.suyo, filas: [] };
      sec.grupos.push(g);
    }
    g.filas.push(j);
  }
  const fila = (j) => (
    <label key={j.id} className={`selmul-op apj-op${marcado(j.id) ? " si" : ""}${j.de_baja ? " baja" : ""}`}
      role="option" aria-selected={marcado(j.id)}>
      <input type="checkbox" checked={marcado(j.id)} onChange={() => alternar(j.id)} />
      <span className="selmul-caja" aria-hidden="true">
        <svg width="11" height="11" viewBox="0 0 12 12"><path d="M2.5 6.2 5 8.6l4.6-5.2" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
      </span>
      <span className="selmul-etq">
        {j.nombre}
        <small className="apj-det">
          {[j.columna, j.categoria || "sin fecha de nacimiento"].filter(Boolean).join(" · ")}
        </small>
      </span>
    </label>
  );
  const filas = secciones.map((sec) => (
    <div key={sec.clave} className="apj-sec">
      <div className={`apj-seccion apj-seccion-${sec.clave}`}>{sec.nombre}</div>
      {sec.grupos.map((g) => (
        <div key={g.clave} className="apj-bloque">
          {g.nombre && (
            <div className={`apj-grupo${g.color ? ` color-${g.color}` : ""}`}>
              {g.color && <span className="apj-punto" aria-hidden="true" />}
              {g.nombre}{g.suyo && <span className="apj-tuyo">tu grupo</span>}
            </div>
          )}
          {g.filas.map(fila)}
        </div>
      ))}
    </div>
  ));

  const n = marcados.length;
  return (
    <div className={`selmul apj${abierto ? " abierto" : ""}${n ? " con-valor" : ""}`} ref={caja}>
      <button type="button" className="selmul-boton apj-boton" aria-haspopup="listbox" aria-expanded={abierto}
        onClick={() => setAbierto((a) => !a)}>
        <span className="selmul-texto">{n ? `${n} marcado${n > 1 ? "s" : ""} · apuntar` : "+ Apuntar jugadores…"}</span>
        {n > 0 && <span className="selmul-n">{n}</span>}
        <svg className="selmul-flecha" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
          <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {abierto && (
        <div className="selmul-panel apj-panel" role="listbox" aria-multiselectable="true"
          style={pos ? { position: "fixed", left: pos.left, top: pos.top ?? "auto", bottom: pos.bottom ?? "auto", width: 340 } : undefined}>
          <input ref={buscar} className="selmul-buscar" placeholder="Buscar jugador o entrenador…" value={q}
            onChange={(e) => setQ(e.target.value)} />
          <div className="selmul-lista apj-lista" style={pos ? { maxHeight: pos.lista } : undefined}>
            {!lista && <p className="selmul-nada">Cargando jugadores…</p>}
            {filas}
            {lista && !vistas.length && (
              <p className="selmul-nada">{q ? `Nadie con «${q}».` : "No queda nadie por apuntar."}</p>
            )}
          </div>
          {hayBajas && (
            <label className="check apj-baja">
              <input type="checkbox" checked={verBaja} onChange={(e) => setVerBaja(e.target.checked)} />
              Ver también los de baja
            </label>
          )}
          <input className="apj-notas" placeholder="Notas (opcional): solo la previa, va con su padre…" maxLength={200}
            value={notas} onChange={(e) => setNotas(e.target.value)} />
          {ayuda && <p className="apj-ayuda">{ayuda}</p>}
          {error && <p className="err apj-err">{error}</p>}
          <div className="selmul-pie">
            <button type="button" className="selmul-limpiar" disabled={!n} onClick={() => setMarcados([])}>
              Limpiar{n ? ` (${n})` : ""}
            </button>
            <button type="button" className="btn sm" disabled={!n || enviando} onClick={apuntar}>
              {enviando ? "Apuntando…" : n > 1 ? `Apuntar a los ${n}` : "Apuntar"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
