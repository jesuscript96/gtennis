"use client";

import { useCallback, useEffect, useState } from "react";
import { getAhora, getCuadrante } from "../lib/api";
import CourtCard from "./CourtCard";
import { CENTRAL_COLS, isCentral, modeForSurface, surfaceOf } from "../lib/clublayout";
import { turnoHoras } from "../lib/format";
import { useAlDia } from "../lib/useAlDia";

export default function NowView() {
  const [meta, setMeta] = useState(null);
  const [day, setDay] = useState(null);
  const [mode, setMode] = useState("club");
  const [override, setOverride] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      const m = await getAhora();
      const d = m.semana ? await getCuadrante(m.semana.id, m.dia) : null;
      setMeta(m);
      setDay(d);
      setError(null);
    } catch (e) {
      setError(String(e.message || e));
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useAlDia(load);

  // Un corte suelto no borra lo que se está viendo: se avisa y se reintenta.
  if (error && !meta) return <p className="err">{error}</p>;
  if (!meta) return <p className="msg">Cargando…</p>;

  const shown = override || meta.turno_mostrado || meta.turnos[0]?.codigo;
  const shownTurno = meta.turnos.find((t) => t.codigo === shown);
  const shownHoras = turnoHoras(shownTurno, meta.semana?.fecha_inicio);
  const asig = (day?.asignaciones || []).filter((a) => a.turno_codigo === shown);
  const byPista = {};
  for (const a of asig) (byPista[a.pista] ||= []).push(a);

  const courtFor = (p, defaultSurfaceMode) => {
    const items = byPista[p.id] || [];
    const players = items.map((a) => ({
      id: a.jugador, nombre: a.jugador_nombre, foto: a.jugador_foto,
      division: a.division_nivel, estado: a.estado, falta: a.falta,
    }));
    const c = items.find((a) => a.entrenador_nombre);
    const coach = c ? { nombre: c.entrenador_nombre, foto: c.entrenador_foto } : null;
    const cardMode = mode === "club" ? defaultSurfaceMode : mode;
    // Pista no disponible a esta hora (21/12/2026).
    const nd = (day?.no_disponibles || []).find((x) => x.pista === p.id
      && (x.turno == null || x.turno === shownTurno?.id));
    return (
      <CourtCard key={p.id} pista={{ label: `Pista ${p.numero}`, superficie: p.superficie, meta: items.find((a) => a.satelite)?.satelite }} players={players} coach={coach} mode={cardMode} noDisponible={nd} />
    );
  };

  const statusEl =
    meta.status === "en_curso" ? (
      <span className="now-turno"><span className="live-dot" />En curso · {meta.dia_nombre} · turno <b>{meta.turno_actual.codigo}</b></span>
    ) : meta.status === "proximo" ? (
      <span className="now-turno">Próximo · {meta.dia_nombre} · turno <b>{meta.proximo.codigo}</b>{meta.proximo.en_minutos != null ? ` · en ${meta.proximo.en_minutos} min` : ""}</span>
    ) : (
      <span className="now-turno">No hay semana generada</span>
    );

  return (
    <div>
      {error && <p className="err">Sin conexión: esto es lo de las {meta.ahora}. Se actualizará solo.</p>}
      <div className="now-head">
        <div className="now-status">
          <span className="now-clock">{meta.ahora}</span>
          {statusEl}
        </div>
        <div className="now-tabs">
          <button className={mode === "club" ? "active" : ""} onClick={() => setMode("club")}>Club</button>
          <button className={mode === "cancha" ? "active" : ""} onClick={() => setMode("cancha")}>Cancha</button>
          <button className={mode === "foto" ? "active" : ""} onClick={() => setMode("foto")}>Foto</button>
        </div>
      </div>

      {shownHoras && (
        <div className="now-horas">Turno <b>{shown}</b> · {shownHoras}{(meta.semana && String(meta.semana.fecha_inicio).slice(5,7) === "07") || (meta.semana && String(meta.semana.fecha_inicio).slice(5,7) === "08") ? " (horario de verano)" : ""}</div>
      )}
      <div className="turno-chips" style={{ marginBottom: 8 }}>
        {meta.turnos.map((t) => (
          <button
            key={t.id}
            className={t.codigo === shown ? "active" : ""}
            title={turnoHoras(t, meta.semana?.fecha_inicio)}
            onClick={() => setOverride(t.codigo === meta.turno_mostrado ? null : t.codigo)}
          >
            {t.codigo}
          </button>
        ))}
      </div>

      {!meta.semana ? (
        <p className="msg">No hay cuadrante para esta semana. Genera una en Semanas.</p>
      ) : (
        meta.sedes.map((sede) => {
          const central = isCentral(sede.nombre);
          const byNum = {};
          for (const p of sede.pistas) byNum[p.numero] = p;
          return (
            <div key={sede.id}>
              <div className="sede-title">{sede.nombre}{sede.es_satelite && !/sat[eé]lite/i.test(sede.nombre) ? " · satélite" : ""}</div>
              {central ? (
                <div className="club">
                  {CENTRAL_COLS.map((col, ci) => (
                    <div key={ci} className={`club-col ${ci === 0 ? "left" : ""}`}>
                      {col.map((num) => {
                        const p = byNum[num];
                        if (!p) return null;
                        return courtFor(p, modeForSurface(surfaceOf(num)));
                      })}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="court-grid">
                  {sede.pistas.map((p) => courtFor(p, "cancha"))}
                </div>
              )}
            </div>
          );
        })
      )}

      <div className="club-entrada">Entrada · estás aquí</div>
    </div>
  );
}
