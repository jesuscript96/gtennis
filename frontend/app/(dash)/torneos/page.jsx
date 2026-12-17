"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  delParticipante, getPorConfirmar, getTorneos, getTorneosEntrenadores, getTorneosResumen, getUser, guardarTorneo, updParticipante,
  validarParticipantes, validarTorneos,
} from "../../../lib/api";
import { apuntaATorneos, mandaEnTorneos } from "../../../lib/perms";
import useFiltro from "../../../lib/useFiltro";
import ApuntarJugadores from "../../../components/ApuntarJugadores";
import DeshacerTorneos from "../../../components/DeshacerTorneos";
import SeleccionMultiple from "../../../components/SeleccionMultiple";
import {
  CERTEZA_AYUDA, CERTEZA_CLASS, CERTEZA_LABEL, ESTADO_AYUDA, ESTADO_CLASS, MESES, SUPERFICIES, diasHasta, fmtCorta, fmtRango, fmtSemana, hoyISO,
  inicioEfectivo, lunesDe, nombreCategoria, nombreSuperficie, semanasDe, semanasOcupadas, solapa,
} from "../../../lib/torneos";
import { confirmar } from "../../../lib/preguntar";

// El año en curso y el siguiente: en otoño ya se apuntan torneos de enero
// (03/11/2026: el calendario acababa el 31/12 y no salía uno de 2027).
const ANIO = new Date().getFullYear();
const ANIOS = [ANIO, ANIO + 1];
// ¿Sigue estando en el desplegable de fechas? («prox», «todo-2027», «2027-1»).
const mesVale = (m) => m === "prox" || ANIOS.some((a) => m === `todo-${a}` || m.startsWith(`${a}-`));
// Cada semana lleva un color (se repiten cada cinco) para leer el calendario de un vistazo.
const COLORES_SEMANA = 5;

// Desplegable(s) de «acompaña»: uno por entrenador ya asignado y otro para
// añadir. Solo ofrece a los que no están de vacaciones en las fechas del
// torneo; si ya acompaña a otro torneo esa misma semana, lo dice.
function AcompanaCell({ t, lunes, entrenadores, enSemana, onGuardar, puedeEditar }) {
  const disponibles = entrenadores.filter((e) =>
    !e.vacaciones.some((v) => solapa(v.fecha_inicio, v.fecha_fin, inicioEfectivo(t), t.fecha_fin)));
  const ids = t.acompanantes || [];
  if (!puedeEditar) {
    return <>{t.acompanantes_detalle.map((e) => e.nombre).join(", ") || <span className="muted">—</span>}</>;
  }
  const opcion = (e) => {
    const otro = enSemana(e.id, t, lunes);
    return <option key={e.id} value={e.id}>{e.nombre}{otro ? ` · ya en ${otro}` : ""}</option>;
  };
  function cambiar(i, valor) {
    const nuevos = [...ids];
    if (valor === "") nuevos.splice(i, 1); else nuevos[i] = Number(valor);
    onGuardar(t.id, { acompanantes: [...new Set(nuevos)] });
  }
  return (
    <div className="acomp-cell">
      {ids.map((id, i) => {
        const actual = entrenadores.find((e) => e.id === id);
        const deVacaciones = actual && !disponibles.includes(actual);
        const opts = deVacaciones ? [actual, ...disponibles] : disponibles;
        return (
          <select key={`${id}-${i}`} value={id} onChange={(e) => cambiar(i, e.target.value)}
            className={deVacaciones ? "vacas" : ""} title={deVacaciones ? "Está de vacaciones esas fechas" : ""}>
            <option value="">— quitar —</option>
            {opts.map(opcion)}
          </select>
        );
      })}
      <select value="" className="anadir" onChange={(e) => e.target.value && onGuardar(t.id, { acompanantes: [...new Set([...ids, Number(e.target.value)])] })}>
        <option value="">{ids.length ? "+ añadir otro entrenador…" : "Elegir…"}</option>
        {disponibles.filter((e) => !ids.includes(e.id)).map(opcion)}
      </select>
      {t.acompanante_nota && <span className="muted nota">{t.acompanante_nota}</span>}
    </div>
  );
}

