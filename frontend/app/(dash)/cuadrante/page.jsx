"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Avatar from "../../../components/Avatar";
import { useIsMobile } from "../../../lib/useIsMobile";
import { useAlDia } from "../../../lib/useAlDia";
import { SUPERFICIE_LABEL, SUPERFICIE_COLOR } from "../../../lib/format";
import {
  getCuadrante,
  getLatestSemana,
  getPanel,
  generarSemana,
  regenerarTarde,
  publicarSemana,
  despublicarSemana,
  swapAsignacion,
  manualAssign,
  moverAsignacion,
  moverPista,
  setCoach,
  removeAsignacion,
  deshacerSemana,
  soltarAsignacion,
  getCambios,
  resource,
  borrarNoDisponible,
  borrarFestivo,
} from "../../../lib/api";
import { EtiquetaNoDisponible, VentanaNoDisponible, mapaNoDisponibles } from "../../../components/NoDisponibles";
import { AvisoDomingo, AvisoFestivo, AvisoSinGenerar, BanquilloFestivo, VentanaFestivo, esFestivo } from "../../../components/Festivos";
import { SateliteDelDia, VentanaSatelite } from "../../../components/Satelites";
import { navRole, puede } from "../../../lib/perms";
import CuadranteSemana from "../../../components/CuadranteSemana";
import { confirmar } from "../../../lib/preguntar";
import { hoyISO, sumaDias } from "../../../lib/torneos";

const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
// El domingo solo se llena a mano (30/12/2026): ni se genera ni se rehace.
const DOMINGO = 6;
// La fecha ISO del día `dia` de la semana que empieza en `lunes`.
function fechaDelDia(lunes, dia) {
  const [y, m, d] = String(lunes).split("-").map(Number);
  const f = new Date(y, m - 1, d + dia);
  return `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}-${String(f.getDate()).padStart(2, "0")}`;
}
// Falta declarada después de colocarle: sale tachado y no se mueve a nadie.
const tituloFalta = (f) => (f
  ? `Falta: ${f.motivo}${f.tardia ? " (avisada tras el corte)" : ""}. Muévelo a mano.`
  : undefined);
const ESTADO_COLOR = {
  DISPONIBLE: "var(--st-disponible)",
  AUSENCIA_JUGADOR: "var(--st-ausencia)",
  CALENTAMIENTO: "var(--st-calentamiento)",
  EN_TORNEO: "var(--st-torneo)",
  CLIMATOLOGIA: "var(--st-clima)",
  AUSENCIA_COACH: "var(--st-coach)",
};
const ESTADO_LABEL = {
  AUSENCIA_JUGADOR: "Ausencia",
  CALENTAMIENTO: "Calentamiento",
  EN_TORNEO: "En torneo",
  CLIMATOLOGIA: "Climatología",
  AUSENCIA_COACH: "Ausencia coach",
};
// «Viene además» viene: no se pinta como no disponible.
const noDisponible = (estado) => estado && estado !== "DISPONIBLE" && estado !== "EXTRA";

function setDrag(e, payload) {
  e.dataTransfer.setData("application/json", JSON.stringify(payload));
  e.dataTransfer.effectAllowed = "move";
}
const overOn = (e) => { e.preventDefault(); e.currentTarget.classList.add("drop-ok"); };
const overOff = (e) => e.currentTarget.classList.remove("drop-ok");
function readDrag(e) {
  try { return JSON.parse(e.dataTransfer.getData("application/json")); } catch { return null; }
}

// Extrae el banquillo (jugadores sin pista) de la respuesta de /panel.
// Desde el 19/11/2026 el panel solo trae a quien ese día debería entrenar:
// `faltas = false` da los que vienen y no tienen pista (el banquillo de
// verdad); `faltas = true`, los que les tocaba pero tienen falta («No vienen
// hoy», plegado, para forzarles pista si hace falta).
function benchPlayers(panel, faltas = false) {
  if (!panel) return [];
  const out = [];
  for (const g of [...(panel.por_entrenador || []), ...(panel.sin_entrenador || [])]) {
    for (const j of g.jugadores || []) {
      // Los que solo venían en la parte festiva van aparte (`benchFestivo`).
      if (j.festivo && !j.viene) continue;
      if (!j.tiene_asignacion && !!j.falta === faltas) {
        out.push({ id: j.id, nombre: j.nombre, foto: j.foto_url, division: j.division_nivel, coach: g.entrenador?.nombre, estado: j.estado, aviso: j.aviso });
      }
    }
  }
  out.sort((a, b) => (a.nombre || "").localeCompare(b.nombre || ""));
  return out;
}

// Los que entrenarían en la parte festiva del día y no están puestos en ella.
// Pueden tener pista en la otra parte.
function benchFestivo(panel) {
  return [...(panel?.por_entrenador || []), ...(panel?.sin_entrenador || [])]
    .flatMap((g) => (g.jugadores || []).filter((j) => j.festivo).map((j) => (
      { id: j.id, nombre: j.nombre, foto: j.foto_url, division: j.division_nivel, coach: g.entrenador?.nombre, estado: j.estado })))
    .sort((a, b) => (a.nombre || "").localeCompare(b.nombre || ""));
}


const YA_ENTRENADA = "Esta semana ya se ha entrenado y se queda como fue. Si algo no pasó así, cámbialo a mano en la pista.";
// El miércoles por la tarde y el sábado no hay tarde, y el domingo va a mano: no se ofrece rehacerla.
const CON_TARDE = (dia) => dia !== 2 && dia !== 5 && dia !== DOMINGO;
// Cuánta gente se espera que entrene cada día (17/12/2026): jugadores
// distintos con pista; quien tiene falta todo el día no cuenta.
const tituloJugadores = (n, d) => `${n} ${n === 1 ? "jugador entrena" : "jugadores entrenan"} el ${d.toLowerCase()} (cada uno contado una vez aunque esté en varias franjas; sin contar a quien tiene falta)`;
const MESES_C = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const fechaCorta = (iso) => { const [, m, d] = String(iso).split("-").map(Number); return `${d} ${MESES_C[m - 1]}`; };

// La semana que se abre: la que contiene pasado mañana si ya existe (así, en
// cuanto el sábado se genera el lunes, se abre la semana nueva, como antes con
// «la última creada»); si no, la última anterior; si no, la más reciente.
// Una semana creada con mucha antelación no se abre sola.
async function semanaPorDefecto(guardar) {
  const lista = [...(await resource("semanas").list())].sort((a, b) => (a.fecha_inicio < b.fecha_inicio ? 1 : -1));
  guardar(lista);
  if (!lista.length) return null;
  const ref = new Date();
  ref.setDate(ref.getDate() + 2);
  const dow = (ref.getDay() + 6) % 7;
  const lunes = new Date(ref.getFullYear(), ref.getMonth(), ref.getDate() - dow);
  const iso = `${lunes.getFullYear()}-${String(lunes.getMonth() + 1).padStart(2, "0")}-${String(lunes.getDate()).padStart(2, "0")}`;
  return lista.find((x) => x.fecha_inicio === iso) || lista.find((x) => x.fecha_inicio < iso) || lista[0];
}

