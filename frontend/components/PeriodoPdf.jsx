"use client";

// El periodo de un calendario de torneos en PDF (10/12/2026): como el correo a
// las familias, toda la temporada o entre dos fechas. Lo usan la página de un
// jugador y «Torneos por jugador» (los de un grupo de una vez).

import { tramoCorreo } from "../lib/torneos";

export const PERIODO_INICIAL = { tipo: "correo", desde: "", hasta: "" };

export default function PeriodoPdf({ valor, onChange }) {
  const tramo = tramoCorreo();
  const cambia = (k) => (e) => onChange({ ...valor, [k]: e.target.value });
  return (
    <div className="periodo-pdf">
      <label>
        <span>Periodo del PDF</span>
        <select value={valor.tipo} onChange={cambia("tipo")}>
          <option value="correo">Como el correo: {tramo.meses}</option>
          <option value="temporada">Toda la temporada, desde hoy</option>
          <option value="fechas">Entre dos fechas…</option>
        </select>
      </label>
      {valor.tipo === "fechas" && (
        <>
          <label><span>Desde</span><input type="date" value={valor.desde} onChange={cambia("desde")} /></label>
          <label><span>Hasta</span><input type="date" value={valor.hasta} min={valor.desde || undefined} onChange={cambia("hasta")} /></label>
        </>
      )}
    </div>
  );
}