// Jugadores del torneo: todos a la vista. Se arrastran a otro torneo, o se
// toca uno y luego se toca el torneo de destino (móvil).
// Desde el 09/12/2026 se valida aquí, en la semana del torneo: los que le
// tocan a quien mira llevan un ✓ (desde el 14/12/2026, el ✓ confirma).
// Desde el 10/12/2026 cada nombre lleva una × para quitarlo del torneo, esté
// validado o no, si quien mira puede (entrenador, head coach o dirección).
function JugadoresCell({ t, sel, setSel, onMover, puedeEditar, pendPorId, onValidar, onQuitar }) {
  const [over, setOver] = useState(false);
  const esDestino = sel && sel.torneo !== t.id;
  return (
    <div className={`torneo-jug${over ? " drop-ok" : ""}${esDestino ? " destino" : ""}`}
      onDragOver={(e) => { if (!puedeEditar) return; e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault(); setOver(false);
        const pid = Number(e.dataTransfer.getData("participante"));
        const desde = Number(e.dataTransfer.getData("torneo"));
        if (pid && desde !== t.id) onMover(pid, desde, t.id);
      }}
      onClick={() => { if (esDestino) { onMover(sel.id, sel.torneo, t.id); setSel(null); } }}>
      {t.jugadores.map((j) => {
        const validable = puedeEditar && pendPorId?.get(j.id)?.puede_validar;
        return (
        <span key={j.id} draggable={puedeEditar}
          className={`jug-chip${j.certeza === "VALIDADO_COACH" ? " falta-dir" : j.certeza !== "CONFIRMADO" ? " dudoso" : ""}${j.de_baja ? " baja" : ""}${sel?.id === j.id ? " sel" : ""}${puedeEditar ? " movible" : ""}${validable ? " te-toca" : ""}`}
          onDragStart={(e) => {
            e.dataTransfer.setData("participante", String(j.id));
            e.dataTransfer.setData("torneo", String(t.id));
            e.dataTransfer.effectAllowed = "move";
          }}
          onClick={(e) => {
            e.stopPropagation();
            if (!puedeEditar) return;
            setSel(sel?.id === j.id ? null : { id: j.id, torneo: t.id, nombre: j.nombre });
          }}
          title={[j.de_baja && "Dado de baja: ya no entrena en el club", j.apuntado_por_nombre && `Apuntado por ${j.apuntado_por_nombre}`,
            j.certeza !== "CONFIRMADO" && CERTEZA_AYUDA[j.certeza],
            puedeEditar && "Arrastra a otro torneo, o toca y luego toca el torneo de destino"].filter(Boolean).join(". ")}>
          {j.nombre}
          {validable && (
            <button type="button" className="jug-validar" title={`Confirmar a ${j.nombre}`} aria-label={`Confirmar a ${j.nombre}`}
              onClick={(e) => { e.stopPropagation(); onValidar([j.id]); }}>✓</button>
          )}
          {j.puede_quitar && onQuitar && (
            <button type="button" className="jug-quitar" title={`Quitar a ${j.nombre} de este torneo`}
              aria-label={`Quitar a ${j.nombre} de este torneo`}
              onClick={async (e) => {
                e.stopPropagation();
                if (await confirmar(`¿Quitar a ${j.nombre} de «${t.nombre}»? Se puede deshacer.`)) onQuitar(j.id);
              }}>×</button>
          )}
        </span>
        );
      })}
      {!t.jugadores.length && <span className="muted">{esDestino ? "soltar aquí" : "—"}</span>}
    </div>
  );
}

