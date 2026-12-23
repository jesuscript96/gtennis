"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getAsistenciaDia, marcarSinEntreno } from "../../../../lib/api";
import { BLOQUE, SIN_ENTRENO, diaSemana, esFecha } from "../../../../lib/asistencia";
import { pedirTexto, preguntar } from "../../../../lib/preguntar";
import { fmtLarga, hoyISO } from "../../../../lib/torneos";

/** Asistencia › Por día (18/12/2026): cómo quedó un día de entreno —las pistas
 * de cada franja, quién faltó y qué entrenadores no estaban— y lo que se ha
 * corregido después. Dirección y Administración. */

const mayus = (s) => s[0].toUpperCase() + s.slice(1);
const cuando = (iso) => new Date(iso).toLocaleString("es-ES",
  { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** Agrupa en el orden en que llegan: [[clave, filas]]. */
function agrupar(filas, clave) {
  const m = new Map();
  for (const f of filas) {
    const k = clave(f);
    if (!m.has(k)) m.set(k, []);
    m.get(k).push(f);
  }
  return [...m];
}

// «M1 y T1», o «mañana» si no llegó a tener franja.
const franjas = (filas) => filas.map((f) => (f.hora_inicio ? f.turno : BLOQUE[f.bloque].toLowerCase())).join(" y ");

function Pista({ filas, variasSedes }) {
  const p = filas[0];
  return (
    <article className="as-pista">
      <header>
        <b>Pista {p.pista}</b>{variasSedes && <span className="muted"> · {p.sede}</span>}
        <span className="as-pista-ent">{p.entrenador || "Sin entrenador"}</span>
      </header>
      <ul>
        {filas.map((f, i) => (
          <li key={i} className={f.estado === "FALTA" ? "falta" : ""}>
            <span>{f.nombre}</span>
            {f.estado === "FALTA" && <em>{f.motivo}</em>}
          </li>
        ))}
      </ul>
    </article>
  );
}

function Lista({ titulo, filas, pinta, vacio }) {
  if (!filas.length && !vacio) return null;
  return (
    <section className="as-bloque">
      <h2>{titulo}{filas.length ? ` (${filas.length})` : ""}</h2>
      {filas.length ? <ul className="as-lista">{filas.map(pinta)}</ul> : <p className="muted">{vacio}</p>}
    </section>
  );
}

function Dia({ d }) {
  const enPista = d.jugadores.filter((j) => j.pista);
  const sedes = new Set(enPista.map((j) => j.sede));
  // La misma falta por la mañana y por la tarde, en una línea.
  const faltas = agrupar(d.jugadores.filter((j) => j.estado === "FALTA"), (j) => `${j.nombre}|${j.motivo}|${j.nota}`);
  const sinPista = agrupar(d.jugadores.filter((j) => j.estado === "SIN_PISTA"), (j) => `${j.nombre}|${j.motivo}`);
  const fuera = agrupar(d.entrenadores.filter((e) => e.estado === "NO_ESTA"), (e) => `${e.nombre}|${e.motivo}`);
  const libres = agrupar(d.entrenadores.filter((e) => e.estado === "SIN_PISTA"), (e) => e.nombre);
  const entrenaron = new Set(d.jugadores.filter((j) => j.estado === "ENTRENA").map((j) => j.jugador ?? j.nombre)).size;
  const dieron = new Set(d.entrenadores.filter((e) => e.estado === "DA_CLASE").map((e) => e.nombre)).size;
  const porNombre = (l) => [...l].sort((a, b) => a[1][0].nombre.localeCompare(b[1][0].nombre));
  return (
    <>
      <p className="fd-resumen as-cifras">
        {entrenaron} {entrenaron === 1 ? "jugador entrenó" : "jugadores entrenaron"} · {faltas.length}{" "}
        {faltas.length === 1 ? "faltó" : "faltaron"} · {dieron} {dieron === 1 ? "entrenador dio clase" : "entrenadores dieron clase"}
      </p>
      {agrupar(enPista, (j) => j.turno).map(([turno, filas]) => (
        <section key={turno} className="as-bloque">
          <h2>{turno} <span className="muted">{filas[0].hora_inicio}–{filas[0].hora_fin}</span></h2>
          <div className="as-pistas">
            {agrupar([...filas].sort((a, b) => a.sede.localeCompare(b.sede) || a.pista - b.pista), (f) => `${f.sede}|${f.pista}`)
              .map(([k, p]) => <Pista key={k} filas={p} variasSedes={sedes.size > 1} />)}
          </div>
        </section>
      ))}
      <Lista titulo="Faltas" vacio="No faltó nadie." filas={porNombre(faltas)} pinta={([k, f]) => (
        <li key={k}>
          <b>{f[0].nombre}</b> <span className="res-chip bad">{f[0].motivo}</span> <span className="muted">
            {[franjas(f), f[0].nota, f.some((x) => x.tardia) && "avisada tarde", f[0].apuntada_por && `la apuntó ${f[0].apuntada_por}`]
              .filter(Boolean).join(" · ")}
          </span>
        </li>
      )} />
      <Lista titulo="Les tocaba y no tuvieron pista" filas={porNombre(sinPista)} pinta={([k, f]) => (
        <li key={k}><b>{f[0].nombre}</b> <span className="muted">{[franjas(f), f[0].motivo].filter(Boolean).join(" · ")}</span></li>
      )} />
      <Lista titulo="Entrenadores que no estaban" filas={porNombre(fuera)} pinta={([k, f]) => (
        <li key={k}><b>{f[0].nombre}</b> <span className="res-chip bad">{f[0].motivo}</span> <span className="muted">{franjas(f)}</span></li>
      )} />
      <Lista titulo="Entrenadores libres, sin pista" filas={porNombre(libres)} pinta={([k, f]) => (
        <li key={k}><b>{f[0].nombre}</b> <span className="muted">{franjas(f)}</span></li>
      )} />
      <Lista titulo="Corregido después" filas={d.cambios} pinta={(c) => (
        <li key={c.id}>{c.texto} <span className="muted">{cuando(c.creado_at)}{c.quien ? ` · ${c.quien}` : ""}</span></li>
      )} />
    </>
  );
}

export default function AsistenciaDiaPage() {
  const [fecha, setFecha] = useState(null);
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [cargando, setCargando] = useState(false);
  const pedida = useRef(null);

  const cargar = useCallback(async (f, oElAnterior = false) => {
    pedida.current = f;
    setCargando(true);
    setError("");
    try {
      const r = await getAsistenciaDia(f);
      if (pedida.current !== f) return;
      // Al entrar, el último día guardado: el de hoy no está hasta las 21:00.
      if (oElAnterior && !r.guardado && r.anterior) { setFecha(r.anterior); return; }
      setD(r);
    } catch (e) {
      if (pedida.current === f) setError(String(e.message || e));
    } finally {
      if (pedida.current === f) setCargando(false);
    }
  }, []);

  // La fecha va en la dirección (?fecha=), para volver al mismo día al recargar.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search).get("fecha");
    if (esFecha(p)) setFecha(p);
    else cargar(hoyISO(), true);
  }, [cargar]);
  useEffect(() => {
    if (!fecha) return;
    window.history.replaceState(null, "", `${window.location.pathname}?fecha=${fecha}`);
    cargar(fecha);
  }, [fecha, cargar]);

  async function marcar() {
    const que = await preguntar({
      titulo: `¿No se entrenó el ${diaSemana(d.fecha)} ${fmtLarga(d.fecha)}?`,
      texto: "Para festivos, lluvia o vacaciones del club: el cuadrante estaba hecho pero no hubo entreno. Ese día deja de contar en las sumas y en el Excel. Se puede deshacer.",
      opciones: [
        { valor: "DIA", texto: "Todo el día" },
        { valor: "MANANA", texto: "Solo la mañana", tipo: "ghost" },
        { valor: "TARDE", texto: "Solo la tarde", tipo: "ghost" },
        { valor: null, texto: "Cancelar", tipo: "ghost" },
      ],
    });
    if (!que) return;
    const motivo = await pedirTexto("¿Por qué?\n\nPor ejemplo: festivo, lluvia.");
    if (motivo !== null) guardar(que, motivo);
  }
  async function guardar(que, motivo = "") {
    setError("");
    try {
      await marcarSinEntreno(d.fecha, que, motivo);
      await cargar(d.fecha);
    } catch (e) { setError(String(e.message || e)); }
  }

  return (
    <div className="fd as">
      <div className="fd-cabecera">
        <h1>Cómo quedó el día</h1>
        {d?.guardado && !d.sin_entreno && (
          <button type="button" className="btn ghost sm" onClick={marcar}>No se entrenó</button>
        )}
      </div>
      {d && (
        <div className="fd-dia">
          <button type="button" className="fd-flecha" disabled={!d.anterior} onClick={() => setFecha(d.anterior)}
            aria-label="Día guardado anterior">‹</button>
          <label className="fd-fecha">
            <span className="fd-rel">{mayus(diaSemana(d.fecha))}</span>
            <span className="fd-larga">{fmtLarga(d.fecha)}</span>
            <input type="date" value={d.fecha} max={hoyISO()} aria-label="Elegir día"
              onChange={(e) => esFecha(e.target.value) && setFecha(e.target.value)} />
          </label>
          <button type="button" className="fd-flecha" disabled={!d.siguiente} onClick={() => setFecha(d.siguiente)}
            aria-label="Día guardado siguiente">›</button>
        </div>
      )}
      {error && <p className="err">{error}</p>}
      {!d ? (!error && <p className="msg">Cargando…</p>) : (
        <div className={`fd-cuerpo${cargando ? " fd-cargando" : ""}`} aria-busy={cargando}>
          {d.sin_entreno && (
            <p className="as-sin-entreno">
              <span><b>No se entrenó {SIN_ENTRENO[d.sin_entreno]}</b>{d.sin_entreno_motivo ? `: ${d.sin_entreno_motivo}` : ""}. No cuenta en las sumas.</span>
              <button type="button" className="btn ghost sm" onClick={() => guardar("")}>Sí se entrenó</button>
            </p>
          )}
          {d.guardado ? (
            <>
              {d.reconstruido && (
                <p className="help as-nota">
                  Sacado del cuadrante y las faltas que seguían en la app: este día es anterior al registro.
                </p>
              )}
              <Dia d={d} />
            </>
          ) : (
            <p className="fd-nadie">
              {d.fecha < d.primer_dia ? `El registro empieza el ${fmtLarga(d.primer_dia)}.`
                : d.terminado ? "Ese día no hubo cuadrante: no hay nada guardado."
                  : "Todavía no está guardado: se guarda a las 21:00 de cada día de entreno."}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
