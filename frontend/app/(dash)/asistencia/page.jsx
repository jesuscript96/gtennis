"use client";

import Link from "next/link";
import { Fragment, useEffect, useRef, useState } from "react";
import { descargarAsistencia, getAsistencia, getAsistenciaDe } from "../../../lib/api";
import { Periodo, Sesion } from "../../../components/Asistencia";
import { SIN_ENTRENO, enlacePersona, esFecha, horas, listaFestivos, listaMotivos, mesDe } from "../../../lib/asistencia";
import { fmtCorta, hoyISO } from "../../../lib/torneos";
import useFiltro from "../../../lib/useFiltro";

/** Asistencia › Por periodo (18/12/2026): cuánto ha entrenado cada jugador y
 * cuántas clases ha dado cada entrenador entre dos fechas, con lo que quedó
 * guardado cada día. El nombre abre sus sesiones una a una, y el Excel lleva
 * todo para la contabilidad. Dirección y Administración. */

const n = (v) => (v ? v : <span className="res-nada">—</span>);

// [clave, cabecera, qué se pinta, por qué se ordena]
const JUGADORES = [
  ["dias", "Días", (j) => n(j.dias), (j) => j.dias],
  ["entrena", "Sesiones", (j) => n(j.entrena), (j) => j.entrena],
  ["faltas", "Faltas", (j) => n(j.faltas), (j) => j.faltas],
  ["asistencia", "Asistencia", (j) => (j.asistencia === null ? n(0) : `${j.asistencia} %`), (j) => j.asistencia ?? -1],
  ["tardias", "Avisadas tarde", (j) => n(j.tardias), (j) => j.tardias],
  ["sin_pista", "Sin pista", (j) => n(j.sin_pista), (j) => j.sin_pista],
];
const ENTRENADORES = [
  ["dias", "Días", (e) => n(e.dias), (e) => e.dias],
  ["clases", "Clases", (e) => n(e.clases), (e) => e.clases],
  ["minutos", "Horas", (e) => (e.minutos ? horas(e.minutos) : n(0)), (e) => e.minutos],
  ["dias_fuera", "Días que no estuvo", (e) => n(e.dias_fuera), (e) => e.dias_fuera],
  ["faltas", "Clases que no estuvo", (e) => n(e.faltas), (e) => e.faltas],
  ["sin_pista", "Libre, sin pista", (e) => n(e.sin_pista), (e) => e.sin_pista],
];

function Sesiones({ periodo, persona, deEntrenador }) {
  const [lista, setLista] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let vale = true;
    const campo = deEntrenador ? "entrenador" : "jugador";
    getAsistenciaDe(periodo, { [campo]: persona.id ?? "", nombre: persona.nombre })
      .then((l) => vale && setLista(l)).catch((e) => vale && setError(e.message));
    return () => { vale = false; };
  }, [periodo, persona, deEntrenador]);
  if (error) return <p className="err">{error}</p>;
  if (!lista) return <p className="muted">Cargando…</p>;
  return (
    <>
      <p className="as-a-ficha">
        <Link href={enlacePersona({ ...persona, tipo: deEntrenador ? "entrenador" : "jugador" })}>Ver su calendario y sus torneos</Link>
      </p>
      <ul className="as-sesiones">{lista.map((s, i) => <Sesion key={i} s={s} deEntrenador={deEntrenador} />)}</ul>
    </>
  );
}

