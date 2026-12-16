"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { descargarCalendariosTorneos, getTorneosPorJugador } from "../../../../lib/api";
import {
  CERTEZA_CLASS, CERTEZA_LABEL, enPeriodo, fmtCorta, fmtRango, hoyISO, rangoPeriodo,
} from "../../../../lib/torneos";
import PeriodoPdf, { PERIODO_INICIAL } from "../../../../components/PeriodoPdf";
import { mandaEnTorneos } from "../../../../lib/perms";
import useFiltro from "../../../../lib/useFiltro";

const MAX_ZIP = 80; // como en el backend (torneos/calendarios.py)

const SECCIONES = [
  { clave: "ar", nombre: "Alto rendimiento" },
  { clave: "tardes", nombre: "Competición de tardes" },
  { clave: "sin_ficha", nombre: "Sin ficha en la academia" },
];

export default function TorneosPorJugadorPage() {
  const hoy = hoyISO();
  const [filas, setFilas] = useState(null);
  const [error, setError] = useState("");
  // Los filtros se quedan puestos al refrescar (15/12/2026).
  const [q, setQ] = useFiltro("torneos_jugadores_q", "");
  const [soloAcademia, setSoloAcademia] = useFiltro("torneos_jugadores_academia", false);
  // Los dados de baja, escondidos salvo que se pidan (10/11/2026) o se busque
  // su nombre (16/12/2026).
  const [verBajas, setVerBajas] = useFiltro("torneos_jugadores_bajas", false);
  const [abierto, setAbierto] = useState(null);
  // Por grupo de color (o Competición de tardes), y sus calendarios de una vez (10/12/2026).
  const [grupo, setGrupo] = useFiltro("torneos_jugadores_grupo", "");
  const [periodo, setPeriodo] = useState(PERIODO_INICIAL);
  const [idioma, setIdioma] = useState("");
  const [bajando, setBajando] = useState(false);
  const [estado, setEstado] = useState("");

  useEffect(() => { getTorneosPorJugador().then(setFilas).catch((e) => setError(e.message)); }, []);

  const vis = useMemo(() => (filas || []).filter((f) =>
    (!soloAcademia || f.en_academia) && (verBajas || !f.de_baja || q.trim()) && (!grupo || f.grupo === grupo)
    && f.nombre.toLowerCase().includes(q.trim().toLowerCase())), [filas, q, soloAcademia, verBajas, grupo]);

  const grupos = useMemo(() => {
    const por = new Map();
    for (const f of filas || []) {
      if (f.en_academia && !por.has(f.grupo)) por.set(f.grupo, { clave: f.grupo, nombre: f.grupo_nombre, orden: f.grupo_orden });
    }
    return [...por.values()].sort((a, b) => a.orden - b.orden || a.nombre.localeCompare(b.nombre));
  }, [filas]);

  // Los que salen en el ZIP: los de la lista con ficha y algún torneo en esas fechas.
  const rango = rangoPeriodo(periodo);
  const conPdf = vis.filter((f) => f.jugador && f.torneos.some((t) => enPeriodo(t, rango)));
  const nombreGrupo = grupos.find((g) => g.clave === grupo)?.nombre || "";

  async function descargarZip() {
    setBajando(true); setEstado("");
    try {
      const f = await descargarCalendariosTorneos({ ids: conPdf.map((x) => x.jugador), periodo, idioma, grupo: nombreGrupo });
      const url = URL.createObjectURL(f.blob);
      Object.assign(document.createElement("a"), { href: url, download: f.nombre }).click();
      URL.revokeObjectURL(url);
      setEstado(`Descargado: ${f.nombre}`);
    } catch (e) { setEstado(e.message); }
    finally { setBajando(false); }
  }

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
        Pulsa una fila para desplegar todos sus torneos, o su nombre para ver su calendario, sacarlo en PDF y mandárselo a su familia.
        Los dados de baja salen al buscarlos por su nombre.
      </p>
      <div className="toolbar">
        <input className="search" placeholder="Buscar jugador…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="filtro-grupo" value={grupo} onChange={(e) => setGrupo(e.target.value)} aria-label="Grupo">
          <option value="">Todos los grupos</option>
          {grupos.map((g) => <option key={g.clave} value={g.clave}>{g.nombre}</option>)}
        </select>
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
      <div className="card calendarios-grupo">
        <h3>Calendarios en PDF de {nombreGrupo || "los de la lista"}</h3>
        <PeriodoPdf valor={periodo} onChange={setPeriodo} />
        <label>
          <span>Idioma</span>
          <select value={idioma} onChange={(e) => setIdioma(e.target.value)}>
            <option value="">El de cada familia</option>
            <option value="ES">Todos en español</option>
            <option value="EN">Todos en inglés</option>
          </select>
        </label>
        <button className="btn" onClick={descargarZip} disabled={bajando || !conPdf.length || conPdf.length > MAX_ZIP}>
          {bajando ? `Generando ${conPdf.length} PDF…` : `Descargar ${conPdf.length} PDF (ZIP)`}
        </button>
        {grupo && mandaEnTorneos() && (
          <Link className="btn ghost" href={`/torneos/correos?grupo=${encodeURIComponent(grupo)}`}>
            Mandarlo por correo a las familias…
          </Link>
        )}
        <p className="muted estado">
          {estado || (conPdf.length > MAX_ZIP
            ? `Como mucho ${MAX_ZIP} a la vez: elige un grupo.`
            : "Un PDF por jugador con torneos en esas fechas, con las normas de torneos al final. Tarda unos segundos por jugador.")}
        </p>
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
                              {t.torneo_por_validar && <span className="pill t-por-validar">Torneo por validar</span>}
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