// Lo que falta por confirmar (25/11/2026): lo apuntado por los entrenadores
// y lo que ha apuntado o movido un head coach (por confirmar). Desde el
// 14/12/2026 lo confirman el head coach de su grupo o dirección. Desde el 09/12/2026 se valida en la semana de cada
// torneo, en el calendario («Validar los N de esta semana» o el ✓ de cada
// jugador): arriba solo queda cuántos te tocan y en qué semanas, para no tener
// un listado gigantesco antes de los torneos. El entrenador sigue viendo la
// lista de lo que apuntó él (es corta y desde ahí lo puede quitar).
function PorValidar({ filas, puedeEditar, onAccion, hoy, onIrA }) {
  if (!filas?.length) return null;
  const fila = (p) => (
    <li key={p.id}>
      <b>{p.jugador ? <Link href={`/torneos/jugadores/${p.jugador}`}>{p.nombre}</Link> : p.nombre}</b>
      <Link href={`/torneos/${p.torneo_detalle.id}`}>{p.torneo_detalle.nombre}</Link>
      <span className={`pill ${CERTEZA_CLASS[p.certeza]}`} title={CERTEZA_AYUDA[p.certeza]}>{CERTEZA_LABEL[p.certeza]}</span>
      <span className="muted">
        {fmtRango(p.torneo_detalle.qualy_inicio || p.torneo_detalle.fecha_inicio, p.torneo_detalle.fecha_fin)}
        {p.torneo_detalle.cierre_inscripcion && ` · cierra el ${fmtCorta(p.torneo_detalle.cierre_inscripcion)}`}
        {p.apuntado_por_nombre && ` · apuntado por ${p.apuntado_por_mi ? "ti" : p.apuntado_por_nombre}`}
        {p.validado_coach_por_nombre && p.espera === "confirmar" && p.validado_coach_por_nombre !== p.apuntado_por_nombre
          && ` · movido por ${p.validado_coach_por_nombre}`}
        {p.detalle && ` · «${p.detalle}»`}
      </span>
      <span className="row-actions">
        {p.puede_validar && (
          <button type="button" className="btn sm ghost" onClick={() => onAccion(() => validarParticipantes([p.id]))}>Confirmar</button>
        )}
        {p.puede_quitar && (
          <button type="button" className="btn sm danger" onClick={() => onAccion(() => delParticipante(p.id))}>Quitar</button>
        )}
      </span>
    </li>
  );
  if (!puedeEditar) {
    return (
      <div className="card cierres-card por-confirmar">
        <div className="cierres-head">Lo que has apuntado y falta confirmar</div>
        <ul className="cierres-lista">{filas.map(fila)}</ul>
      </div>
    );
  }
  const mias = filas.filter((p) => p.puede_validar);
  const deHC = filas.filter((p) => p.espera === "head_coach" && !p.puede_validar);
  const porConf = filas.filter((p) => p.espera === "confirmar" && !p.puede_validar);
  // Cada uno en la primera semana del torneo que sale en el calendario (la
  // de hoy si ya ha empezado).
  const primerLunes = lunesDe(hoy);
  const porSemana = new Map();
  for (const p of mias) {
    const l = lunesDe(p.torneo_detalle.fecha_inicio);
    const lunes = l < primerLunes ? primerLunes : l;
    porSemana.set(lunes, (porSemana.get(lunes) || 0) + 1);
  }
  const semanas = [...porSemana.entries()].sort(([a], [b]) => (a < b ? -1 : 1));
  return (
    <div className="card cierres-card por-confirmar">
      <div className="cierres-head">Por confirmar · {mias.length ? `te toca${mias.length > 1 ? "n" : ""} ${mias.length}` : "nada tuyo"}</div>
      {semanas.length > 0 && (
        <div className="pv-semanas">
          {semanas.map(([lunes, n]) => (
            <button key={lunes} type="button" className="pv-semana" onClick={() => onIrA(lunes)}
              title="Ir a esa semana del calendario">
              Semana {fmtSemana(lunes)} <b>{n}</b>
            </button>
          ))}
        </div>
      )}
      <p className="muted por-validar-ayuda">
        Se confirma en la semana de cada torneo: «Confirmar» en la cabecera de la semana, o el ✓ de cada jugador.
        Lo que apuntas o mueves queda por confirmar hasta que le des al ✓. Para reasignar, arrastra el jugador a otro torneo.
        {deHC.length > 0 && ` Esperan a su head coach: ${deHC.length}.`}
        {porConf.length > 0 && ` Por confirmar de otros grupos: ${porConf.length}.`}
      </p>
    </div>
  );
}

// Torneos por validar (14/12/2026), aparte de confirmar a los jugadores: a
// muchos torneos al final no se va. Los valida cualquier head coach o
// dirección, lo haya dado de alta quien sea. Como lo de los jugadores, se hace
// en la semana de cada torneo: aquí solo cuántos y en qué semanas.
function TorneosPorValidar({ torneos, hoy, onIrA }) {
  if (!torneos?.length) return null;
  const primerLunes = lunesDe(hoy);
  const porSemana = new Map();
  for (const t of torneos) {
    const l = lunesDe(t.fecha_inicio);
    const lunes = l < primerLunes ? primerLunes : l;
    porSemana.set(lunes, (porSemana.get(lunes) || 0) + 1);
  }
  const semanas = [...porSemana.entries()].sort(([a], [b]) => (a < b ? -1 : 1));
  return (
    <div className="card cierres-card por-validar-torneos">
      <div className="cierres-head">
        Torneos por validar · {torneos.length} con jugadores
      </div>
      <div className="pv-semanas">
        {semanas.map(([lunes, n]) => (
          <button key={lunes} type="button" className="pv-semana t" onClick={() => onIrA(lunes)}
            title="Ir a esa semana del calendario">
            Semana {fmtSemana(lunes)} <b>{n}</b>
          </button>
        ))}
      </div>
      <p className="muted por-validar-ayuda">
        Se valida el torneo con «✓ Validar torneo» en su fila o «Validar» en la cabecera de la semana. Lo valida cualquier
        head coach o dirección. Es aparte de confirmar a los jugadores: a la familia le sale confirmado con las dos cosas.
      </p>
    </div>
  );
}