function Inner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const qpSemana = searchParams.get("semana");
  const [semanaId, setSemanaId] = useState(null);
  // Una sola pantalla (10/11/2026): vista de día o de semana y selector de semana.
  const [vista, setVista] = useState(searchParams.get("vista") === "semana" ? "semana" : "dia");
  const [semanas, setSemanas] = useState([]);
  // Mover, rehacer, deshacer y publicar: quien tenga «Toca el cuadrante»
  // (decisión 1). El resto lo ve sin botones que luego fallen.
  const editable = puede("toca_cuadrante");
  const [dia, setDia] = useState(0);
  const [data, setData] = useState(null);
  const [panel, setPanel] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const isMobile = useIsMobile();
  const [turnoIdx, setTurnoIdx] = useState(0);
  const [sel, setSel] = useState(null); // selección táctil (móvil): {k, jugador?, entrenador?, asignacion?, label}
  const [showRehacerMenu, setShowRehacerMenu] = useState(false);
  // Cuántos cambios a mano se pueden deshacer, de más reciente a más antiguo.
  const [cambios, setCambios] = useState([]);
  // Pistas no disponibles (21/12/2026): dirección, Administración y head
  // coaches. `cerrarPista` abre la ventana para marcar una.
  const puedeCerrar = puede("cierra_pistas");
  const [cerrarPista, setCerrarPista] = useState(null);
  // Festivos (22/12/2026): los declara y los quita dirección.
  const declaraFestivos = navRole() === "direccion";
  const [ponerFestivo, setPonerFestivo] = useState(false);
  // A qué satélite se va (22/12/2026): el bloque que se está indicando.
  const [satelite, setSatelite] = useState(null);

  // Lo que cambien otros se ve sin recargar (28/12/2026). `cambio` sube con
  // cada carga o cambio propio: lo pedido antes se descarta para no volver
  // atrás. Con algo a medias (alguien elegido, una ventana abierta) se espera.
  const cambio = useRef(0);
  const enCurso = useRef(0);
  useAlDia(async () => {
    if (!semanaId || !data || busy || enCurso.current || sel || cerrarPista
      || ponerFestivo || satelite || showRehacerMenu) return;
    const n = cambio.current;
    const [cua, pan, cam] = await Promise.all([
      getCuadrante(semanaId, dia), getPanel(semanaId, dia), getCambios(semanaId).catch(() => null),
    ]);
    if (n !== cambio.current) return;
    setData(cua);
    setPanel(pan);
    if (Array.isArray(cam)) setCambios(cam);
  });

  async function load(id, d) {
    cambio.current += 1;
    setError(null);
    try {
      const sid = id ?? (await semanaPorDefecto(setSemanas))?.id;
      if (!sid) { setError("No hay semanas. Crea una en Semanas y pulsa Generar."); return; }
      setSemanaId(sid);
      const [cua, pan, cam] = await Promise.all([
        getCuadrante(sid, d), getPanel(sid, d), getCambios(sid).catch(() => []),
      ]);
      setData(cua);
      setPanel(pan);
      setCambios(Array.isArray(cam) ? cam : []);
    } catch (e) {
      setError(String(e.message || e));
    }
  }

  useEffect(() => {
    load(qpSemana ? Number(qpSemana) : null, dia);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dia, qpSemana]);

  useEffect(() => {
    resource("semanas").list()
      .then((l) => setSemanas([...l].sort((a, b) => (a.fecha_inicio < b.fecha_inicio ? 1 : -1))))
      .catch(() => {});
  }, []);

  // Se ha indicado un satélite, aquí o en la ventana de aviso de hoy.
  useEffect(() => {
    const recargar = () => { if (semanaId) load(semanaId, dia); };
    window.addEventListener("gt-satelite", recargar);
    return () => window.removeEventListener("gt-satelite", recargar);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [semanaId, dia]);

  // La semana elegida va en la dirección (?semana=), como cuando se entra desde
  // «Todas las semanas»: así no se pierde al cambiar de día o de vista.
  function cambiarSemana(id) {
    setSemanaId(id);
    setData(null);
    const q = new URLSearchParams(searchParams.toString());
    q.set("semana", String(id));
    router.replace(`/cuadrante?${q.toString()}`);
  }

  // Deshacer dice antes qué va a deshacer, cuándo se hizo y quién.
  async function deshacerConAviso() {
    const c = cambios[0];
    if (!c) return;
    const cuando = c.creado_at ? new Date(c.creado_at).toLocaleString("es-ES", { weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
    if (!await confirmar(`¿Deshacer «${c.descripcion}»?\n\n${[cuando, c.por ? `por ${c.por}` : ""].filter(Boolean).join(" · ")}\n\nEl cuadrante vuelve a como estaba justo antes de ese cambio.`)) return;
    await run("deshacer", () => deshacerSemana(semanaId));
  }

  async function run(label, fn) {
    setBusy(label);
    cambio.current += 1;
    try { await fn(); await load(semanaId, dia); }
    catch (e) { setError(String(e.message || e)); }
    finally { setBusy(null); }
  }

  // Operación de drag&drop: ejecuta y recarga; muestra el error de la API si lo hay.
  async function op(fn) {
    if (!editable) return;
    setError(null);
    cambio.current += 1;
    enCurso.current += 1;
    try { await fn(); await load(semanaId, dia); }
    catch (e) {
      let msg = String(e.message || e);
      try { msg = JSON.parse(msg).error || msg; } catch {}
      setError(msg);
    } finally { enCurso.current -= 1; }
  }

  function onDropCell(ctx) {
    return (e) => {
      e.preventDefault(); overOff(e);
      const s = readDrag(e);
      if (!s) return;
      if (s.k === "bj") op(() => manualAssign({ jugador_id: s.jugador, semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista }));
      // Traer a alguien de otra pista: así se abre una pista vacía sin tener
      // que intercambiarlo con nadie.
      else if (s.k === "cj") op(() => moverAsignacion({ asignacion: s.asignacion, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista }));
      else if (s.k === "be") op(() => setCoach({ semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista, entrenador_id: s.entrenador }));
      // Entrenador arrastrado desde otra pista a una celda sin entrenador: se
      // traslada, no se duplica.
      else if (s.k === "cc") op(() => setCoach({ semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista, entrenador_id: s.entrenadorId, desde_pista: s.pista, desde_turno: s.turno, desde_dia: s.dia }));
      // Pista entera: se muda si la de destino está vacía, y si no, se
      // intercambian las dos.
      else if (s.k === "pista") op(() => moverPista({ semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista, desde_pista: s.pista, desde_turno: s.turno, desde_dia: s.dia }));
    };
  }
  // Con hueco en la pista de destino se mueve —y la de origen se queda sin
  // él, que es como se rompe una pista—; con la pista completa se intercambian.
  // «Hueco» es respecto a los dos jugadores de siempre, no al máximo de cuatro.
  function hayHueco(ocupacion, densidad) {
    return (ocupacion || 0) < (densidad || 2);
  }
  function onDropPlayer(targetAsig, ctx, ocupacion, densidad) {
    return (e) => {
      e.preventDefault(); e.stopPropagation(); overOff(e);
      const s = readDrag(e);
      if (!s) return;
      if (s.k === "cj" && s.asignacion !== targetAsig) {
        if (hayHueco(ocupacion, densidad)) op(() => moverAsignacion({ asignacion: s.asignacion, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista }));
        else op(() => swapAsignacion(s.asignacion, targetAsig, "jugador"));
      }
      else if (s.k === "bj") op(() => manualAssign({ jugador_id: s.jugador, semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista }));
      else if (s.k === "be") op(() => setCoach({ semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista, entrenador_id: s.entrenador }));
    };
  }
  function onDropCoach(targetAsig, ctx) {
    return (e) => {
      e.preventDefault(); e.stopPropagation(); overOff(e);
      const s = readDrag(e);
      if (!s) return;
      if (s.k === "cc" && s.asignacion !== targetAsig) op(() => swapAsignacion(s.asignacion, targetAsig, "entrenador"));
      else if (s.k === "be") op(() => setCoach({ semana: ctx.semana, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista, entrenador_id: s.entrenador }));
    };
  }
  function onDropBench(e) {
    e.preventDefault(); overOff(e);
    const s = readDrag(e);
    if (!s) return;
    if (s.k === "cj") op(() => removeAsignacion(s.asignacion));
    // Un entrenador al banquillo se queda sin pista, sin tener que cambiarlo
    // por otro.
    else if (s.k === "cc") op(() => setCoach({ semana: semanaId, dia: s.dia, turno: s.turno, pista: s.pista, entrenador_id: null }));
  }

  // ----- Interacción táctil (móvil): tocar origen → tocar destino -----
  function pick(next) {
    if (!editable) return;
    setSel((cur) =>
      cur && cur.k === next.k && cur.jugador === next.jugador &&
      cur.entrenador === next.entrenador && cur.asignacion === next.asignacion
        ? null : next
    );
  }
  // Coloca la selección actual en una pista (ctx) según lo que ya haya en ella.
  function placeOnCell(ctx, items, densidad) {
    if (!sel) return;
    const s = sel;
    const firstPlayer = (items || []).find((a) => a.jugador_nombre);
    const coachAsig = items && items[0] && items[0].entrenador_nombre ? items[0].id : null;
    const ocupacion = (items || []).filter((a) => a.jugador_nombre).length;
    if (s.k === "pista") op(() => moverPista({ ...ctx, desde_pista: s.pista, desde_turno: s.turno, desde_dia: s.dia }));
    else if (s.k === "bj") op(() => manualAssign({ jugador_id: s.jugador, ...ctx }));
    else if (s.k === "cj") {
      if (hayHueco(ocupacion, densidad)) op(() => moverAsignacion({ asignacion: s.asignacion, dia: ctx.dia, turno: ctx.turno, pista: ctx.pista }));
      else if (firstPlayer && firstPlayer.id !== s.asignacion) op(() => swapAsignacion(s.asignacion, firstPlayer.id, "jugador"));
    }
    else if (s.k === "be") op(() => setCoach({ ...ctx, entrenador_id: s.entrenador }));
    else if (s.k === "cc") {
      if (coachAsig && coachAsig !== s.asignacion) op(() => swapAsignacion(s.asignacion, coachAsig, "entrenador"));
      else if (!coachAsig) op(() => setCoach({ ...ctx, entrenador_id: s.entrenadorId, desde_pista: s.pista, desde_turno: s.turno, desde_dia: s.dia }));
    }
    setSel(null);
  }
  function placeOnBench() {
    if (sel && sel.k === "cj") op(() => removeAsignacion(sel.asignacion));
    else if (sel && sel.k === "cc") op(() => setCoach({ semana: semanaId, dia: sel.dia, turno: sel.turno, pista: sel.pista, entrenador_id: null }));
    setSel(null);
  }

  async function abrirPista(c) {
    const cuando = c.turno_codigo ? `en ${c.turno_codigo}` : "todo el día";
    if (!await confirmar(`¿Volver a abrir la pista ${c.pista_numero} (${c.sede}) ${cuando}?\n\nEl motor podrá volver a usarla al rehacer.`)) return;
    await run("abrir", () => borrarNoDisponible(c.id));
  }

  async function quitarFestivo() {
    if (!await confirmar(`¿Quitar el festivo del ${DIAS[dia].toLowerCase()}?\n\nEse día vuelve a entrenarse. Para que el motor coloque a la gente hay que rehacerlo.`)) return;
    await run("festivo", () => borrarFestivo(data.festivo.id));
  }

  if (error && !data) return <div><p className="err">{error}</p></div>;
  if (!data) return <p className="msg">Cargando cuadrante…</p>;

  const ndMap = mapaNoDisponibles(data.no_disponibles, data.turnos);
  const fechaHoy = fechaDelDia(data.semana.fecha_inicio, dia);
  const ventanaCerrar = cerrarPista && (
    <VentanaNoDisponible
      titulo={`Pista ${cerrarPista.numero} no disponible · ${DIAS[dia].toLowerCase()}`}
      sedes={data.sedes} turnos={data.turnos} fechas={[fechaHoy]} pistas={[cerrarPista.id]}
      fijarFechas
      onCerrar={() => setCerrarPista(null)}
      onHecho={() => { setCerrarPista(null); load(semanaId, dia); }} />
  );
  const botonCerrar = (p) => puedeCerrar && (
    <button type="button" className="nd-cerrar" title={`Marcar la pista ${p.numero} como no disponible este día`}
      aria-label={`Pista ${p.numero} no disponible`}
      onClick={(e) => { e.stopPropagation(); setCerrarPista(p); }}>🚫</button>
  );

  const festivo = data.festivo || null;
  const domingo = dia === DOMINGO;
  // El domingo no le toca a nadie: salen todos en el banquillo, para ponerlos.
  const jugFestivo = domingo ? [] : benchFestivo(panel);
  const pasado = fechaHoy < new Date().toLocaleDateString("sv-SE");
  const bandaFestivo = (
    <>
      <AvisoFestivo f={festivo} editable={editable} onQuitar={declaraFestivos ? quitarFestivo : null} />
      <AvisoSinGenerar cuando={data.sin_generar} editable={editable} />
      {domingo && <AvisoDomingo editable={editable} />}
    </>
  );
  // Con media jornada festiva todavía se puede declarar la otra media.
  const botonFestivo = declaraFestivos && !pasado && !domingo && festivo?.ambito !== "DIA" && (
    <button type="button" className="btn ghost sm" disabled={!!busy} onClick={() => setPonerFestivo(true)}
      title="Declarar festivo este día, la mañana o la tarde">Festivo…</button>
  );
  const ventanaFestivo = ponerFestivo && (
    <VentanaFestivo titulo={`Festivo · ${DIAS[dia].toLowerCase()} ${fechaCorta(fechaHoy)}`} fecha={fechaHoy}
      onCerrar={() => setPonerFestivo(false)}
      onHecho={() => { setPonerFestivo(false); load(semanaId, dia); }} />
  );

  const sinSatelite = new Set(data.satelites_sin_indicar || []);
  const puntoSatelite = (i) => sinSatelite.has(i)
    && <span className="sat-punto" role="img" aria-label="Satélite sin indicar" title="Satélite sin indicar" />;
  const satelitesDe = (sede, bloque) => /sat[eé]lite/i.test(sede.nombre) && (
    <SateliteDelDia datos={data.satelites} bloque={bloque} editable={editable} onAbrir={setSatelite} />
  );
  const ventanaSatelite = satelite && (
    <VentanaSatelite fecha={data.satelites.fecha} info={satelite} opciones={data.satelites.opciones}
      onCerrar={() => setSatelite(null)} onHecho={() => setSatelite(null)} />
  );

  const cellMap = {};
  for (const a of data.asignaciones) (cellMap[`${a.pista}_${a.turno}`] ||= []).push(a);
  // «pista_franja» que ese día no existen (el sábado en M2 solo la 1-4 del Resort).
  const cerradas = new Set(data.cerradas || []);
  const publicado = data.semana.estado === "PUBLICADO";
  // Una semana que ya se ha entrenado se queda como fue (18/12/2026).
  const entrenada = sumaDias(data.semana.fecha_inicio, 5) < hoyISO();
  const porDia = Array.isArray(data.jugadores_por_dia) ? data.jugadores_por_dia : null;
  const cabecera = (
    <div className="page-head cuadrante-head">
      <h1>Cuadrante</h1>
      <div className="semana-nav">
        <select value={semanaId || ""} onChange={(e) => cambiarSemana(Number(e.target.value))} aria-label="Semana">
          {semanas.map((x) => <option key={x.id} value={x.id}>Semana del {fechaCorta(x.fecha_inicio)}</option>)}
        </select>
        <div className="tabs-inv" role="tablist" style={{ margin: 0 }}>
          {[["dia", "Día"], ["semana", "Semana"]].map(([k, t]) => (
            <button key={k} type="button" role="tab" aria-selected={vista === k}
              className={`chip${vista === k ? " on" : ""}`} onClick={() => setVista(k)}>{t}</button>
          ))}
        </div>
        <span className={`badge ${publicado ? "pub" : ""}`}>{publicado ? "Publicado" : "Borrador"}</span>
      </div>
    </div>
  );
  const bench = domingo ? benchFestivo(panel) : benchPlayers(panel);
  const tituloBanquillo = domingo ? "Jugadores · ponlos a mano"
    : data.sin_generar ? "Les toca entrenar · sin generar" : "Banquillo · sin pista";
  const benchFaltas = benchPlayers(panel, true);
  const benchCoaches = panel?.entrenadores_libres || [];
  // Todos los entrenadores con su estado franja a franja: los de la tabla de
  // la derecha, de donde se arrastra para forzar a quien haga falta.
  const coaches = panel?.entrenadores || [];

  // ---------------- Vista móvil: lista por pista + tocar-para-mover ----------------
  if (isMobile) {
    const turnos = data.turnos;
    const tIdx = Math.min(turnoIdx, Math.max(0, turnos.length - 1));
    const turno = turnos[tIdx];

    return (
      <div className="mcuadrante">
        {cabecera}
        {vista === "semana" ? (
          <CuadranteSemana key={semanaId} semanaId={semanaId} editable={false}
            onAbrirDia={(d) => { setDia(d); setVista("dia"); }} />
        ) : <>

        <div className="controls mscroll">
          {DIAS.map((d, i) => (
            <button key={i} className={i === dia ? "active" : ""} onClick={() => setDia(i)}
              title={porDia ? tituloJugadores(porDia[i], d) : undefined}>
              {d.slice(0, 3)}{porDia && <span className="dia-jug">{porDia[i]} jug.</span>}{puntoSatelite(i)}
            </button>
          ))}
        </div>
        <div className="controls mscroll">
          {turnos.map((t, i) => (
            <button key={t.id} className={i === tIdx ? "active" : ""} onClick={() => setTurnoIdx(i)}>{t.codigo}{esFestivo(festivo, t) ? " · festivo" : ""}</button>
          ))}
        </div>
        {(editable || botonFestivo) && <div className="controls">
          {botonFestivo}
          {editable && <><button
            className="btn ghost sm"
            disabled={!!busy || cambios.length === 0}
            onClick={deshacerConAviso}
            title={cambios.length ? `Deshacer: ${cambios[0].descripcion}` : ""}
          >
            {busy === "deshacer" ? "…" : "↩︎ Deshacer"}
          </button>
          <div style={{ position: "relative", display: "inline-block" }}>
            <button
              className="btn ghost sm"
              disabled={!!busy || entrenada}
              title={entrenada ? YA_ENTRENADA : undefined}
              onClick={() => setShowRehacerMenu(!showRehacerMenu)}
            >
              {busy?.startsWith("gen") || busy === "tarde" ? "…" : "⚙️ Rehacer ▾"}
            </button>
            {showRehacerMenu && (
              <>
                <div
                  style={{ position: "fixed", inset: 0, zIndex: 99 }}
                  onClick={() => setShowRehacerMenu(false)}
                />
                <div
                  style={{
                    position: "absolute",
                    left: 0,
                    top: "100%",
                    marginTop: 4,
                    background: "var(--surface)",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    boxShadow: "0 8px 24px rgba(0,0,0,0.25)",
                    zIndex: 100,
                    minWidth: 220,
                    padding: "4px 0",
                    display: "flex",
                    flexDirection: "column",
                  }}
                >
                  <button
                    className="btn ghost sm"
                    style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "6px 12px", border: "none" }}
                    onClick={async () => {
                      setShowRehacerMenu(false);
                      if (await confirmar("¿Rehacer toda la semana?")) run("gen-all", () => generarSemana(semanaId));
                    }}
                  >
                    🔄 Toda la semana
                  </button>
                  {dia > 0 && dia < 5 && (
                    <button
                      className="btn ghost sm"
                      style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "6px 12px", border: "none" }}
                      onClick={async () => {
                        setShowRehacerMenu(false);
                        if (await confirmar(`¿Rehacer desde el ${DIAS[dia]}?`)) run(`gen-desde-${dia}`, () => generarSemana(semanaId, { desde_dia: dia }));
                      }}
                    >
                      ⏩ Desde {DIAS[dia]}
                    </button>
                  )}
                  {/* Todos los días, también el sábado (21/12/2026). */}
                  {!domingo && <button
                    className="btn ghost sm"
                    style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "6px 12px", border: "none" }}
                    onClick={async () => {
                      setShowRehacerMenu(false);
                      if (await confirmar(`¿Rehacer solo ${DIAS[dia]}?`)) run(`gen-solo-${dia}`, () => generarSemana(semanaId, { solo_dia: dia }));
                    }}
                  >
                    📅 Solo {DIAS[dia]}
                  </button>}
                  {CON_TARDE(dia) && <button
                    className="btn ghost sm"
                    style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "6px 12px", border: "none" }}
                    onClick={() => {
                      setShowRehacerMenu(false);
                      run("tarde", () => regenerarTarde(semanaId, dia));
                    }}
                  >
                    🌤️ Tarde ({DIAS[dia]})
                  </button>}
                </div>
              </>
            )}
          </div>
          {publicado ? (
            <>
              <button className="btn ghost sm" disabled={!!busy} onClick={() => run("despub", () => despublicarSemana(semanaId))}>
                {busy === "despub" ? "…" : "Borrador"}
              </button>
              <button className="btn sm" disabled={!!busy} onClick={() => run("pub", () => publicarSemana(semanaId))}>
                {busy === "pub" ? "…" : "Republicar"}
              </button>
            </>
          ) : (
            <button className="btn sm" disabled={!!busy} onClick={() => run("pub", () => publicarSemana(semanaId))}>
              {busy === "pub" ? "…" : "Publicar"}
            </button>
          )}</>}
        </div>}

        {error && <p className="err">{error}</p>}

        {bandaFestivo}

        {editable && sel && (
          <div className="tap-hint">
            <span>Movimiento: <b>{sel.label}</b> · toca una pista{sel.k === "cj" ? " o el banquillo" : ""}</span>
            <button className="btn ghost sm" onClick={() => setSel(null)}>Cancelar</button>
          </div>
        )}

        {data.sedes.map((sede) => ({ sede, pistas: sede.pistas.filter((p) =>
          !cerradas.has(`${p.id}_${turno.id}`) || (cellMap[`${p.id}_${turno.id}`] || []).length) }))
          .filter(({ pistas }) => pistas.length)
          .map(({ sede, pistas }) => (
          <div key={sede.id} className="msede">
            <div className="msede-title">{sede.nombre}{sede.es_satelite && !/sat[eé]lite/i.test(sede.nombre) ? " · satélite" : ""}{satelitesDe(sede, turno.bloque)}</div>
            {pistas.map((p) => {
              const items = cellMap[`${p.id}_${turno.id}`];
              const ctx = { semana: semanaId, dia, turno: turno.id, pista: p.id };
              const empty = !items || items.length === 0;
              const color = empty ? "var(--border-strong)" : (ESTADO_COLOR[items[0].estado] || "var(--border-strong)");
              const nd = ndMap[`${p.id}_${turno.id}`];
              return (
                <div
                  key={p.id}
                  className={`mcell${empty ? " empty" : ""}${nd ? " no-disp" : ""}${esFestivo(festivo, turno) ? " festivo" : ""}${sel ? " targetable" : ""}`}
                  style={{ borderLeftColor: color }}
                  onClick={() => sel && placeOnCell(ctx, items, sede.densidad_default)}
                >
                  <div className="mcell-head">
                    <span className="mcell-pista" onClick={(e) => {
                      e.stopPropagation();
                      if (!items || !items.length) return;
                      pick({ k: "pista", pista: p.id, turno: turno.id, dia, label: `pista ${p.numero} entera` });
                    }}>P{p.numero}</span>
                    {p.superficie && (
                      <span className="surf-dot" title={SUPERFICIE_LABEL[p.superficie]}
                        style={{ background: SUPERFICIE_COLOR[p.superficie] }} />
                    )}
                    <Fijada items={items} onSoltar={editable ? (id) => op(() => soltarAsignacion(id)) : null} />
                    {sel && <span className="mcell-place">Colocar aquí →</span>}
                    {!nd && !sel && botonCerrar(p)}
                  </div>
                  <EtiquetaNoDisponible c={nd} onAbrir={puedeCerrar ? abrirPista : null} />
                  {(items || []).map((a) => {
                    const selected = sel && sel.k === "cj" && sel.asignacion === a.id;
                    return (
                      <div key={a.id} className={`mchip${selected ? " sel" : ""}${a.falta ? " tachado" : ""}`}
                        title={tituloFalta(a.falta)}
                        onClick={(e) => { e.stopPropagation(); pick({ k: "cj", asignacion: a.id, label: a.jugador_nombre }); }}>
                        <Avatar nombre={a.jugador_nombre} fotoUrl={a.jugador_foto} kind="player" />
                        <i className="dot" style={{ background: ESTADO_COLOR[a.estado] }} />
                        <span className="nombre-jug">{a.jugador_nombre}{a.division_nivel ? ` · D${a.division_nivel}` : ""}</span>
                        {a.forzada && <span className="aviso-forzada" title={a.motivo_forzado}>⚠ forzada</span>}
                        {a.falta && <span className="falta-tag">{a.falta.motivo}</span>}
                      </div>
                    );
                  })}
                  {!empty && items[0].entrenador_nombre ? (
                    <div className={`mchip coach${sel && sel.k === "cc" && sel.asignacion === items[0].id ? " sel" : ""}`}
                      onClick={(e) => { e.stopPropagation(); pick({ k: "cc", asignacion: items[0].id, label: items[0].entrenador_nombre }); }}>
                      <Avatar nombre={items[0].entrenador_nombre} fotoUrl={items[0].entrenador_foto} kind="coach" />
                      <span>{items[0].entrenador_nombre}</span>
                    </div>
                  ) : null}
                  {empty && !nd && <span className="cell-empty-hint">Libre</span>}
                </div>
              );
            })}
          </div>
        ))}

        <div className={`bench mbench${sel && sel.k === "cj" ? " droppable" : ""}`} onClick={() => sel && sel.k === "cj" && placeOnBench()}>
          <div className="bench-title">{tituloBanquillo} <span className="bench-count">{bench.length}</span></div>
          {sel && sel.k === "cj" && <div className="bench-side-hint">Toca aquí para quitar de la pista</div>}
          <div className="bench-items">
            {bench.length === 0 ? <span className="bench-empty">{festivo ? "Nadie." : "Todos tienen pista."}</span> :
              bench.map((p) => {
                const selected = sel && sel.k === "bj" && sel.jugador === p.id;
                return (
                  <div key={p.id} className={`bench-chip${noDisponible(p.estado) ? " nd" : ""}${selected ? " sel" : ""}`}
                    onClick={(e) => { e.stopPropagation(); pick({ k: "bj", jugador: p.id, label: p.nombre }); }}>
                    {noDisponible(p.estado) && (
                      <span className="bench-state-dot" style={{ background: ESTADO_COLOR[p.estado] || "var(--border-strong)" }} />
                    )}
                    <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                    <span>{p.nombre}{p.division ? ` · D${p.division}` : ""}</span>
                    {p.aviso && <span className="aviso-forzada" title={p.aviso}>⚠</span>}
                  </div>
                );
              })}
          </div>
          <BanquilloFestivo jugadores={jugFestivo} className="bench-items" chip={(p) => (
            <div key={p.id} className={`bench-chip${sel && sel.k === "bj" && sel.jugador === p.id ? " sel" : ""}`}
              onClick={(e) => { e.stopPropagation(); pick({ k: "bj", jugador: p.id, label: p.nombre }); }}>
              <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
              <span>{p.nombre}{p.division ? ` · D${p.division}` : ""}</span>
            </div>
          )} />
          {benchFaltas.length > 0 && (
            <details className="bench-faltas" onClick={(e) => e.stopPropagation()}>
              <summary>No vienen hoy · {benchFaltas.length}</summary>
              <div className="bench-items">
                {benchFaltas.map((p) => {
                  const selected = sel && sel.k === "bj" && sel.jugador === p.id;
                  return (
                    <div key={p.id} className={`bench-chip nd${selected ? " sel" : ""}`} style={{ "--falta": ESTADO_COLOR[p.estado] || "var(--border-strong)" }}
                      title={`${ESTADO_LABEL[p.estado] || p.estado} · toca para forzarle pista`}
                      onClick={(e) => { e.stopPropagation(); pick({ k: "bj", jugador: p.id, label: p.nombre }); }}>
                      <span className="bench-state-dot" style={{ background: ESTADO_COLOR[p.estado] || "var(--border-strong)" }} />
                      <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                      <span>{p.nombre} · <em>{ESTADO_LABEL[p.estado] || p.estado}</em></span>
                    </div>
                  );
                })}
              </div>
            </details>
          )}
          {coaches.length > 0 && (
            <>
              <div className="bench-title sm">Entrenadores · {turnos[tIdx]?.codigo}</div>
              <div className="bench-items">
                {coaches.map((e2) => {
                  const selected = sel && sel.k === "be" && sel.entrenador === e2.id;
                  const f = (e2.franjas || {})[turnos[tIdx]?.id] || {};
                  const ocupado = f.pistas && f.pistas.length;
                  const donde = ocupado ? f.pistas.map((x) => x.split(" ").pop()).join(",") : (f.libre ? "libre" : (f.motivo || "—"));
                  return (
                    <div key={e2.id} className={`bench-chip${selected ? " sel" : ""}${ocupado || !f.libre ? " nd" : ""}`}
                      onClick={(e) => { e.stopPropagation(); pick({ k: "be", entrenador: e2.id, label: e2.nombre }); }}
                      title={ocupado ? `En ${f.pistas.join(" y ")}` : (f.motivo || "Libre")}>
                      <Avatar nombre={e2.nombre} fotoUrl={e2.foto_url} kind="coach" />
                      <span>{e2.nombre} · {donde}</span>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
        </>}
        {ventanaCerrar}
        {ventanaFestivo}
        {ventanaSatelite}
      </div>
    );
  }

  return (
    <div>
      {cabecera}

      <div className="controls">
        {vista === "dia" && DIAS.map((d, i) => (
          <button key={i} className={i === dia ? "active" : ""} onClick={() => setDia(i)}
            title={porDia ? tituloJugadores(porDia[i], d) : undefined}>
            {d}{porDia && <span className="dia-jug">{porDia[i]} jug.</span>}{puntoSatelite(i)}
          </button>
        ))}
        <span style={{ flex: 1 }} />
        {vista === "dia" && botonFestivo}
        {editable && <>
        <button
          className="btn ghost sm"
          disabled={!!busy || cambios.length === 0}
          onClick={deshacerConAviso}
          title={cambios.length
            ? `Deshacer: ${cambios[0].descripcion}`
            : "No hay cambios a mano que deshacer"}
        >
          {busy === "deshacer"
            ? "Deshaciendo…"
            : `↩︎ Deshacer${cambios.length ? ` · ${cambios[0].descripcion}` : ""}`}
        </button>
        <div style={{ position: "relative", display: "inline-block" }}>
          <button
            className="btn ghost sm"
            disabled={!!busy || entrenada}
            onClick={() => setShowRehacerMenu(!showRehacerMenu)}
            title={entrenada ? YA_ENTRENADA : "Opciones para rehacer o actualizar el cuadrante con las ausencias actuales"}
          >
            {busy?.startsWith("gen") || busy === "tarde" ? "Actualizando…" : "⚙️ Rehacer / Actualizar ▾"}
          </button>
          {showRehacerMenu && (
            <>
              <div
                style={{ position: "fixed", inset: 0, zIndex: 99 }}
                onClick={() => setShowRehacerMenu(false)}
              />
              <div
                style={{
                  position: "absolute",
                  right: 0,
                  top: "100%",
                  marginTop: 4,
                  background: "var(--surface)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  boxShadow: "0 8px 24px rgba(0,0,0,0.25)",
                  zIndex: 100,
                  minWidth: 260,
                  padding: "6px 0",
                  display: "flex",
                  flexDirection: "column",
                }}
              >
                <button
                  className="btn ghost sm"
                  style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "8px 14px", border: "none" }}
                  onClick={async () => {
                    setShowRehacerMenu(false);
                    if (await confirmar("¿Rehacer la semana completa (Lunes a Sábado)? Se recalcularán las asignaciones considerando todas las ausencias y disponibilidades actuales.")) {
                      run("gen-all", () => generarSemana(semanaId));
                    }
                  }}
                >
                  🔄 <b>Toda la semana</b> (lunes a sábado)
                </button>

                {dia > 0 && dia < 5 && (
                  <button
                    className="btn ghost sm"
                    style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "8px 14px", border: "none" }}
                    onClick={async () => {
                      setShowRehacerMenu(false);
                      if (await confirmar(`¿Rehacer desde el ${DIAS[dia]} hasta el Sábado? Los días anteriores se mantendrán intactos.`)) {
                        run(`gen-desde-${dia}`, () => generarSemana(semanaId, { desde_dia: dia }));
                      }
                    }}
                  >
                    ⏩ <b>Desde {DIAS[dia]}</b> (hasta Sábado)
                  </button>
                )}

                {/* Todos los días, también el sábado (21/12/2026). */}
                {!domingo && <button
                  className="btn ghost sm"
                  style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "8px 14px", border: "none" }}
                  onClick={async () => {
                    setShowRehacerMenu(false);
                    if (await confirmar(`¿Rehacer solo el ${DIAS[dia]} (${CON_TARDE(dia) ? "mañana y tarde" : "ese día solo hay mañana"})?`)) {
                      run(`gen-solo-${dia}`, () => generarSemana(semanaId, { solo_dia: dia }));
                    }
                  }}
                >
                  📅 <b>Solo {DIAS[dia]}</b> (día completo)
                </button>}

                {CON_TARDE(dia) && <button
                  className="btn ghost sm"
                  style={{ width: "100%", textAlign: "left", justifyContent: "flex-start", borderRadius: 0, padding: "8px 14px", border: "none" }}
                  onClick={() => {
                    setShowRehacerMenu(false);
                    run("tarde", () => regenerarTarde(semanaId, dia));
                  }}
                >
                  🌤️ <b>Regenerar tarde</b> ({DIAS[dia]})
                </button>}
              </div>
            </>
          )}
        </div>

        {publicado ? (
          <>
            <button
              className="btn ghost sm"
              disabled={!!busy}
              title="Volver a borrador para realizar ajustes"
              onClick={() => run("despub", () => despublicarSemana(semanaId))}
            >
              {busy === "despub" ? "…" : "A borrador"}
            </button>
            <button
              className="btn sm"
              disabled={!!busy}
              title="Actualizar fecha de publicación"
              onClick={() => run("pub", () => publicarSemana(semanaId))}
            >
              {busy === "pub" ? "…" : "Republicar"}
            </button>
          </>
        ) : (
          <button
            className="btn sm"
            disabled={!!busy}
            onClick={() => run("pub", () => publicarSemana(semanaId))}
          >
            {busy === "pub" ? "Publicando…" : "Publicar"}
          </button>
        )}
        </>}
      </div>

      {error && <p className="err">{error}</p>}
      {vista === "semana" ? (
        <CuadranteSemana key={semanaId} semanaId={semanaId} editable={editable}
          onAbrirDia={(d) => { setDia(d); setVista("dia"); }}
          onCambio={() => getCambios(semanaId).then((c) => setCambios(Array.isArray(c) ? c : [])).catch(() => {})} />
      ) : <>
      {bandaFestivo}
      {editable && <p className="dnd-hint">Arrastra jugadores/entrenadores entre pistas para intercambiarlos, desde el banquillo a una pista para colocarlos, o de una pista al banquillo para quitarlos. Para abrir una pista vacía, suelta ahí a quien quieras —del banquillo o de otra pista— y después arrástrale el entrenador. Si la pista de destino tiene hueco se mueve, y la de origen se queda sin él; si está completa, se intercambian.</p>}

      <div className="dnd-layout">
        <div className="dnd-main">
          <table className="grid">
            <thead>
              <tr><th></th>{data.turnos.map((t) => (
                <th key={t.id}>{t.codigo}{esFestivo(festivo, t) && <span className="festivo-tag">festivo</span>}</th>
              ))}</tr>
            </thead>
            <tbody>
              {data.sedes.map((sede) => (
                <tr key={`h-${sede.id}`} className="sede-row"><td colSpan={data.turnos.length + 1}>{sede.nombre}{sede.es_satelite && !/sat[eé]lite/i.test(sede.nombre) ? " · satélite" : ""}{satelitesDe(sede)}</td></tr>
              )).flatMap((header, si) => {
                const sede = data.sedes[si];
                return [header, ...sede.pistas.map((p) => (
                  <tr key={p.id}>
                    <td className="pista-label">
                      P{p.numero}
                      {p.superficie && (
                        <span className="surf-dot" title={SUPERFICIE_LABEL[p.superficie]}
                          style={{ background: SUPERFICIE_COLOR[p.superficie] }} />
                      )}
                      {botonCerrar(p)}
                    </td>
                    {data.turnos.map((t) => (
                      <Cell editable={editable}
                        nd={ndMap[`${p.id}_${t.id}`]}
                        festivo={esFestivo(festivo, t)}
                        onAbrir={puedeCerrar ? abrirPista : null}
                        key={t.id}
                        cerrada={cerradas.has(`${p.id}_${t.id}`)}
                        items={cellMap[`${p.id}_${t.id}`]}
                        ctx={{ semana: semanaId, dia, turno: t.id, pista: p.id }}
                        densidad={sede.densidad_default}
                        onDropCell={onDropCell}
                        onDropPlayer={onDropPlayer}
                        onDropCoach={onDropCoach}
                        onSoltar={editable ? (id) => op(() => soltarAsignacion(id)) : null}
                      />
                    ))}
                  </tr>
                ))];
              })}
            </tbody>
          </table>
        </div>

        <aside className="bench-side" onDragOver={overOn} onDragLeave={overOff} onDrop={onDropBench}>
          <div className="bench-title">{tituloBanquillo} <span className="bench-count">{bench.length}</span></div>
          {editable && <div className="bench-side-hint">Arrastra a una pista para colocar · suelta aquí para quitar</div>}
          <div className="bench-scroll">
            <div className="bench-col-items">
              {bench.length === 0 ? <span className="bench-empty">{festivo ? "Nadie." : "Todos tienen pista."}</span> :
                bench.map((p) => (
                  <div key={p.id} className={`bench-chip dnd${noDisponible(p.estado) ? " nd" : ""}`} draggable={editable}
                    onDragStart={(e) => setDrag(e, { k: "bj", jugador: p.id })}
                    title={`${p.nombre}${p.coach ? " · " + p.coach : ""}${noDisponible(p.estado) ? " · " + (ESTADO_LABEL[p.estado] || p.estado) + " (arrastra para forzar pista)" : ""}${p.aviso ? " · " + p.aviso : ""}`}>
                    {noDisponible(p.estado) && (
                      <span className="bench-state-dot" style={{ background: ESTADO_COLOR[p.estado] || "var(--border-strong)" }} />
                    )}
                    <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                    <span>{p.nombre}{p.division ? ` · D${p.division}` : ""}</span>
                    {p.aviso && <span className="aviso-forzada" title={p.aviso}>⚠</span>}
                  </div>
                ))}
            </div>
            <BanquilloFestivo jugadores={jugFestivo} chip={(p) => (
              <div key={p.id} className="bench-chip dnd" draggable={editable}
                onDragStart={(e) => setDrag(e, { k: "bj", jugador: p.id })}
                title={`${p.nombre}${p.coach ? " · " + p.coach : ""}${editable ? " · arrastra a una pista si viene" : ""}`}>
                <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                <span>{p.nombre}{p.division ? ` · D${p.division}` : ""}</span>
              </div>
            )} />
            {benchFaltas.length > 0 && (
              <details className="bench-faltas">
                <summary>No vienen hoy · {benchFaltas.length}</summary>
                <div className="bench-col-items">
                  {benchFaltas.map((p) => (
                    <div key={p.id} className="bench-chip dnd nd" draggable={editable} style={{ "--falta": ESTADO_COLOR[p.estado] || "var(--border-strong)" }}
                      onDragStart={(e) => setDrag(e, { k: "bj", jugador: p.id })}
                      title={`${p.nombre}${p.coach ? " · " + p.coach : ""} · ${ESTADO_LABEL[p.estado] || p.estado} (arrastra para forzar pista)`}>
                      <span className="bench-state-dot" style={{ background: ESTADO_COLOR[p.estado] || "var(--border-strong)" }} />
                      <Avatar nombre={p.nombre} fotoUrl={p.foto} kind="player" />
                      <span>{p.nombre} · <em>{ESTADO_LABEL[p.estado] || p.estado}</em></span>
                    </div>
                  ))}
                </div>
              </details>
            )}
            {coaches.length > 0 && (
              <>
                <div className="bench-title sm">Entrenadores por franja</div>
                {editable && <div className="bench-side-hint">Arrástralos a una pista. Si ya está en otra a esa hora, te pregunta si lo trasladas.</div>}
                <table className="coach-grid">
                  <thead>
                    <tr><th />{data.turnos.map((t) => <th key={t.id}>{t.codigo}</th>)}</tr>
                  </thead>
                  <tbody>
                    {coaches.map((c) => (
                      <tr key={c.id}>
                        <td>
                          <div className="bench-chip dnd" draggable={editable}
                            onDragStart={(e) => setDrag(e, { k: "be", entrenador: c.id })}
                            onClick={() => pick({ k: "be", entrenador: c.id })}
                            title={`${c.nombre}${c.reserva ? " · de banquillo" : ""} · arrastra a una pista`}>
                            <Avatar nombre={c.nombre} fotoUrl={c.foto_url} kind="coach" />
                            <span>{c.nombre}{c.reserva ? " ·" : ""}</span>
                          </div>
                        </td>
                        {data.turnos.map((t) => {
                          const f = (c.franjas || {})[t.id] || {};
                          const clase = f.pistas && f.pistas.length ? "ocupado" : (f.libre ? "libre" : "fuera");
                          const texto = f.pistas && f.pistas.length
                            ? f.pistas.map((x) => x.split(" ").pop()).join(",")
                            : (f.libre ? "libre" : "—");
                          return (
                            <td key={t.id} className={`coach-slot ${clase}`}
                              title={f.pistas && f.pistas.length ? `En ${f.pistas.join(" y ")}` : (f.motivo || "Libre")}>
                              {texto}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </div>
        </aside>
      </div>
      </>}
      {ventanaCerrar}
      {ventanaFestivo}
      {ventanaSatelite}
    </div>
  );
}

// Pista fijada: basta un jugador puesto a mano para que se quede entera al
// rehacer, con su entrenador y sin que entre nadie más (15/12/2026). Por eso hay
// un solo 📌 por pista; tocarlo la suelta entera.
const FIJADA = "Pista fijada a mano: al rehacer se queda como está, con su entrenador, y no entra nadie más.";
function Fijada({ items, onSoltar }) {
  const a = (items || []).find((x) => x.manual);
  if (!a) return null;
  if (!onSoltar) return <span className="fijada" title={FIJADA}>📌 fijada</span>;
  return (
    <button type="button" className="fijada" title={`${FIJADA} Toca para soltarla y que la decida el motor.`}
      aria-label="Soltar la pista fijada"
      onClick={(e) => { e.stopPropagation(); onSoltar(a.id); }}
      onPointerDown={(e) => e.stopPropagation()} draggable={false}>📌 fijada</button>
  );
}

function Cell({ items, ctx, densidad, onDropCell, onDropPlayer, onDropCoach, onSoltar, editable, cerrada, nd, festivo, onAbrir }) {
  const empty = !items || items.length === 0;
  // Pista que a esa hora no existe (el sábado de 10:00 a 11:30 solo están la
  // 1-4 del Resort): gris y sin soltar nada. Si alguien quedó puesto antes, se
  // pinta normal para poder sacarlo.
  if (cerrada && empty) {
    return (
      <td className="cell empty cerrada" title="A esta hora no hay esta pista">
        <span className="cell-empty-hint">no hay pista</span>
      </td>
    );
  }
  const color = empty ? "var(--border-strong)" : (ESTADO_COLOR[items[0].estado] || "var(--border-strong)");
  return (
    <td className={`cell ${empty ? "empty" : ""}${nd ? " no-disp" : ""}${festivo ? " festivo" : ""}${!empty && items.some((a) => a.forzada) ? " forzada" : ""}`} style={{ borderLeftColor: color }}
      onDragOver={overOn} onDragLeave={overOff} onDrop={onDropCell(ctx)}>
      <EtiquetaNoDisponible c={nd} onAbrir={onAbrir} />
      {(items || []).map((a) => (
        <div className={`player dnd${a.falta ? " tachado" : ""}`} key={a.id} draggable={editable}
          onDragStart={(e) => setDrag(e, { k: "cj", asignacion: a.id })}
          onDragOver={overOn} onDragLeave={overOff}
          onDrop={onDropPlayer(a.id, ctx, items.length, densidad)}
          title={a.falta ? tituloFalta(a.falta) : a.forzada ? `${a.motivo_forzado}.${editable ? " Arrastra para moverlo." : ""}` : editable ? "Arrastra para intercambiar / al banquillo" : undefined}>
          <Avatar nombre={a.jugador_nombre} fotoUrl={a.jugador_foto} kind="player" />
          <i className="dot" style={{ background: ESTADO_COLOR[a.estado] }} />
          <span className="nombre-jug">{a.jugador_nombre}</span>
          {a.forzada && <span className="aviso-forzada" title={a.motivo_forzado}>⚠ forzada</span>}
          {a.division_nivel ? <span className="div">D{a.division_nivel}</span> : null}
          {a.falta && <span className="falta-tag">{a.falta.motivo}</span>}
        </div>
      ))}
      {!empty && items[0].entrenador_nombre ? (
        <div className="coach dnd" draggable={editable}
          onDragStart={(e) => setDrag(e, { k: "cc", asignacion: items[0].id, entrenadorId: items[0].entrenador,
                                           pista: ctx.pista, turno: ctx.turno, dia: ctx.dia })}
          onDragOver={overOn} onDragLeave={overOff} onDrop={onDropCoach(items[0].id, ctx)}
          title={editable ? "Arrastra para intercambiar entrenador" : undefined}>
          <Avatar nombre={items[0].entrenador_nombre} fotoUrl={items[0].entrenador_foto} kind="coach" />
          {items[0].entrenador_nombre}
          <Fijada items={items} onSoltar={onSoltar} />
        </div>
      ) : <Fijada items={items} onSoltar={onSoltar} />}
      {empty ? (nd ? null : <span className="cell-empty-hint">—</span>) : editable ? (
        <span className="cell-grip dnd" draggable
          onDragStart={(e) => setDrag(e, { k: "pista", pista: ctx.pista, turno: ctx.turno, dia: ctx.dia })}
          title="Arrastra la pista entera: se muda a una vacía o se intercambia con otra">⠿</span>
      ) : null}
    </td>
  );
}

export default function CuadrantePage() {
  return (
    <Suspense fallback={<p className="msg">Cargando…</p>}>
      <Inner />
    </Suspense>
  );
}
