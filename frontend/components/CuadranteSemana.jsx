"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  getTabla, getPanel, swapAsignacion,
  manualAssign, setCoach, removeAsignacion,
} from "../lib/api";
import Avatar from "./Avatar";
import { turnoHoras, SUPERFICIE_SHORT, SUPERFICIE_COLOR } from "../lib/format";
import { tituloNoDisponible } from "./NoDisponibles";
import { BanquilloFestivo, CUANDO } from "./Festivos";
import { useAlDia } from "../lib/useAlDia";

// Vista de semana del Cuadrante (10/11/2026; antes, la pantalla «Semana»): un
// día por columna. Deshacer, rehacer y publicar están en la barra del
// Cuadrante, igual que en la vista de día; para mover con todas las opciones
// (pista vacía, chincheta, con el dedo) se abre el día.

function setDrag(e, payload) {
  e.dataTransfer.setData("application/json", JSON.stringify(payload));
  e.dataTransfer.effectAllowed = "move";
}
const overOn = (e) => { e.preventDefault(); e.currentTarget.classList.add("drop-ok"); };
const overOff = (e) => e.currentTarget.classList.remove("drop-ok");
const readDrag = (e) => { try { return JSON.parse(e.dataTransfer.getData("application/json")); } catch { return null; } };

const ESTADO_COLOR = {
  DISPONIBLE: "var(--st-disponible)",
  AUSENCIA_JUGADOR: "var(--st-ausencia)",
  CALENTAMIENTO: "var(--st-calentamiento)",
  EN_TORNEO: "var(--st-torneo)",
  CLIMATOLOGIA: "var(--st-clima)",
  AUSENCIA_COACH: "var(--st-coach)",
};
const ESTADO_LABEL = {
  AUSENCIA_JUGADOR: "Ausencia",
  CALENTAMIENTO: "Calentamiento",
  EN_TORNEO: "En torneo",
  CLIMATOLOGIA: "Climatología",
  AUSENCIA_COACH: "Ausencia coach",
};
const noDisponible = (estado) => estado && estado !== "DISPONIBLE" && estado !== "EXTRA";
const first = (n) => (n || "").split(" ")[0];

function buildSessions(asignaciones) {
  const byDia = {};
  for (const a of asignaciones) {
    const dia = (byDia[a.dia] ||= {});
    const s = (dia[`${a.turno_codigo}-${a.pista}`] ||= {
      key: `${a.dia}-${a.turno_codigo}-${a.pista}`,
      dia: a.dia, turno_id: a.turno, pista: a.pista,
      pista_numero: a.pista_numero, sede: a.sede, satelite: a.satelite, turno: a.turno_codigo,
      superficie: a.pista_superficie,
      players: [], coach: null,
    });
    s.players.push({
      id: a.jugador, asignacion: a.id, nombre: a.jugador_nombre,
      foto: a.jugador_foto, division: a.division_nivel, estado: a.estado,
      falta: a.falta, forzada: a.forzada, motivo_forzado: a.motivo_forzado,
    });
    if (a.entrenador && !s.coach) {
      s.coach = { id: a.entrenador, asignacion: a.id, nombre: a.entrenador_nombre, foto: a.entrenador_foto };
    }
  }
  return byDia;
}

// Solo quien ese día debería entrenar (19/11/2026); con `faltas`, los que
// les tocaba pero tienen falta («No vienen», plegado).
function benchPlayers(panel, faltas = false) {
  if (!panel) return [];
  const out = [];
  for (const g of [...(panel.por_entrenador || []), ...(panel.sin_entrenador || [])]) {
    for (const j of g.jugadores || []) {
      if (j.festivo && !j.viene) continue; // solo venía en la parte festiva
      if (!j.tiene_asignacion && !!j.falta === faltas) out.push({ id: j.id, nombre: j.nombre, foto: j.foto_url, division: j.division_nivel, estado: j.estado, aviso: j.aviso });
    }
  }
  out.sort((a, b) => (a.nombre || "").localeCompare(b.nombre || ""));
  return out;
}

