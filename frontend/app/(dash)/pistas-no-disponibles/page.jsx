"use client";

// Pistas no disponibles (21/12/2026): las que el club ocupa algunos días (las
// rápidas del Resort, los lunes de 10:30 a 12:30) o las que no se usan por la
// lluvia. Aquí se marcan varias de una vez —varias pistas, varios días— y se
// ven las que vienen. Desde el cuadrante se marca la de un día con 🚫.

import { useEffect, useState } from "react";
import { borrarNoDisponible, getNoDisponibles, resource } from "../../../lib/api";
import { confirmar } from "../../../lib/preguntar";
import { puede } from "../../../lib/perms";
import { FormNoDisponible, fechaTxt, preguntarRecolocar } from "../../../components/NoDisponibles";

export default function Page() {
  const [lista, setLista] = useState(null);
  const [sedes, setSedes] = useState([]);
  const [turnos, setTurnos] = useState([]);
  const [error, setError] = useState(null);
  const puedeCerrar = puede("cierra_pistas");

  async function cargar() {
    try {
      setLista(await getNoDisponibles());
    } catch (e) {
      setError(String(e.message || e));
    }
  }

  useEffect(() => {
    cargar();
    resource("sedes").list().then((l) => setSedes(
      l.filter((s) => s.activa).map((s) => ({ ...s, pistas: (s.pistas || []).filter((p) => p.activa) }))))
      .catch(() => {});
    resource("turnos").list().then(setTurnos).catch(() => {});
  }, []);

  async function quitar(c) {
    const cuando = c.turno_codigo ? `en ${c.turno_codigo}` : "todo el día";
    if (!await confirmar(`¿Volver a abrir la pista ${c.pista_numero} (${c.sede}) el ${fechaTxt(c.fecha)} ${cuando}?`)) return;
    try { await borrarNoDisponible(c.id); await cargar(); }
    catch (e) { setError(String(e.message || e)); }
  }

  async function recolocar(c) {
    try { await preguntarRecolocar(c.afectados, [c.id]); await cargar(); }
    catch (e) { setError(String(e.message || e)); }
  }

  const porFecha = {};
  for (const c of lista || []) (porFecha[c.fecha] ||= []).push(c);

  return (
    <div className="page pistas-nd">
      <div className="page-head"><h1>Pistas no disponibles</h1></div>
      <p className="hint">
        Una pista marcada aquí no la usa el motor ese día (en las franjas elegidas o el día entero) y en el
        cuadrante sale en gris. Si ya había alguien puesto, te pregunta si lo recoloca en otra pista libre.
        Para un día suelto también puedes usar el 🚫 de cada pista en el cuadrante.
      </p>
      {error && <p className="err">{error}</p>}

      {puedeCerrar && (
        <section className="card nd-form-card">
          <h2>Marcar pistas</h2>
          <FormNoDisponible sedes={sedes} turnos={turnos} onHecho={cargar} />
        </section>
      )}

      <h2>Las que vienen</h2>
      {lista === null ? <p className="msg">Cargando…</p> : lista.length === 0 ? (
        <p className="msg">No hay ninguna pista marcada de hoy en adelante.</p>
      ) : (
        <table className="data nd-tabla">
          <thead>
            <tr><th>Día</th><th>Pista</th><th>Cuándo</th><th>Motivo</th><th>Quién</th><th /></tr>
          </thead>
          <tbody>
            {Object.entries(porFecha).map(([fecha, cs]) => cs.map((c, i) => (
              <tr key={c.id}>
                {/* El día se repite en el móvil, donde cada fila es una tarjeta. */}
                <td data-label="Día" className={i > 0 ? "nd-rep" : ""}>{fechaTxt(fecha)}</td>
                <td data-label="Pista">P{c.pista_numero} {c.sede}{c.pista_superficie === "RESINA" ? " · resina" : ""}</td>
                <td data-label="Cuándo">{c.turno_codigo || "Todo el día"}</td>
                <td data-label="Motivo">{c.motivo_txt}{c.nota ? ` · ${c.nota}` : ""}</td>
                <td data-label="Quién" className="muted">{c.creada_por_nombre || ""}</td>
                <td className="row-actions">
                  {c.afectados?.length > 0 && (
                    <span className="aviso-forzada" title={c.afectados.map((a) => `${a.turno_codigo}: ${a.jugadores.join(", ")}`).join(" · ")}>
                      ⚠ {c.afectados.reduce((n, a) => n + a.jugadores.length, 0)} puestos
                    </span>
                  )}
                  {puedeCerrar && c.afectados?.length > 0 && (
                    <button type="button" className="btn ghost sm" onClick={() => recolocar(c)}>Recolocar</button>
                  )}
                  {puedeCerrar && (
                    <button type="button" className="btn danger sm" onClick={() => quitar(c)}>Abrir</button>
                  )}
                </td>
              </tr>
            )))}
          </tbody>
        </table>
      )}
    </div>
  );
}