export default function TorneosPage() {
  const hoy = hoyISO();
  const [items, setItems] = useState(null);
  const [resumen, setResumen] = useState(null);
  const [entrenadores, setEntrenadores] = useState([]);
  const [error, setError] = useState("");
  // Los filtros se quedan puestos al refrescar (15/12/2026).
  const [q, setQ] = useFiltro("torneos_q", "");
  // Varios circuitos a la vez (26/11/2026); vacío = todos.
  const [circuitos, setCircuitos] = useFiltro("torneos_circuitos", []);
  const [mes, setMes] = useFiltro("torneos_mes", "prox", mesVale);
  const [soloConJug, setSoloConJug] = useFiltro("torneos_con_jugadores", false);
  const [sel, setSel] = useState(null);
  // Sube con cada cambio, para que «Deshacer» sepa cuál es el último.
  const [tick, setTick] = useState(0);
  // Semanas con el desplegable de «sin jugadores» abierto. Al buscar se
  // abren todas: si no, un torneo encontrado por su nombre quedaría oculto.
  const [abiertas, setAbiertas] = useState(() => new Set());
  const verSin = (lunes) => abiertas.has(lunes) || q.trim() !== "";
  const alternar = (lunes) => setAbiertas((a) => {
    const n = new Set(a);
    if (n.has(lunes)) n.delete(lunes); else n.add(lunes);
    return n;
  });
  const puedeEditar = mandaEnTorneos();
  const apunta = apuntaATorneos();
  const miId = getUser()?.id;
  const [pendientes, setPendientes] = useState([]);
  // Lo que ha pasado al apuntar a varios desde el calendario (10/12/2026).
  const [hecho, setHecho] = useState(null);

  const rango = useMemo(() => {
    // «Desde hoy» no tiene final; «todo-2027» es el año entero; «2027-01», un mes.
    if (mes === "prox") return { desde: hoy, hasta: "" };
    if (mes.startsWith("todo-")) { const a = mes.slice(5); return { desde: `${a}-01-01`, hasta: `${a}-12-31` }; }
    const [a, m] = mes.split("-").map(Number);
    return { desde: `${a}-${String(m).padStart(2, "0")}-01`, hasta: `${a}-${String(m).padStart(2, "0")}-${new Date(a, m, 0).getDate()}` };
  }, [mes, hoy]);

  const cargar = useCallback(() => getTorneos({ q, circuito: circuitos, ...rango, con_jugadores: soloConJug ? 1 : "" })
    .then(setItems).catch((e) => setError(e.message)), [q, circuitos, rango, soloConJug]);

  const cargarResumen = useCallback(() => getTorneosResumen().then(setResumen).catch(() => {}), []);
  useEffect(() => { cargarResumen(); }, [cargarResumen]);
  const cargarPendientes = useCallback(() => {
    if (apunta) getPorConfirmar().then(setPendientes).catch(() => {});
  }, [apunta]);
  useEffect(() => { cargarPendientes(); }, [cargarPendientes]);
  // Lo que falta por validar, por participación: el calendario pone el ✓ y el
  // botón de cada semana con esto (09/12/2026).
  const pendPorId = useMemo(() => new Map((pendientes || []).map((p) => [p.id, p])), [pendientes]);
  useEffect(() => { setItems(null); cargar(); }, [cargar]);
  useEffect(() => {
    getTorneosEntrenadores(rango.desde, rango.hasta).then(setEntrenadores).catch(() => {});
  }, [rango]);

  // Semanas: cada torneo sale en todas las de sus fechas (un circuito de fines
  // de semana de un mes sale en las cuatro); la previa no cuenta. Solo las
  // semanas del tramo elegido.
  const recienCreado = useCallback((t) => Boolean(miId && t.creado_por === miId && t.created_at
    && Date.now() - Date.parse(t.created_at) < 24 * 3600 * 1000), [miId]);
  const semanas = useMemo(() => {
    const primerLunes = lunesDe(rango.desde);
    const porLunes = new Map();
    for (const t of items || []) {
      const ss = semanasDe(t);
      ss.forEach((lunes, i) => {
        if (lunes < primerLunes || (rango.hasta && lunes > rango.hasta)) return;
        let g = porLunes.get(lunes);
        if (!g) { g = { lunes, items: [], con: [], sin: [] }; porLunes.set(lunes, g); }
        const fila = { t, lunes, n: i + 1, total: ss.length };
        g.items.push(fila);
        // Primero los torneos a los que va alguien; el resto, plegado debajo,
        // lo haya dado de alta quien sea (09/12/2026: los creados en la app
        // salían siempre a la vista y llenaban el calendario de filas vacías).
        // Solo el que acabas de crear tú sale a la vista durante un día, para
        // que no parezca que no se ha guardado.
        (t.jugadores.length || recienCreado(t) ? g.con : g.sin).push(fila);
      });
    }
    // En cada semana, primero los amarillos (M, W, Challenger, ATP, WTA y los
    // de Dani), luego los de Pablo y luego los de Santi; el resto después, en
    // su orden (04 y 15/12/2026).
    const porCreador = (a, b) => (a.t.orden_creador ?? 3) - (b.t.orden_creador ?? 3);
    for (const g of porLunes.values()) { g.con.sort(porCreador); g.sin.sort(porCreador); }
    return [...porLunes.values()].sort((a, b) => (a.lunes < b.lunes ? -1 : 1));
  }, [items, rango, recienCreado]);

  // ¿Este entrenador ya acompaña a otro torneo que también ocupa esta semana?
  const enSemana = useCallback((entId, t, lunes) => {
    const otro = (items || []).find((x) => x.id !== t.id && (x.acompanantes || []).includes(entId)
      && semanasOcupadas(x).includes(lunes));
    return otro ? otro.nombre.slice(0, 28) : "";
  }, [items]);

  async function guardarCampo(id, body) {
    setError("");
    try {
      const nuevo = await guardarTorneo(id, body);
      setItems((xs) => xs.map((x) => (x.id === id ? { ...x, ...nuevo, jugadores: x.jugadores } : x)));
      setTick((n) => n + 1);
    } catch (e) { setError(e.message); }
  }

  async function mover(pid, desde, hasta) {
    setError("");
    // Se mueve en pantalla al instante y se confirma con el servidor.
    let chip;
    setItems((xs) => xs.map((x) => {
      if (x.id === desde) { chip = x.jugadores.find((j) => j.id === pid); return { ...x, jugadores: x.jugadores.filter((j) => j.id !== pid) }; }
      return x;
    }));
    setItems((xs) => xs.map((x) => (x.id === hasta && chip ? { ...x, jugadores: [...x.jugadores, chip].sort((a, b) => a.nombre.localeCompare(b.nombre)) } : x)));
    try { await updParticipante(pid, { torneo: hasta }); setTick((n) => n + 1); cargarPendientes(); }
    catch (e) { setError(e.message); cargar(); }
  }

  // Desde «Por validar» a su semana del calendario. Si los filtros la
  // esconden, se vuelve a «Desde hoy» sin filtros y se baja al cargar.
  const [irA, setIrA] = useState(null);
  const irASemana = useCallback((lunes) => {
    const el = document.getElementById(`sem-${lunes}`);
    if (el) { el.scrollIntoView({ block: "start" }); return; }
    // Sin la lista vieja, para bajar cuando llegue la nueva y no antes.
    setItems(null); setMes("prox"); setQ(""); setCircuitos([]); setSoloConJug(false); setIrA(lunes);
  }, []);
  useEffect(() => {
    if (!irA || !items) return;
    const el = document.getElementById(`sem-${irA}`);
    if (el) el.scrollIntoView({ block: "start" });
    setIrA(null);
  }, [irA, items]);

  // Varios jugadores apuntados desde la fila de un torneo (10/12/2026).
  function apuntados(t, r) {
    setHecho({ torneo: t.nombre, ...r });
    setTick((n) => n + 1); cargar(); cargarPendientes(); cargarResumen();
  }

  // Validar o quitar desde «Por validar».
  async function accionPendiente(fn) {
    setError("");
    try { await fn(); setTick((n) => n + 1); cargar(); cargarPendientes(); cargarResumen(); }
    catch (e) { setError(e.message); }
  }
  // Validar torneos (14/12/2026): si no se ha podido ninguno, que se vea por qué.
  const validarT = (ids) => accionPendiente(async () => {
    const r = await validarTorneos(ids);
    if (!r.validados && r.saltados.length) throw new Error(r.saltados[0]);
  });

  // Una fila de torneo del calendario.
  function filaTorneo({ t, lunes, n, total }) {
    const pasado = t.fecha_fin < hoy;
    const enCurso = inicioEfectivo(t) <= hoy && t.fecha_fin >= hoy;
    const enPrevia = enCurso && hoy < t.fecha_inicio;
    const dCierre = diasHasta(t.cierre_inscripcion);
    const dBorrado = diasHasta(t.fecha_borrado);
    // En amarillo, los M, W, Challenger, ATP y WTA, y los que da de alta Dani
    // Gimeno (`orden.py`, 04 y 15/12/2026).
    const clases = [pasado ? "pasado" : enCurso ? "en-curso" : "", t.amarillo ? "fila-grupo color-amarillo" : ""];
    return (
      <tr key={`${lunes}-${t.id}`} className={clases.filter(Boolean).join(" ")}>
        <td className="td-fechas" data-label="Fechas">
          <div className="fechas-bloque">
            <div>{fmtRango(t.fecha_inicio, t.fecha_fin)}{enCurso && <span className="pill live">{enPrevia ? "previa en juego" : "en juego"}</span>}</div>
            {t.qualy_inicio && <div className="previa">Previa {fmtRango(t.qualy_inicio, t.qualy_fin || t.qualy_inicio)}</div>}
            {(total > 1 || t.solo_fines_semana) && (
              <div className="torneo-sub">
                {total > 1 && <span className="pill semana-n">semana {n} de {total}</span>}
                {t.solo_fines_semana && <span className="pill finde">fines de semana</span>}
              </div>
            )}
          </div>
        </td>
        <td data-label="Torneo">
          <Link href={`/torneos/${t.id}`} className="torneo-link">{t.nombre}</Link>
          {t.estado === "POR_VALIDAR" && (
            <div className="torneo-por-validar">
              <span className="pill t-por-validar" title={ESTADO_AYUDA.POR_VALIDAR}>Torneo por validar</span>
              {puedeEditar && (
                <button type="button" className="btn sm val-torneo" onClick={() => validarT([t.id])}
                  title="Validar el torneo (los jugadores se confirman aparte)">✓ Validar torneo</button>
              )}
            </div>
          )}
          <div className="torneo-sub">
            {t.circuito && <span className="pill circ">{t.circuito}</span>}
            {t.nivel && <span className="pill nivel">{t.nivel}</span>}
            {puedeEditar ? (
              <select className={`sup-select${t.superficie ? ` sup-${t.superficie}` : ""}`} value={t.superficie || ""}
                title="Superficie" onChange={(e) => guardarCampo(t.id, { superficie: e.target.value })}>
                <option value="">Superficie…</option>
                {SUPERFICIES.map((s) => <option key={s.codigo} value={s.codigo}>{s.nombre}</option>)}
              </select>
            ) : t.superficie && <span className={`pill sup sup-${t.superficie}`}>{nombreSuperficie(t.superficie)}</span>}
            {(t.categorias || []).map((c) => <span key={c} className="pill cat">{nombreCategoria(c)}</span>)}
            {t.lugar && <span className="muted">· {t.lugar}</span>}
          </div>
        </td>
        <td className="td-cierre" data-label="Cierre / borrado">
          {t.cierre_inscripcion ? (
            <>
              {fmtCorta(t.cierre_inscripcion)}
              {dCierre !== null && dCierre >= 0 && dCierre <= 7 && !pasado && (
                <span className="pill pend">{dCierre === 0 ? "hoy" : `${dCierre} d`}</span>
              )}
            </>
          ) : <span className="muted">—</span>}
          {t.fecha_borrado && (
            <div className="borrado" title="Fecha límite de borrado">
              borrado {fmtCorta(t.fecha_borrado)}
              {dBorrado !== null && dBorrado >= 0 && dBorrado <= 7 && !pasado && (
                <span className="pill pend">{dBorrado === 0 ? "hoy" : `${dBorrado} d`}</span>
              )}
            </div>
          )}
        </td>
        <td className="td-coach" data-label="Acompaña">
          <AcompanaCell t={t} lunes={lunes} entrenadores={entrenadores} enSemana={enSemana}
            onGuardar={guardarCampo} puedeEditar={puedeEditar} />
          {/* Debajo de los entrenadores, los jugadores (10/12/2026). */}
          {apunta && !pasado && t.estado !== "CANCELADO" && (
            <ApuntarJugadores torneoId={t.id} yaApuntados={t.jugadores.map((j) => j.jugador).filter(Boolean)}
              onHecho={(r) => apuntados(t, r)}
              ayuda={puedeEditar ? "" : "Lo confirma tu head coach."} />
          )}
        </td>
        <td className="td-jug" data-label="Jugadores">
          <JugadoresCell t={t} sel={sel} setSel={setSel} onMover={mover} puedeEditar={puedeEditar}
            pendPorId={pendPorId} onValidar={(ids) => accionPendiente(() => validarParticipantes(ids))}
            onQuitar={(id) => accionPendiente(() => delParticipante(id))} />
        </td>
        <td className="td-estado">
          {t.estado === "CANCELADO" && <span className={`pill ${ESTADO_CLASS[t.estado]}`}>{t.estado_display}</span>}
        </td>
      </tr>
    );
  }
  return (
    <div>
      <div className="page-head">
        <h1>Calendario de torneos</h1>
        {apunta && (
          <div className="row-actions">
            <DeshacerTorneos tick={tick} onDeshecho={() => { cargar(); cargarResumen(); cargarPendientes(); }} />
            {puedeEditar && <Link href="/torneos/nuevo" className="btn">+ Nuevo torneo</Link>}
          </div>
        )}
      </div>
      {puedeEditar ? (
        <p className="help">
          Semana a semana: cada torneo sale en las semanas de sus fechas; la previa no cuenta y se indica en la fila. En «Acompaña»
          caben varios entrenadores («+ añadir otro entrenador…»); solo se ofrecen los que no están de vacaciones esas fechas
          (ir de torneo no cuenta como vacaciones). Debajo, <b>«+ Apuntar jugadores…»</b>: se marcan varios a la vez,
          ordenados por grupos (el tuyo primero); los que ya no entrenan salen al escribir su nombre o con «Ver también los de baja».
          Los jugadores se pueden
          <b> arrastrar de un torneo a otro</b> (en el móvil: tocar el jugador y luego el torneo de destino).
          Los nombres en <span className="jug-chip dudoso">naranja</span> esperan al head coach (los ha apuntado un
          entrenador o son dudas del Excel) y los <span className="jug-chip falta-dir">azules</span> están por confirmar
          (los ha apuntado o movido un head coach). Los confirman, con el ✓, su head coach o dirección.
          {" "}Aparte, el torneo se valida: los que da de alta un head coach salen <span className="pill t-por-validar">Torneo por validar</span>
          {" "}hasta que cualquier head coach o dirección le da a «✓ Validar torneo». A la familia le sale confirmado cuando
          el jugador está confirmado y el torneo validado.
          {" "}Los M, W, Challenger, ATP y WTA (los dé de alta quien los dé) y los que da de alta Dani salen
          en <span className="leyenda-amarillo">amarillo</span>; en cada semana van primero, luego los de Pablo y luego los de Santi.
        </p>
      ) : apunta ? (
        <p className="help">
          Semana a semana: cada torneo sale en todas las semanas que dura, con quién
          acompaña y qué jugadores van. Para <b>apuntar a tus jugadores</b>, usa «+ Apuntar jugadores…» en la fila del
          torneo (puedes marcar varios a la vez): lo confirma tu head coach. Los nombres en <span className="jug-chip dudoso">naranja</span> esperan al head
          coach y los <span className="jug-chip falta-dir">azules</span> están por confirmar. Los torneos
          {" "}<span className="pill t-por-validar">Torneo por validar</span> esperan a que los valide un head coach o dirección.
          {" "}Los M, W, Challenger, ATP y WTA (los dé de alta quien los dé) y los que da de alta Dani salen
          en <span className="leyenda-amarillo">amarillo</span>; en cada semana van primero, luego los de Pablo y luego los de Santi.
        </p>
      ) : (
        <p className="help">
          Semana a semana: cada torneo sale en todas las semanas que dura, con quién
          acompaña y qué jugadores van. Es solo consulta: los cambios los hacen los head coaches y dirección.
          Los nombres en <span className="jug-chip dudoso">naranja</span> esperan al head coach y los
          <span className="jug-chip falta-dir">azules</span> están por confirmar. Los torneos
          {" "}<span className="pill t-por-validar">Torneo por validar</span> esperan a que los valide un head coach o dirección.
          {" "}Los M, W, Challenger, ATP y WTA (los dé de alta quien los dé) y los que da de alta Dani salen
          en <span className="leyenda-amarillo">amarillo</span>; en cada semana van primero, luego los de Pablo y luego los de Santi.
        </p>
      )}

      {puedeEditar && <TorneosPorValidar torneos={resumen?.por_validar} hoy={hoy} onIrA={irASemana} />}
      <PorValidar filas={pendientes} puedeEditar={puedeEditar} onAccion={accionPendiente} hoy={hoy} onIrA={irASemana} />

      {resumen && (
        <div className="metrics">
          <div className="metric"><div className="label">Torneos en el calendario</div><div className="value">{resumen.total}</div></div>
          <div className="metric"><div className="label">Con jugadores apuntados</div><div className="value">{resumen.con_jugadores}</div></div>
          <div className="metric"><div className="label">En juego esta semana</div><div className="value">{resumen.en_curso}</div></div>
          <div className="metric"><div className="label">Cierres en 3 semanas</div><div className="value">{resumen.proximos_cierres.length}</div></div>
        </div>
      )}

      {resumen?.proximos_cierres?.length > 0 && (
        <div className="card cierres-card">
          <div className="cierres-head">Próximos cierres de inscripción</div>
          <ul className="cierres-lista">
            {resumen.proximos_cierres.map((t) => {
              const dias = diasHasta(t.cierre_inscripcion);
              return (
                <li key={t.id}>
                  <span className={`cierre-dias${dias <= 3 ? " urgente" : ""}`}>
                    {dias === 0 ? "hoy" : dias === 1 ? "mañana" : `${dias} días`}
                  </span>
                  <Link href={`/torneos/${t.id}`}>{t.nombre}</Link>
                  <span className="muted">cierra el {fmtCorta(t.cierre_inscripcion)}{t.fecha_borrado ? ` · borrado hasta el ${fmtCorta(t.fecha_borrado)}` : ""} · empieza el {fmtCorta(t.fecha_inicio)} · {t.n_jugadores} jug.</span>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      <div className="toolbar torneos-toolbar">
        <input className="search" placeholder="Buscar torneo, ciudad, jugador o coach…" value={q}
          onChange={(e) => setQ(e.target.value)} />
        <select className="filtro-select" value={mes} onChange={(e) => setMes(e.target.value)}>
          <option value="prox">Desde hoy</option>
          {ANIOS.map((a) => (
            <optgroup key={a} label={String(a)}>
              <option value={`todo-${a}`}>Todo {a}</option>
              {MESES.map((m, i) => (
                <option key={m} value={`${a}-${i + 1}`}>{m[0].toUpperCase() + m.slice(1)} {a}</option>
              ))}
            </optgroup>
          ))}
        </select>
        <SeleccionMultiple
          opciones={(resumen?.circuitos || []).map((c) => ({ valor: c.nombre, etiqueta: c.nombre, n: c.n }))}
          valores={circuitos} onChange={setCircuitos} todos="Todos los circuitos" plural="circuitos" />
        <label className="check filtro-check">
          <input type="checkbox" checked={soloConJug} onChange={(e) => setSoloConJug(e.target.checked)} />
          Solo con jugadores
        </label>
      </div>

      {sel && (
        <div className="mover-bar">
          <span>Moviendo a <b>{sel.nombre}</b>: toca el torneo de destino.</span>
          <button type="button" className="btn ghost sm" onClick={() => setSel(null)}>Cancelar</button>
        </div>
      )}
      {error && <p className="err">{error}</p>}
      {hecho && (
        <div className={`aviso-apuntar${hecho.saltados.length ? " con-saltados" : ""}`} role="status">
          <span>
            {hecho.apuntados ? <><b>{hecho.apuntados === 1 ? "1 jugador apuntado" : `${hecho.apuntados} jugadores apuntados`}</b> a «{hecho.torneo}».</>
              : <>No se ha apuntado a nadie a «{hecho.torneo}».</>}
            {hecho.saltados.length > 0 && <> No se pudo: {hecho.saltados.join("; ")}.</>}
          </span>
          <button type="button" className="btn ghost sm" onClick={() => setHecho(null)}>Cerrar</button>
        </div>
      )}
      {!items && !error && <p className="msg">Cargando torneos…</p>}
      {items && items.length === 0 && <p className="msg">No hay torneos con esos filtros.</p>}

      {items && items.length > 0 && (
        <div className="card">
          <table className="data tabla-torneos">
            <thead>
              <tr><th>Fechas</th><th>Torneo</th><th>Cierre / borrado</th><th>Acompaña</th><th>Jugadores</th><th></th></tr>
            </thead>
            {semanas.map((s, i) => {
              const color = `sem-${i % COLORES_SEMANA}`;
              const conJug = s.items.filter((f) => f.t.jugadores.length).length;
              const sinJug = s.items.length - conJug;
              // Lo que le toca validar a quien mira en los torneos que empiezan
              // esta semana (o la primera que se ve, si ya habían empezado), como
              // en el recuento de arriba; los que vienen de la semana anterior
              // llevan su ✓ en cada jugador (09/12/2026).
              // Los torneos con jugadores por validar de la semana (14/12/2026).
              const torneosAValidar = puedeEditar
                ? s.con.filter((f) => f.t.estado === "POR_VALIDAR").map((f) => f.t.id) : [];
              const aValidar = puedeEditar ? [...new Set(s.items
                .filter((f) => f.n === 1 || f.lunes === lunesDe(rango.desde))
                .flatMap((f) => f.t.jugadores.filter((j) => pendPorId.get(j.id)?.puede_validar).map((j) => j.id)))] : [];
              return (
                <tbody key={s.lunes} className={`semana ${color}`}>
                  <tr className="fila-semana" id={`sem-${s.lunes}`}>
                    <td colSpan={6}>
                      <span className="sem-marca" />
                      <b>Semana {fmtSemana(s.lunes)}</b>
                      <span className="muted"> · {conJug} con jugadores{sinJug ? ` · ${sinJug} sin jugadores` : ""}</span>
                      {torneosAValidar.length > 0 && (
                        <button type="button" className="btn sm ghost sem-validar" onClick={() => validarT(torneosAValidar)}
                          title="Validar los torneos con jugadores de esta semana que están por validar">
                          ✓ Validar {torneosAValidar.length === 1 ? "el torneo" : `los ${torneosAValidar.length} torneos`} de esta semana
                        </button>
                      )}
                      {aValidar.length > 0 && (
                        <button type="button" className="btn sm sem-validar"
                          onClick={() => accionPendiente(() => validarParticipantes(aValidar))}
                          title="Confirmar a los jugadores de esta semana que te tocan (los del ✓)">
                          ✓ Confirmar {aValidar.length === 1 ? "1 jugador" : `los ${aValidar.length}`} de esta semana
                        </button>
                      )}
                      {puedeEditar && (
                        <Link className="link-mas" href={`/torneos/nuevo?desde=${s.lunes}`}>+ añadir un torneo esta semana</Link>
                      )}
                    </td>
                  </tr>
                  {s.con.map(filaTorneo)}
                  {s.sin.length > 0 && (
                    <tr className="fila-otros">
                      <td colSpan={6}>
                        <button type="button" className="btn-otros" aria-expanded={verSin(s.lunes)}
                          onClick={() => alternar(s.lunes)}>
                          <span className="flecha">{verSin(s.lunes) ? "▾" : "▸"}</span>
                          {verSin(s.lunes) ? "Ocultar" : "Ver"}{" "}
                          {s.sin.length === 1
                            ? (s.con.length ? "el otro torneo" : "el torneo")
                            : `${s.con.length ? "los otros" : "los"} ${s.sin.length} torneos`} de la semana sin jugadores
                        </button>
                      </td>
                    </tr>
                  )}
                  {verSin(s.lunes) && s.sin.map(filaTorneo)}
                </tbody>
              );
            })}
          </table>
        </div>
      )}
    </div>
  );
}