export default function CuadranteSemana({ semanaId, editable, onAbrirDia, onCambio }) {
  const [data, setData] = useState(null);
  const [panel, setPanel] = useState(null);
  const [benchDay, setBenchDay] = useState(0);
  const [error, setError] = useState(null);

  const [sede, setSede] = useState("");
  const [coach, setCoach2] = useState("");
  const [q, setQ] = useState("");
  const [turnosOff, setTurnosOff] = useState(() => new Set());

  async function reload(id, bday) {
    const sid = id ?? semanaId;
    if (!sid) return;
    const [tabla, pan] = await Promise.all([getTabla(sid), getPanel(sid, bday ?? benchDay)]);
    setData(tabla);
    setPanel(pan);
  }

  useEffect(() => {
    setData(null);
    reload(semanaId, benchDay).catch((e) => setError(String(e.message || e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [semanaId]);

  // Se ha indicado a qué satélite se va, en la ventana de aviso (22/12/2026).
  useEffect(() => {
    const recargar = () => reload().catch(() => {});
    window.addEventListener("gt-satelite", recargar);
    return () => window.removeEventListener("gt-satelite", recargar);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [semanaId, benchDay]);

  useEffect(() => {
    if (semanaId) getPanel(semanaId, benchDay).then(setPanel).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [benchDay]);

  // Lo que cambien otros, sin recargar (28/12/2026). Lo pedido antes de un
  // cambio propio, o de elegir otro día del banquillo, se descarta.
  const cambio = useRef(0);
  const enCurso = useRef(0);
  useEffect(() => { cambio.current += 1; }, [benchDay]);
  useAlDia(async () => {
    if (!semanaId || enCurso.current) return;
    const n = cambio.current;
    const [tabla, pan] = await Promise.all([getTabla(semanaId), getPanel(semanaId, benchDay)]);
    if (n !== cambio.current) return;
    setData(tabla);
    setPanel(pan);
  });

  async function op(fn) {
    if (!editable) return;
    setError(null);
    cambio.current += 1;
    enCurso.current += 1;
    try { await fn(); await reload(); onCambio?.(); }
    catch (e) {
      let msg = String(e.message || e);
      try { msg = JSON.parse(msg).error || msg; } catch {}
      setError(msg);
    } finally { enCurso.current -= 1; }
  }
  const onSwap = (a, b, kind) => op(() => swapAsignacion(a, b, kind));

  const sessions = useMemo(() => (data ? buildSessions(data.asignaciones) : {}), [data]);
  const coaches = useMemo(() => {
    if (!data) return [];
    const seen = new Map();
    for (const a of data.asignaciones) if (a.entrenador && !seen.has(a.entrenador)) seen.set(a.entrenador, a.entrenador_nombre);
    return [...seen].map(([id, nombre]) => ({ id, nombre })).sort((x, y) => (x.nombre || "").localeCompare(y.nombre || ""));
  }, [data]);

  if (error && !data) return <p className="err">{error}</p>;
  if (!data) return <p className="msg">Cargando semana…</p>;

  const sedeOrden = Object.fromEntries((data.sedes || []).map((s) => [s.nombre, s.orden ?? 99]));
  const ql = q.trim().toLowerCase();
  function pass(s) {
    if (sede && s.sede !== sede) return false;
    if (coach && String(s.coach?.id) !== String(coach)) return false;
    if (turnosOff.has(s.turno)) return false;
    if (ql) {
      const hit = s.players.some((p) => (p.nombre || "").toLowerCase().includes(ql)) || (s.coach?.nombre || "").toLowerCase().includes(ql);
      if (!hit) return false;
    }
    return true;
  }
  const toggleTurno = (code) => setTurnosOff((prev) => { const n = new Set(prev); n.has(code) ? n.delete(code) : n.add(code); return n; });
  const filtered = (s) => Object.values(s).filter(pass);

  // Drop handlers (mismo formato que el Cuadrante).
  const dropSession = (s) => (e) => {
    e.preventDefault(); overOff(e);
    const d = readDrag(e); if (!d) return;
    if (d.k === "bj") op(() => manualAssign({ jugador_id: d.jugador, semana: semanaId, dia: s.dia, turno: s.turno_id, pista: s.pista }));
    else if (d.k === "be") op(() => setCoach({ semana: semanaId, dia: s.dia, turno: s.turno_id, pista: s.pista, entrenador_id: d.entrenador }));
  };
  const dropPlayer = (targetAsig, s) => (e) => {
    e.preventDefault(); e.stopPropagation(); overOff(e);
    const d = readDrag(e); if (!d) return;
    if (d.k === "cj" && d.asignacion !== targetAsig) op(() => swapAsignacion(d.asignacion, targetAsig, "jugador"));
    else if (d.k === "bj") op(() => manualAssign({ jugador_id: d.jugador, semana: semanaId, dia: s.dia, turno: s.turno_id, pista: s.pista }));
    else if (d.k === "be") op(() => setCoach({ semana: semanaId, dia: s.dia, turno: s.turno_id, pista: s.pista, entrenador_id: d.entrenador }));
  };
  const dropCoach = (targetAsig, s) => (e) => {
    e.preventDefault(); e.stopPropagation(); overOff(e);
    const d = readDrag(e); if (!d) return;
    if (d.k === "cc" && d.asignacion !== targetAsig) op(() => swapAsignacion(d.asignacion, targetAsig, "entrenador"));
    else if (d.k === "be") op(() => setCoach({ semana: semanaId, dia: s.dia, turno: s.turno_id, pista: s.pista, entrenador_id: d.entrenador }));
  };
  const dropBench = (e) => { e.preventDefault(); overOff(e); const d = readDrag(e); if (d && d.k === "cj") op(() => removeAsignacion(d.asignacion)); };

  // El domingo no le toca a nadie: salen todos, para ponerlos a mano.
  const domingo = benchDay === 6;
  const benchFaltas = benchPlayers(panel, true);
  const enFestivo = [...(panel?.por_entrenador || []), ...(panel?.sin_entrenador || [])]
    .flatMap((g) => (g.jugadores || []).filter((j) => j.festivo))
    .sort((a, b) => (a.nombre || "").localeCompare(b.nombre || ""));
  const jugFestivo = domingo ? [] : enFestivo;
  const bench = domingo
    ? enFestivo.map((j) => ({ id: j.id, nombre: j.nombre, foto: j.foto_url, division: j.division_nivel, estado: j.estado }))
    : benchPlayers(panel);
  const benchCoaches = panel?.entrenadores_libres || [];
  // Pistas no disponibles (21/12/2026): una línea por día bajo su cabecera, y
  // la tarjeta en gris si aún hay alguien puesto en una.
  const noDisp = data.no_disponibles || [];
  const turnoId = Object.fromEntries(data.turnos.map((t) => [t.codigo, t.id]));
  const cerrada = (s) => noDisp.find((c) => c.dia === s.dia && c.pista === s.pista
    && (c.turno == null || c.turno === (s.turno_id ?? turnoId[s.turno])));

  return (
    <div>
      <div className="help">
        Cada columna es un <b>día</b>, dentro van los <b>turnos</b> y cada tarjeta es una <b>pista</b>.
        {editable
          ? " Arrastra desde el banquillo a una pista para colocar, de una pista al banquillo para quitar, o entre pistas para intercambiar. Para mover a una pista vacía o fijar a alguien, abre el día."
          : " Toca un día para verlo entero."}
      </div>

      <div className="week-filters">
        <select value={sede} onChange={(e) => setSede(e.target.value)} style={{ maxWidth: 190 }}>
          <option value="">Todas las sedes</option>
          {data.sedes.map((s) => <option key={s.id} value={s.nombre}>{s.nombre}</option>)}
        </select>
        <select value={coach} onChange={(e) => setCoach2(e.target.value)} style={{ maxWidth: 210 }}>
          <option value="">Todos los entrenadores</option>
          {coaches.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}
        </select>
        <div className="turno-chips">
          {data.turnos.map((t) => (
            <button key={t.codigo} className={turnosOff.has(t.codigo) ? "" : "active"} onClick={() => toggleTurno(t.codigo)} title={`Mostrar/ocultar ${t.codigo}`}>{t.codigo}</button>
          ))}
        </div>
        <input className="search" placeholder="Buscar jugador…" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 220 }} />
        {(sede || coach || ql || turnosOff.size > 0) && (
          <button className="btn ghost sm" onClick={() => { setSede(""); setCoach2(""); setQ(""); setTurnosOff(new Set()); }}>Limpiar</button>
        )}
      </div>

      <div className="dnd-layout">
        <div className="dnd-main">
          {error && <p className="err" style={{ marginBottom: 12 }}>{error}</p>}
          <div className="week-board">
            {data.dias.map((d) => {
              const list = filtered(sessions[d.idx] || {});
              const byTurno = {};
              for (const s of list) (byTurno[s.turno] ||= []).push(s);
              // Jugadores distintos (17/12/2026): el de mañana y tarde cuenta una
              // vez, y el tachado por falta no cuenta. Respeta los filtros.
              const count = new Set(list.flatMap((s) => s.players.filter((p) => !p.falta).map((p) => p.id))).size;
              return (
                <div className="week-col" key={d.idx}>
                  <div className="week-col-head">
                    <button type="button" className="wk-day link" title="Abrir este día"
                      onClick={() => onAbrirDia?.(d.idx)}>{d.nombre}</button>
                    <span className="wk-count" title={`${count} ${count === 1 ? "jugador entrena" : "jugadores entrenan"} el ${d.nombre.toLowerCase()} (cada uno contado una vez; sin contar a quien tiene falta${sede || coach || ql || turnosOff.size ? "; solo lo que dejan ver los filtros" : ""})`}>{count} jug.</span>
                  </div>
                  {(data.festivos || []).filter((f) => f.dia === d.idx).map((f) => (
                    <div key={`f-${f.id}`} className="wk-festivo">Festivo {CUANDO[f.ambito]}{f.nombre ? ` · ${f.nombre}` : ""}</div>
                  ))}
                  {(data.satelites_sin_indicar || []).includes(d.idx) && <div className="sat-aviso">Satélite sin indicar</div>}
                  {noDisp.filter((c) => c.dia === d.idx).map((c) => (
                    <div key={c.id} className="wk-nd" title={tituloNoDisponible(c)}>
                      🚫 P{c.pista_numero} {c.sede} · {c.turno_codigo || "todo el día"}
                    </div>
                  ))}
                  {list.length === 0 ? <div className="wk-empty">{data.sin_generar?.[d.idx] ? "Sin generar todavía" : "—"}</div> : (
                    data.turnos.filter((t) => byTurno[t.codigo]).map((t) => (
                      <div className="week-turno" key={t.codigo}>
                        <div className="wk-turno-label">{t.codigo}
                          <span className="wk-turno-horas">{turnoHoras(t, data.semana.fecha_inicio)}</span>
                        </div>
                        {byTurno[t.codigo].sort((a, b) => (sedeOrden[a.sede] ?? 99) - (sedeOrden[b.sede] ?? 99) || a.pista_numero - b.pista_numero).map((s) => (
                          <Session key={s.key} s={s} nd={cerrada(s)} dropSession={dropSession} dropPlayer={dropPlayer} dropCoach={dropCoach} editable={editable} />
                        ))}
                      </div>
                    ))
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {editable && <aside className="bench-side" onDragOver={overOn} onDragLeave={overOff} onDrop={dropBench}>
          <div className="bench-title">{domingo ? "Jugadores · ponlos a mano" : data.sin_generar?.[benchDay] ? "Les toca entrenar · sin generar" : "Banquillo · sin pista"} <span className="bench-count">{bench.length}</span></div>
          <div className="bench-side-hint">{domingo
            ? "Arrastra a una pista con gente; para empezar una pista, abre el día"
            : "Elige el día y arrastra a una pista · suelta aquí para quitar"}</div>
          <div className="bench-days">
            {data.dias.map((d) => (
              <button key={d.idx} className={`bench-day ${d.idx === benchDay ? "active" : ""}`} onClick={() => setBenchDay(d.idx)}>{d.nombre.slice(0, 3)}</button>
            ))}
          </div>
          <div className="bench-scroll">
            <div className="bench-col-items">
              {bench.length === 0 ? <span className="bench-empty">{jugFestivo.length ? "Nadie." : "Todos tienen pista este día."}</span> :
                bench.map((p) => (
                  <div key={p.id} className={`bench-chip dnd${noDisponible(p.estado) ? " nd" : ""}`} draggable
                    onDragStart={(e) => setDrag(e, { k: "bj", jugador: p.id })}
                    title={(noDisponible(p.estado) ? `${p.nombre} · ${ESTADO_LABEL[p.estado] || p.estado} (arrastra para forzar pista)` : p.nombre) + (p.aviso ? ` · ${p.aviso}` : "")}>
                    {noDisponible(p.estado) && (
                      <span className="bench-state-dot" style={{ background: ESTADO_COLOR[p.estado] || "var(--border-strong)" }} />
                    )}
                    <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                    <span>{p.nombre}{p.division ? ` · D${p.division}` : ""}</span>
                    {p.aviso && <span className="aviso-forzada" title={p.aviso}>⚠</span>}
                  </div>
                ))}
            </div>
            <BanquilloFestivo jugadores={jugFestivo} chip={(p) => (
              <div key={p.id} className="bench-chip dnd" draggable title={p.nombre}
                onDragStart={(e) => setDrag(e, { k: "bj", jugador: p.id })}>
                <Avatar nombre={p.nombre} fotoUrl={p.foto_url} kind="player" />
                <span>{p.nombre}{p.division_nivel ? ` · D${p.division_nivel}` : ""}</span>
              </div>
            )} />
            {benchFaltas.length > 0 && (
              <details className="bench-faltas">
                <summary>No vienen · {benchFaltas.length}</summary>
                <div className="bench-col-items">
                  {benchFaltas.map((p) => (
                    <div key={p.id} className="bench-chip dnd nd" draggable style={{ "--falta": ESTADO_COLOR[p.estado] || "var(--border-strong)" }}
                      onDragStart={(e) => setDrag(e, { k: "bj", jugador: p.id })}
                      title={`${p.nombre} · ${ESTADO_LABEL[p.estado] || p.estado} (arrastra para forzar pista)`}>
                      <span className="bench-state-dot" style={{ background: ESTADO_COLOR[p.estado] || "var(--border-strong)" }} />
                      <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                      <span>{p.nombre} · <em>{ESTADO_LABEL[p.estado] || p.estado}</em></span>
                    </div>
                  ))}
                </div>
              </details>
            )}
            {benchCoaches.length > 0 && (
              <>
                <div className="bench-title sm">Entrenadores libres</div>
                <div className="bench-col-items">
                  {benchCoaches.map((e2) => (
                    <div key={e2.id} className="bench-chip dnd" draggable onDragStart={(e) => setDrag(e, { k: "be", entrenador: e2.id })} title={e2.nombre}>
                      <Avatar nombre={e2.nombre} fotoUrl={e2.foto_url} kind="coach" />
                      <span>{e2.nombre}</span>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </aside>}
      </div>
    </div>
  );
}

function Session({ s, nd, dropSession, dropPlayer, dropCoach, editable }) {
  const color = ESTADO_COLOR[s.players[0]?.estado] || "var(--border-strong)";
  return (
    <div className={`wk-session${nd ? " no-disp" : ""}`} style={{ borderLeft: `3px solid ${color}` }}
      title={nd ? `${tituloNoDisponible(nd)}. Aún hay gente puesta.` : undefined}
      onDragOver={overOn} onDragLeave={overOff} onDrop={dropSession(s)}>
      <div className="wk-head">
        {nd && <span className="wk-nd-aviso">🚫</span>}
        <span className="wk-pista">P{s.pista_numero}</span>
        <span className="wk-sede">{s.satelite || s.sede}</span>
        {s.superficie && (
          <span className="wk-superficie" title={SUPERFICIE_SHORT[s.superficie]}
            style={{ background: SUPERFICIE_COLOR[s.superficie] }}>{SUPERFICIE_SHORT[s.superficie]}</span>
        )}
      </div>
      <div className="wk-players">
        {s.players.map((p) => (
          <div className={`wk-av dnd${p.forzada ? " forzada" : ""}`} key={p.id}
            title={p.forzada ? `${p.nombre} · ${p.motivo_forzado}` : `${p.nombre} · arrastra`}
            draggable={editable} onDragStart={(e) => setDrag(e, { k: "cj", asignacion: p.asignacion })}
            onDragOver={overOn} onDragLeave={overOff} onDrop={dropPlayer(p.asignacion, s)}>
            <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
            <span className="nm">{p.forzada && "⚠ "}{first(p.nombre)}</span>
          </div>
        ))}
        {s.coach && (
          <div className="wk-av coach dnd" key={`c-${s.coach.id}`} title={`Coach: ${s.coach.nombre} · arrastra`}
            draggable={editable} onDragStart={(e) => setDrag(e, { k: "cc", asignacion: s.coach.asignacion })}
            onDragOver={overOn} onDragLeave={overOff} onDrop={dropCoach(s.coach.asignacion, s)}>
            <Avatar nombre={s.coach.nombre} fotoUrl={s.coach.foto} kind="coach" />
            <span className="nm">{first(s.coach.nombre)}</span>
          </div>
        )}
      </div>
    </div>
  );
}