function Tabla({ filas, columnas, periodo, deEntrenador, total }) {
  const [orden, setOrden] = useState({ col: "nombre", baja: false });
  const [abierto, setAbierto] = useState(null);
  const clave = (p) => p.id ?? p.nombre;
  const valor = columnas.find(([k]) => k === orden.col)?.[3];
  const lista = valor ? [...filas].sort((a, b) => (orden.baja ? valor(b) - valor(a) : valor(a) - valor(b))) : filas;
  const ordenar = (col) => setOrden((o) => (
    o.col !== col ? { col, baja: true } : o.baja ? { col, baja: false } : { col: "nombre", baja: false }));
  return (
    <div className="card res-card">
      <table className="data res-tabla as-tabla">
        <thead>
          <tr>
            <th>{deEntrenador ? "Entrenador" : "Jugador"}</th>
            {columnas.map(([k, t]) => (
              <th key={k} className="as-num" aria-sort={orden.col === k ? (orden.baja ? "descending" : "ascending") : undefined}>
                <button type="button" onClick={() => ordenar(k)}>
                  {t}{orden.col === k ? (orden.baja ? " ↓" : " ↑") : ""}
                </button>
              </th>
            ))}
            <th>{deEntrenador ? "Por qué no estuvo" : "Motivos de las faltas"}</th>
          </tr>
        </thead>
        <tbody>
          {lista.length === 0 && <tr><td className="msg" colSpan={columnas.length + 2}>{total ? "Nadie con ese nombre." : "Nada guardado en estas fechas."}</td></tr>}
          {lista.map((p) => {
            const on = abierto === clave(p);
            return (
              <Fragment key={clave(p)}>
                <tr className={on ? "as-abierta" : ""}>
                  <td data-label={deEntrenador ? "Entrenador" : "Jugador"} className="res-nombre">
                    <button type="button" className="as-nombre" aria-expanded={on} onClick={() => setAbierto(on ? null : clave(p))}>
                      <span className="as-flecha" aria-hidden="true">{on ? "▾" : "▸"}</span>
                      {p.nombre}
                      {p.division ? <span className="fd-div">D{p.division}</span> : null}
                      {p.invitado && !/\(invitad/i.test(p.nombre) ? <span className="res-chip info">Invitado</span> : null}
                    </button>
                  </td>
                  {columnas.map(([k, t, pinta]) => <td key={k} data-label={t} className="as-num">{pinta(p)}</td>)}
                  <td data-label="Motivos" className="res-notas">{listaMotivos(p.motivos) || <span className="res-nada">—</span>}</td>
                </tr>
                {on && (
                  <tr className="as-desplegada">
                    <td colSpan={columnas.length + 2}><Sesiones periodo={periodo} persona={p} deEntrenador={deEntrenador} /></td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Lo que hay que saber de esos días antes de fiarse de las sumas. */
function Avisos({ d }) {
  const cuentan = d.dias.filter((x) => x.sin_entreno !== "DIA");
  const sinEntreno = d.dias.filter((x) => x.sin_entreno);
  const rehechos = d.dias.filter((x) => x.reconstruido);
  const faltan = d.sin_guardar;
  return (
    <div className="as-avisos">
      <p><b>{cuentan.length}</b> {cuentan.length === 1 ? "día de entreno" : "días de entreno"} en estas fechas.</p>
      {sinEntreno.length > 0 && (
        <p>No se entrenó: {sinEntreno.map((x, i) => (
          <span key={x.fecha}>
            {i ? ", " : ""}<Link href={`/asistencia/dia?fecha=${x.fecha}`}>{fmtCorta(x.fecha)}</Link>
            {x.sin_entreno !== "DIA" ? ` ${SIN_ENTRENO[x.sin_entreno]}` : ""}{x.sin_entreno_motivo ? ` (${x.sin_entreno_motivo})` : ""}
          </span>
        ))}.</p>
      )}
      {d.festivos.length > 0 && <p>Festivos: {listaFestivos(d.festivos)}.</p>}
      {faltan.length > 0 && (
        <p>
          Sin cuadrante, no hay datos: {faltan.length <= 8 ? faltan.map(fmtCorta).join(", ")
            : `${faltan.length} días, entre el ${fmtCorta(faltan[0])} y el ${fmtCorta(faltan.at(-1))}`}.
        </p>
      )}
      {rehechos.length > 0 && (
        <p>
          {rehechos.length === d.dias.length ? "Estos días se han" : `Los ${rehechos.length} primeros se han`} sacado del
          cuadrante y las faltas que seguían en la app, no de lo guardado cada noche: puede faltar quien se dio de baja después.
        </p>
      )}
    </div>
  );
}

export default function AsistenciaPage() {
  const [periodo, setPeriodo] = useFiltro("asistencia_periodo", mesDe(hoyISO()),
    (p) => esFecha(p?.desde) && esFecha(p?.hasta) && p.desde <= p.hasta);
  const [vista, setVista] = useFiltro("asistencia_vista", "jugadores");
  const [q, setQ] = useState("");
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [cargando, setCargando] = useState(false);
  const [bajando, setBajando] = useState(false);
  const pedido = useRef(null);

  useEffect(() => {
    pedido.current = periodo;
    setCargando(true);
    setError("");
    getAsistencia(periodo)
      .then((r) => { if (pedido.current === periodo) setD(r); })
      .catch((e) => { if (pedido.current === periodo) setError(e.message); })
      .finally(() => { if (pedido.current === periodo) setCargando(false); });
  }, [periodo]);

  async function excel() {
    setBajando(true);
    setError("");
    try {
      const f = await descargarAsistencia(periodo);
      const url = URL.createObjectURL(f.blob);
      Object.assign(document.createElement("a"), { href: url, download: f.nombre }).click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e.message); }
    finally { setBajando(false); }
  }

  const deEntrenador = vista === "entrenadores";
  const busca = q.trim().toLowerCase();
  const todos = d ? d[vista] : [];
  const filas = todos.filter((p) => !busca || p.nombre.toLowerCase().includes(busca));

  return (
    <div className="as">
      <div className="page-head res-cab">
        <h1>Asistencia</h1>
        <button type="button" className="btn" onClick={excel} disabled={bajando || !d?.dias.length}>
          {bajando ? "Preparando…" : "Descargar Excel"}
        </button>
      </div>
      <p className="help">
        Cada día de entreno se guarda solo a las 21:00: quién entrenó, con quién y en qué pista, quién faltó y por qué, y qué
        clases dio cada entrenador. Si después se corrige una falta o una pista de ese día, se pone al día y queda apuntado quién
        lo cambió. Cuenta como entrenado quien estaba en el cuadrante sin falta apuntada; mañana y tarde son dos sesiones.
      </p>

      <Periodo periodo={periodo} setPeriodo={setPeriodo} />

      {error && <p className="err">{error}</p>}
      {!d ? (!error && <p className="msg">Cargando…</p>) : (
        <div className={`fd-cuerpo${cargando ? " fd-cargando" : ""}`} aria-busy={cargando}>
          <Avisos d={d} />
          <div className="as-barra">
            <div className="tabs-inv" role="group" aria-label="Qué se ve">
              {[["jugadores", "Jugadores"], ["entrenadores", "Entrenadores"]].map(([k, t]) => (
                <button key={k} type="button" className={`chip${vista === k ? " on" : ""}`} aria-pressed={vista === k}
                  onClick={() => setVista(k)}>{t}</button>
              ))}
            </div>
            <input className="eval-busca" type="search" placeholder={deEntrenador ? "Buscar entrenador" : "Buscar jugador"}
              value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <Tabla key={`${vista}-${d.desde}-${d.hasta}`} filas={filas} total={todos.length} deEntrenador={deEntrenador}
            columnas={deEntrenador ? ENTRENADORES : JUGADORES} periodo={periodo} />
        </div>
      )}
    </div>
  );
}
