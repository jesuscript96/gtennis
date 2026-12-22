"use client";

// A qué satélite se ha llevado a cada jugador (22/12/2026), con filtros y Excel.
// Quien toca el cuadrante puede indicar desde aquí los días que faltan.

import { useCallback, useEffect, useState } from "react";
import { descargarExcelSatelites, getSateliteDia, getSatelitesUsados } from "../../../lib/api";
import { puede } from "../../../lib/perms";
import useFiltro from "../../../lib/useFiltro";
import { fechaTxt } from "../../../components/NoDisponibles";
import { VentanaSatelite } from "../../../components/Satelites";

const INICIO = "2026-11-23";
const hoy = () => new Date().toLocaleDateString("sv-SE");
const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;

export default function Page() {
  const [desde, setDesde] = useFiltro("satelites_desde", INICIO);
  const [hasta, setHasta] = useState(hoy);
  const [satelite, setSatelite] = useFiltro("satelites_cual", "");
  const [q, setQ] = useState("");
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState(null);
  const [bajando, setBajando] = useState(false);
  const [ventana, setVentana] = useState(null);
  const editable = puede("toca_cuadrante");

  const cargar = useCallback(async () => {
    try { setDatos(await getSatelitesUsados({ desde, hasta })); setError(null); }
    catch (e) { setError(String(e.message || e)); }
  }, [desde, hasta]);
  useEffect(() => { cargar(); }, [cargar]);
  // También si se indica desde la ventana de aviso.
  useEffect(() => {
    window.addEventListener("gt-satelite", cargar);
    return () => window.removeEventListener("gt-satelite", cargar);
  }, [cargar]);

  async function indicar(f) {
    try {
      const d = await getSateliteDia(f.fecha);
      const info = d.bloques.find((b) => b.bloque === f.bloque);
      if (info) setVentana({ fecha: d.fecha, opciones: d.opciones, info });
    } catch (e) { setError(String(e.message || e)); }
  }

  async function excel() {
    setBajando(true);
    try {
      const f = await descargarExcelSatelites({ desde, hasta, satelite, q: q.trim() });
      const url = URL.createObjectURL(f.blob);
      Object.assign(document.createElement("a"), { href: url, download: f.nombre }).click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(String(e.message || e)); }
    finally { setBajando(false); }
  }

  const ql = q.trim().toLowerCase();
  const filas = (datos?.filas || []).filter((f) => (!satelite || (f.satelite || "sin") === satelite)
    && (!ql || f.jugador_nombre.toLowerCase().includes(ql)));

  return (
    <div className="page">
      <div className="page-head">
        <h1>Satélites usados</h1>
        <button type="button" className="btn ghost sm" disabled={bajando || !filas.length} onClick={excel}>
          {bajando ? "Descargando…" : "Descargar Excel"}
        </button>
      </div>
      <p className="hint">
        A qué satélite ha ido cada jugador, desde el 23 de noviembre. No salen los que tenían falta.
        {editable && " Los días sin indicar se pueden rellenar aquí o en el cuadrante."}
      </p>
      <div className="fila-form">
        <label>Desde<input type="date" value={desde} min={INICIO} max={hasta} onChange={(e) => setDesde(e.target.value || INICIO)} /></label>
        <label>Hasta<input type="date" value={hasta} min={desde} max={hoy()} onChange={(e) => setHasta(e.target.value || hoy())} /></label>
        <label>Satélite
          <select value={satelite} onChange={(e) => setSatelite(e.target.value)}>
            <option value="">Todos</option>
            {(datos?.opciones || []).map((o) => <option key={o} value={o}>{o}</option>)}
            <option value="sin">Sin indicar</option>
          </select>
        </label>
        <label className="crece">Jugador
          <input type="search" value={q} placeholder="Buscar jugador…" onChange={(e) => setQ(e.target.value)} />
        </label>
      </div>
      {error && <p className="err">{error}</p>}
      {datos?.totales.length > 0 && (
        <div className="sat-totales">
          {datos.totales.map((t) => (
            <button key={t.satelite || "sin"} type="button"
              className={`sat-dia${t.satelite ? "" : " falta"}${satelite === (t.satelite || "sin") ? " on" : ""}`}
              onClick={() => setSatelite(satelite === (t.satelite || "sin") ? "" : t.satelite || "sin")}
              title="Cada jugador cuenta una vez por día">
              <b>{t.satelite || "Sin indicar"}</b> · {plural(t.dias, "día", "días")} · {plural(t.jugadores_dia, "asistencia", "asistencias")}
            </button>
          ))}
        </div>
      )}
      {!datos ? !error && <p className="msg">Cargando…</p> : filas.length === 0 ? (
        <p className="msg">Nadie ha ido a satélites con esos filtros.</p>
      ) : (
        <table className="data sat-tabla">
          <thead><tr><th>Día</th><th>Franja</th><th>Jugador</th><th>Satélite</th><th>Pista</th><th>Entrenador</th></tr></thead>
          <tbody>
            {filas.map((f) => (
              <tr key={f.id}>
                <td data-label="Día">{fechaTxt(f.fecha)}</td>
                <td data-label="Franja">{f.turno}</td>
                <td data-label="Jugador">{f.jugador_nombre}</td>
                <td data-label="Satélite">{editable ? (
                  <button type="button" className={`sat-dia${f.satelite ? "" : " falta"}`} onClick={() => indicar(f)}>
                    {f.satelite || "¿Qué satélite?"}
                  </button>
                ) : f.satelite || <span className="muted">Sin indicar</span>}</td>
                <td data-label="Pista">P{f.pista}</td>
                <td data-label="Entrenador">{f.entrenador || <span className="muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {ventana && <VentanaSatelite {...ventana} onCerrar={() => setVentana(null)} onHecho={() => setVentana(null)} />}
    </div>
  );
}
