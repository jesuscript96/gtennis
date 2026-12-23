"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { Periodo, Sesion } from "../../../../components/Asistencia";
import { descargarAsistenciaPersona, getAsistenciaPersona, getPersonasAsistencia } from "../../../../lib/api";
import {
  enlacePersona, esFecha, horas, listaFestivos, listaMotivos, mesDe, mesesDe, temporadaDe,
} from "../../../../lib/asistencia";
import { canVisit } from "../../../../lib/perms";
import { fmtCorta, fmtLarga, fmtRango, hoyISO } from "../../../../lib/torneos";
import useFiltro from "../../../../lib/useFiltro";

/** Asistencia › Por persona (23/12/2026): un jugador o un entrenador, qué días
 * ha entrado en el cuadrante entre dos fechas y a qué torneos ha ido.
 * Dirección y Administración. */

const TIPO = { jugador: "Jugador", entrenador: "Entrenador" };
const sinTildes = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const parametros = (p) => ({ [p.tipo]: p.id ?? "", ...(p.id ? {} : { nombre: p.nombre }) });
const una = (n, uno, varios) => (n === 1 ? uno : varios);

function Elegir({ personas, elegida, onElegir }) {
  const [q, setQ] = useState("");
  const [abierto, setAbierto] = useState(false);
  const [activa, setActiva] = useState(0);
  const lista = useMemo(() => {
    const trozos = sinTildes(q).split(/\s+/).filter(Boolean);
    return personas.filter((p) => trozos.every((t) => sinTildes(p.nombre).includes(t))).slice(0, 60);
  }, [personas, q]);
  const elegir = (p) => { onElegir(p); setQ(""); setAbierto(false); };
  function tecla(e) {
    if (e.key === "Escape") setAbierto(false);
    if (e.key === "Enter" && abierto && lista[activa]) { e.preventDefault(); elegir(lista[activa]); }
    const paso = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (paso) {
      e.preventDefault();
      setAbierto(true);
      const i = Math.max(0, Math.min(lista.length - 1, activa + (abierto ? paso : 0)));
      setActiva(i);
      document.getElementById(`ap-op-${i}`)?.scrollIntoView({ block: "nearest" });
    }
  }
  return (
    <div className="ap-elegir" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setAbierto(false)}>
      <input type="search" role="combobox" aria-expanded={abierto} aria-controls="ap-opciones" aria-autocomplete="list"
        aria-activedescendant={abierto && lista[activa] ? `ap-op-${activa}` : undefined} autoComplete="off"
        aria-label="Buscar jugador o entrenador"
        placeholder={elegida ? "Cambiar de jugador o entrenador" : "Buscar jugador o entrenador"}
        value={q} onFocus={() => setAbierto(true)} onClick={() => setAbierto(true)} onKeyDown={tecla}
        onChange={(e) => { setQ(e.target.value); setActiva(0); setAbierto(true); }} />
      {abierto && (
        <ul className="ap-opciones" id="ap-opciones" role="listbox">
          {lista.length === 0 && <li className="nadie">Nadie con ese nombre.</li>}
          {lista.map((p, i) => (
            <li key={`${p.tipo}-${p.id ?? p.nombre}`} id={`ap-op-${i}`} role="option" aria-selected={i === activa}
              className={i === activa ? "on" : ""} onMouseEnter={() => setActiva(i)}
              onMouseDown={(e) => e.preventDefault()} onClick={() => elegir(p)}>
              {p.nombre}
              <span>{[TIPO[p.tipo], p.division && `D${p.division}`, p.baja && "de baja"].filter(Boolean).join(" · ")}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Cifras({ r, deEntrenador }) {
  const filas = [
    [r.dias, deEntrenador ? una(r.dias, "día con clase", "días con clase") : una(r.dias, "día entrenado", "días entrenados")],
    [r.sesiones, deEntrenador ? una(r.sesiones, "clase", "clases") : una(r.sesiones, "sesión", "sesiones")],
    deEntrenador && [horas(r.minutos), "en pista"],
    [r.faltas, deEntrenador ? una(r.faltas, "clase que no estuvo", "clases que no estuvo") : una(r.faltas, "falta", "faltas")],
    [r.torneos, una(r.torneos, "torneo", "torneos")],
    [r.dias_torneo, una(r.dias_torneo, "día de torneo", "días de torneo")],
  ].filter(Boolean);
  return <dl className="ap-cifras">{filas.map(([n, t]) => <div key={t}><dt>{t}</dt><dd>{n}</dd></div>)}</dl>;
}

function Calendario({ d }) {
  const que = Object.fromEntries(d.dias.map((x) => [x.fecha, x.que]));
  const conSesion = new Set(d.sesiones.map((s) => s.fecha));
  const nombres = {
    HECHO: d.tipo === "entrenador" ? "Dio clase" : "Entrenó", TORNEO: "Torneo",
    FALTA: d.tipo === "entrenador" ? "No estuvo" : "Faltó",
    SIN_PISTA: d.tipo === "entrenador" ? "Libre, sin pista" : "Sin pista", SIN_ENTRENO: "No hubo entreno",
  };
  const usados = new Set(Object.values(que));
  return (
    <>
      <p className="ap-leyenda">
        {Object.entries(nombres).filter(([k]) => usados.has(k)).map(([k, t]) => (
          <span key={k}><i className={`ap-${k}`} aria-hidden="true" />{t}</span>
        ))}
      </p>
      <div className="ap-meses">
        {mesesDe(d).map((m) => (
          <section key={m.mes} className="ap-mes">
            <h3>{m.nombre}</h3>
            <div className="ap-dias">
              {["L", "M", "X", "J", "V", "S", "D"].map((x) => <small key={x} aria-hidden="true">{x}</small>)}
              {m.dias.map((f, i) => {
                if (!f) return <span key={i} />;
                const n = Number(f.slice(8));
                const titulo = que[f] ? `${fmtCorta(f)}: ${nombres[que[f]]}` : undefined;
                const clase = `ap-dia${que[f] ? ` ap-${que[f]}` : ""}${f < d.desde || f > d.hasta ? " fuera" : ""}`;
                return conSesion.has(f)
                  ? <Link key={i} className={clase} title={titulo} aria-label={titulo} href={`/asistencia/dia?fecha=${f}`}>{n}</Link>
                  : <span key={i} className={clase} title={titulo}>{n}</span>;
              })}
            </div>
          </section>
        ))}
      </div>
    </>
  );
}

function Torneos({ titulo, lista, vacio, nota }) {
  if (!lista.length && !vacio) return null;
  const veTorneos = canVisit("/torneos"); // Administración no entra en Torneos
  return (
    <section className="as-bloque">
      <h2>{titulo}{lista.length ? ` (${lista.length})` : ""}</h2>
      {nota && <p className="help">{nota}</p>}
      {lista.length === 0 ? <p className="muted">{vacio}</p> : (
        <ul className="as-lista ap-torneos">
          {lista.map((t) => {
            const con = t.acompanantes.length ? `con ${t.acompanantes.join(" y ")}` : t.acompanante_nota;
            return (
              <li key={t.id}>
                <span>
                  {veTorneos ? <Link href={`/torneos/${t.id}`}><b>{t.nombre}</b></Link> : <b>{t.nombre}</b>}
                  {t.en_el_club > 0 && (
                    <span className="res-chip pend ap-aviso">
                      {t.en_el_club === t.dias ? "Todos esos días estaba" : `${t.en_el_club} de ${t.dias} días estaba`} en el cuadrante
                    </span>
                  )}
                </span>
                <span className="muted">
                  {[fmtRango(t.fecha_inicio, t.fecha_fin), t.lugar, t.circuito, con].filter(Boolean).join(" · ")}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function Avisos({ d }) {
  const hoy = hoyISO();
  const faltan = d.sin_guardar;
  return (
    <div className="as-avisos">
      {listaMotivos(d.resumen.motivos) && <p>Motivos: {listaMotivos(d.resumen.motivos)}.</p>}
      {d.resumen.sin_pista > 0 && (
        <p>{d.tipo === "entrenador" ? "Libre, sin pista" : "Le tocaba y se quedó sin pista"}: {d.resumen.sin_pista} {una(d.resumen.sin_pista, "vez", "veces")}.</p>
      )}
      {d.desde < d.primer_dia && <p>Los entrenamientos se guardan desde el {fmtLarga(d.primer_dia)}; los torneos salen también de antes.</p>}
      {d.festivos.length > 0 && <p>Festivos: {listaFestivos(d.festivos)}.</p>}
      {faltan.length > 0 && <p>Días sin cuadrante, sin datos de entreno: {faltan.length <= 8 ? faltan.map(fmtCorta).join(", ") : faltan.length}.</p>}
      {d.reconstruidos > 0 && <p>{d.reconstruidos} {una(d.reconstruidos, "día se ha", "días se han")} sacado del cuadrante que seguía en la app, no de lo guardado cada noche.</p>}
      {d.hasta >= hoy && <p>El día de hoy se guarda a las 21:00. Los torneos que aún no han empezado no salen.</p>}
    </div>
  );
}

export default function PersonaPage() {
  const [personas, setPersonas] = useState(null);
  const [quien, setQuien] = useState(null);
  const [periodo, setPeriodo] = useFiltro("asistencia_periodo", mesDe(hoyISO()),
    (p) => esFecha(p?.desde) && esFecha(p?.hasta) && p.desde <= p.hasta);
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [cargando, setCargando] = useState(false);
  const [bajando, setBajando] = useState(false);
  const pedido = useRef(0);

  // La persona va en la dirección, para volver a ella al recargar o enlazarla.
  useEffect(() => {
    getPersonasAsistencia().then((l) => {
      setPersonas(l);
      const p = new URLSearchParams(window.location.search);
      const tipo = p.has("entrenador") ? "entrenador" : "jugador";
      const suya = l.find((x) => x.tipo === tipo && (p.get(tipo) ? String(x.id) === p.get(tipo) : !x.id && x.nombre === p.get("nombre")));
      if (suya) setQuien(suya);
    }).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!quien) return;
    window.history.replaceState(null, "", enlacePersona(quien));
    const n = ++pedido.current;
    setCargando(true);
    setError("");
    getAsistenciaPersona(periodo, parametros(quien))
      .then((r) => { if (pedido.current === n) setD(r); })
      .catch((e) => { if (pedido.current === n) { setError(e.message); setD(null); } })
      .finally(() => { if (pedido.current === n) setCargando(false); });
  }, [quien, periodo]);

  async function excel() {
    setBajando(true);
    setError("");
    try {
      const f = await descargarAsistenciaPersona(periodo, parametros(quien));
      if (!f) throw new Error("Esa ficha ya no existe.");
      const url = URL.createObjectURL(f.blob);
      Object.assign(document.createElement("a"), { href: url, download: f.nombre }).click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e.message); }
    finally { setBajando(false); }
  }

  const hoy = hoyISO();
  const atajos = [["Este mes", mesDe(hoy)], ["Mes anterior", mesDe(hoy, -1)], ["Temporada", temporadaDe(hoy)]];
  const deEntrenador = d?.tipo === "entrenador";
  return (
    <div className="as">
      <div className="page-head res-cab">
        <h1>Por persona</h1>
        <button type="button" className="btn" onClick={excel} disabled={bajando || !d || cargando}>
          {bajando ? "Preparando…" : "Descargar Excel"}
        </button>
      </div>
      <p className="help">
        Elige a un jugador o a un entrenador para ver qué días ha entrado en el cuadrante y a qué torneos ha ido. Un torneo
        cuenta como asistido si el jugador está confirmado y el torneo, validado; si esos días estaba entrenando en el club, va aparte y no suma.
      </p>
      {personas && <Elegir personas={personas} elegida={quien} onElegir={setQuien} />}
      <Periodo periodo={periodo} setPeriodo={setPeriodo}>
        <div className="ap-atajos">
          {atajos.map(([t, p]) => (
            <button key={t} type="button" className="btn ghost sm" onClick={() => setPeriodo(p)}
              aria-pressed={p.desde === periodo.desde && p.hasta === periodo.hasta}>{t}</button>
          ))}
        </div>
      </Periodo>
      {error && <p className="err">{error}</p>}
      {!personas && !error && <p className="msg">Cargando…</p>}
      {personas && !quien && <p className="msg">Busca a alguien por su nombre para empezar.</p>}
      {quien && !d && !error && <p className="msg">Cargando…</p>}
      {quien && d && (
        <div className={`fd-cuerpo${cargando ? " fd-cargando" : ""}`} aria-busy={cargando}>
          <h2 className="ap-nombre">{d.nombre}</h2>
          <p className="muted">{[TIPO[d.tipo], quien.division && `División ${quien.division}`, quien.baja && "de baja"].filter(Boolean).join(" · ")}</p>
          <Cifras r={d.resumen} deEntrenador={deEntrenador} />
          <Avisos d={d} />
          <Calendario d={d} />
          <Torneos titulo={deEntrenador ? "Torneos a los que ha acompañado" : "Torneos a los que ha ido"}
            lista={d.torneos.filter((t) => t.asistido)} vacio="Ninguno en estas fechas." />
          <Torneos titulo="Confirmado, pero estaba entrenando" lista={d.torneos.filter((t) => t.dudoso)}
            nota="Estuvo en el cuadrante 3 días o más de los del torneo, o todos si fue más corto. Seguramente no fue: no suman en el total." />
          <Torneos titulo="Torneos sin confirmar" lista={d.torneos.filter((t) => !t.asistido && !t.dudoso)} />
          <section className="as-bloque">
            <h2>{deEntrenador ? "Clases" : "Entrenamientos"}, día a día</h2>
            {d.sesiones.length ? (
              <ul className="as-sesiones">{d.sesiones.map((s, i) => <Sesion key={i} s={s} deEntrenador={deEntrenador} />)}</ul>
            ) : <p className="muted">Nada guardado en estas fechas.</p>}
          </section>
        </div>
      )}
    </div>
  );
}
