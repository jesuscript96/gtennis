"use client";

// Festivos (22/12/2026): los que vienen, y dirección los declara o los quita.
// También se puede desde el cuadrante de cada día.

import { useEffect, useState } from "react";
import { borrarFestivo, getFestivos } from "../../../lib/api";
import { confirmar } from "../../../lib/preguntar";
import { navRole } from "../../../lib/perms";
import { CUANDO, FormFestivo } from "../../../components/Festivos";
import { fechaTxt } from "../../../components/NoDisponibles";

export default function Page() {
  const [lista, setLista] = useState(null);
  const [error, setError] = useState(null);
  const manda = navRole() === "direccion";

  async function cargar() {
    try { setLista(await getFestivos()); setError(null); }
    catch (e) { setError(String(e.message || e)); }
  }
  useEffect(() => { cargar(); }, []);

  async function quitar(f) {
    if (!await confirmar(`¿Quitar el festivo del ${fechaTxt(f.fecha)}${f.nombre ? ` (${f.nombre})` : ""}?\n\nEse día vuelve a entrenarse. Si su cuadrante ya estaba hecho, hay que rehacerlo para que se coloque a la gente.`)) return;
    try { await borrarFestivo(f.id); await cargar(); }
    catch (e) { setError(String(e.message || e)); }
  }

  return (
    <div className="page pistas-nd">
      <div className="page-head"><h1>Festivos</h1></div>
      <p className="hint">
        En festivo no entrena nadie: el motor no coloca a nadie esa mañana, esa tarde o ese día. Si alguien
        viene, se le pone a mano desde el cuadrante de ese día, y se queda aunque se rehaga.
      </p>
      {error && <p className="err">{error}</p>}

      {manda && (
        <section className="card nd-form-card">
          <h2>Declarar festivo</h2>
          <FormFestivo onHecho={cargar} />
        </section>
      )}

      <h2>Los que vienen</h2>
      {lista === null ? (!error && <p className="msg">Cargando…</p>) : lista.length === 0 ? (
        <p className="msg">No hay ningún festivo de hoy en adelante.</p>
      ) : (
        <table className="data nd-tabla">
          <thead><tr><th>Día</th><th>Cuándo</th><th>Nombre</th><th>Quién</th><th /></tr></thead>
          <tbody>
            {lista.map((f) => (
              <tr key={f.id}>
                <td data-label="Día">{fechaTxt(f.fecha)}</td>
                <td data-label="Cuándo">{CUANDO[f.ambito]}</td>
                <td data-label="Nombre">{f.nombre || "—"}</td>
                <td data-label="Quién" className="muted">{f.creado_por_nombre || ""}</td>
                <td className="row-actions">
                  {manda && <button type="button" className="btn danger sm" onClick={() => quitar(f)}>Quitar</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
