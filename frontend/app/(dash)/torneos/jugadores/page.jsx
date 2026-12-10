"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { getTorneosPorJugador } from "../../../../lib/api";
import { CERTEZA_CLASS, CERTEZA_LABEL, fmtCorta, fmtRango, hoyISO } from "../../../../lib/torneos";

const SECCIONES = [
  { clave: "ar", nombre: "Alto rendimiento" },
  { clave: "tardes", nombre: "Competición de tardes" },
  { clave: "sin_ficha", nombre: "Sin ficha en la academia" },
];

export default function TorneosPorJugadorPage() {
  const hoy = hoyISO();
  const [filas, setFilas] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [soloAcademia, setSoloAcademia] = useState(false);
  // Los dados de baja, escondidos salvo que se pidan (10/11/2026).
  const [verBajas, setVerBajas] = useState(false);
  const [abierto, setAbierto] = useState(null);

  useEffect(() => { getTorneosPorJugador().then(setFilas).catch((e) => setError(e.message)); }, []);

  const vis = useMemo(() => (filas || []).filter((f) =>
    (!soloAcademia || f.en_academia) && (verBajas || !f.de_baja) && f.nombre.toLowerCase().includes(q.toLowerCase())), [filas, q, soloAcademia, verBajas]);

  // Alto rendimiento y después Competición de tardes (10/12/2026, Sergio: «ese
  // concepto que sea para todo»); los nombres sin ficha, al final.
  const secciones = SECCIONES.map((sec) => ({ ...sec, filas: vis.filter((f) => (f.seccion || "ar") === sec.clave) }))
    .filter((sec) => sec.filas.length);

  if (error) return <p className="err">{error}</p>;
  if (!filas) return <p className="msg">Cargando…</p>;

  return (
    <div>
      <div className="page-head"><h1>Torneos por jugador</h1></div>
      <p className="help">
        Cuántos torneos tiene cada jugador en la temporada, cuál es el siguiente y cuándo cierra su inscripción.
        Pulsa una fila para desplegar todos sus torneos, o su nombre para ver su calendario y sacarlo en PDF.
      </p>
      <div className="toolbar">
        <input className="search" placeholder="Buscar jugador…" value={q} onChange={(e) => setQ(e.target.value)} />
        <label className="check filtro-check">
          <input type="checkbox" checked={soloAcademia} onChange={(e) => setSoloAcademia(e.target.checked)} />
          Solo jugadores con ficha en la academia
        </label>
        <label className="check filtro-check">
          <input type="checkbox" checked={verBajas} onChange={(e) => setVerBajas(e.target.checked)} />
          Ver también los dados de baja
        </label>
        <span className="muted">{vis.length} jugadores</span>
      </div>
      <div className="card">
        <table className="data tabla-por-jugador">
          <thead><tr><th>Jugador</th><th>Torneos</th><th>Jugados</th><th>Próximo torneo</th><th>Próximo cierre</th></tr></thead>
          {secciones.map((sec) => (
          <tbody key={sec.clave}>
            <tr className="fila-seccion"><td colSpan={5}><b>{sec.nombre}</b> <span className="muted">· {sec.filas.length}</span></td></tr>
            {sec.filas.map((f) => {
              const clave = f.jugador || f.nombre;
              const futuros = f.torneos.filter((t) => t.fecha_fin >= hoy);
              const prox = futuros[0];
              const cierre = futuros.map((t) => t.cierre_inscripcion).filter((c) => c && c >= hoy).sort()[0];
              const jugados = f.torneos.length - futuros.length;
              return (
                <Fragment key={clave}>
                  <tr className="fila-click" onClick={() => setAbierto(abierto === clave ? null : clave)}>
                    <td><b>{f.jugador ? <Link href={`/torneos/jugadores/${f.jugador}`} onClick={(e) => e.stopPropagation()}>{f.nombre}</Link> : f.nombre}</b>{!f.en_academia && <span className="pill gris">sin ficha</span>}
                      {f.de_baja && <span className="pill no">de baja</span>}</td>
                    <td>{f.torneos.length}</td>
                    <td className="muted">{jugados}</td>
                    <td>{prox ? <><Link href={`/torneos/${prox.id}`} onClick={(e) => e.stopPropagation()}>{prox.nombre}</Link> <span className="muted">· {fmtRango(prox.fecha_inicio, prox.fecha_fin)}</span></> : <span className="muted">—</span>}</td>
                    <td>{cierre ? fmtCorta(cierre) : <span className="muted">—</span>}</td>
                  </tr>
                  {abierto === clave && (
                    <tr className="fila-detalle">
                      <td colSpan={5}>
                        <ul className="lista-torneos-jugador">
                          {f.torneos.map((t, i) => (
                            <li key={i} className={t.fecha_fin < hoy ? "pasado" : ""}>
                              <span className="td-fechas">{fmtRango(t.fecha_inicio, t.fecha_fin)}</span>
                              <Link href={`/torneos/${t.id}`}>{t.nombre}</Link>
                              {t.circuito && <span className="pill circ">{t.circuito}</span>}
                              {t.certeza !== "CONFIRMADO" && <span className={`pill ${CERTEZA_CLASS[t.certeza]}`}>{CERTEZA_LABEL[t.certeza]}</span>}
                            </li>
                          ))}
                        </ul>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
          ))}
        </table>
      </div>
    </div>
  );
}
