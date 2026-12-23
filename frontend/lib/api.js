import { paramsPeriodo } from "./torneos";

const rawBase = (process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000/api").replace(/\/$/, "");
const BASE = rawBase.endsWith("/api") ? rawBase : `${rawBase}/api`;

export function getToken() {
  return typeof window !== "undefined" ? localStorage.getItem("gt_token") : null;
}
export function getUser() {
  try {
    return JSON.parse(localStorage.getItem("gt_user"));
  } catch {
    return null;
  }
}
function setAuth(data) {
  localStorage.setItem("gt_token", data.token);
  localStorage.setItem("gt_user", JSON.stringify(data));
}
// El usuario guardado al entrar puede ser de antes de un permiso nuevo: se
// pide otra vez al servidor y se guarda lo que diga.
export async function refrescarUsuario() {
  const me = await req("/auth/me/");
  const nuevo = { ...(getUser() || {}), ...me };
  localStorage.setItem("gt_user", JSON.stringify(nuevo));
  return nuevo;
}
export function logout() {
  localStorage.removeItem("gt_token");
  localStorage.removeItem("gt_user");
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Reintenta ante errores transitorios (p.ej. la máquina del backend arrancando
// en frío en Fly tras estar en reposo): así el 500/502 no llega al usuario.
const RETRY_DELAYS = [1000, 2500];

async function req(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  const t = getToken();
  if (t) headers["Authorization"] = `Token ${t}`;
  const safe = (opts.method || "GET").toUpperCase() === "GET";

  let res;
  for (let attempt = 0; ; attempt++) {
    try {
      res = await fetch(`${BASE}${path}`, { ...opts, headers, cache: "no-store" });
    } catch (e) {
      // Solo se reintenta lo que no cambia nada. Reintentar un POST que se
      // cortó a medias relanzaba el trabajo en el servidor —generar una semana
      // se disparaba varias veces a la vez— y cada intento moría igual.
      if (safe && attempt < RETRY_DELAYS.length) { await sleep(RETRY_DELAYS[attempt]); continue; }
      throw new Error(safe
        ? "No se pudo conectar con el servidor. Reinténtalo en unos segundos."
        : "Se cortó la conexión con el servidor. Si era una operación larga (rehacer la semana), puede haber terminado igualmente: recarga antes de repetirla.");
    }
    const transient = res.status >= 502 || (safe && res.status >= 500);
    if (transient && attempt < RETRY_DELAYS.length) { await sleep(RETRY_DELAYS[attempt]); continue; }
    break;
  }

  if (res.status === 401 && typeof window !== "undefined") {
    logout();
    if (!path.startsWith("/auth/")) window.location.href = "/login";
  }
  if (!res.ok) {
    let detail;
    let cuerpo = null;
    const txt = await res.text();
    try {
      detail = JSON.parse(txt);
      cuerpo = detail;
      if (typeof detail === "object" && detail !== null) {
        // Un dato mal puesto viene por campos ({email: ["…"]}): se enseña lo que dice.
        const porCampos = Object.values(detail).flat();
        detail = detail.detail || detail.error || detail.message
          || (porCampos.length && porCampos.every((x) => typeof x === "string") ? porCampos.join(" ") : JSON.stringify(detail));
      }
    } catch {
      if (txt.trim().startsWith("<") || txt.includes("<!doctype")) {
        detail = `Error (${res.status}): No se pudo completar la petición al backend (${res.statusText || "Respuesta HTML no válida"}).`;
      } else {
        detail = txt;
      }
    }
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    err.cuerpo = cuerpo;
    throw err;
  }
  if (res.status === 204) return null;
  return res.json();
}

export async function login(username, password) {
  const data = await req("/auth/token/", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  setAuth(data);
  return data;
}

function rows(data) {
  return data && data.results ? data.results : data || [];
}

// Las listas venían cortadas a las 100 primeras filas (paginación del
// servidor). Se piden enteras: ninguna lista del club pasa de unos miles.
function entera(path) {
  if (/[?&]limit=/.test(path)) return path;
  return path + (path.includes("?") ? "&" : "?") + "limit=5000";
}

export function resource(name) {
  return {
    list: async (q = "") => rows(await req(entera(`/${name}/${q}`))),
    get: (id) => req(`/${name}/${id}/`),
    create: (body) => req(`/${name}/`, { method: "POST", body: JSON.stringify(body) }),
    update: (id, body) =>
      req(`/${name}/${id}/`, { method: "PATCH", body: JSON.stringify(body) }),
    remove: (id) => req(`/${name}/${id}/`, { method: "DELETE" }),
    action: (id, verb, body) =>
      req(`/${name}/${id}/${verb}/`, { method: "POST", body: JSON.stringify(body || {}) }),
  };
}

export const getLatestSemana = async () => {
  const r = rows(await req("/semanas/?limit=1"));
  return r[0] || null;
};
export const getCuadrante = (id, dia) => req(`/semanas/${id}/cuadrante/?dia=${dia}`);
// Antes de rehacer, el servidor contesta 409 si hay algo que preguntar: que
// hay pistas fijadas a mano (mantenerlas o rehacer todo, 15/10/2026) o que el
// día ya está cerrado (pasado su corte de las 19:00).
// Lo que ya se ha entrenado no se rehace: si se ha dejado algo como estaba, lo
// dice (18/12/2026).
async function conConfirmacion(path, body) {
  const r = await rehacerPreguntando(path, body);
  if (r?.ya_entrenado) {
    const { avisar } = await import("./preguntar");
    await avisar(`Cuadrante rehecho\n\n${r.ya_entrenado}`);
  }
  return r;
}
async function rehacerPreguntando(path, body) {
  try {
    return await req(path, { method: "POST", body: JSON.stringify(body) });
  } catch (e) {
    if (e.status !== 409 || !(e.cuerpo?.cerrado || e.cuerpo?.pregunta_manual)) throw e;
    const c = e.cuerpo;
    if (!c.pregunta_manual) {
      const { confirmar } = await import("./preguntar");
      if (!await confirmar(`${e.message} Rehacerlo puede mover a quien no está puesto a mano.\n\n¿Rehacerlo igualmente?`)) return null;
      return req(path, { method: "POST", body: JSON.stringify({ ...body, confirmar: true }) });
    }
    const { preguntar } = await import("./preguntar");
    const n = c.manuales;
    const manual = await preguntar({
      titulo: `Hay ${n} cambio${n === 1 ? "" : "s"} hecho${n === 1 ? "" : "s"} a mano`,
      texto: (c.cerrado ? `${c.error} ` : "") +
        "¿Los mantengo y rehago el resto, o lo rehago todo desde cero? " +
        (c.pistas_fijadas ? "Una pista fijada se queda entera, con su entrenador, y no entra nadie más. " : "") +
        "En los dos casos se puede deshacer después.",
      lista: c.detalle.concat(n > c.detalle.length ? [`… y ${n - c.detalle.length} más`] : []),
      opciones: [
        { valor: "mantener", texto: "Mantenerlos y rehacer el resto" },
        { valor: "rehacer", texto: "Rehacer todo desde cero", tipo: "ghost" },
        { valor: null, texto: "Cancelar", tipo: "ghost" },
      ],
    });
    if (!manual) return null;
    return req(path, { method: "POST", body: JSON.stringify({ ...body, manual }) });
  }
}
export const generarSemana = (id, opts = {}) =>
  conConfirmacion(`/semanas/${id}/generar/`, opts);
export const regenerarTarde = (id, dia) =>
  conConfirmacion(`/semanas/${id}/regenerar_tarde/`, { dia });
export const publicarSemana = (id) =>
  req(`/semanas/${id}/publicar/`, { method: "POST", body: "{}" });
export const despublicarSemana = (id) =>
  req(`/semanas/${id}/despublicar/`, { method: "POST", body: "{}" });

// Suelta la pista entera en la que está: el motor vuelve a decidir sobre ella.
export const soltarAsignacion = (id) =>
  req(`/asignaciones/${id}/soltar/`, { method: "POST", body: "{}" });
export const deshacerSemana = (id) =>
  req(`/semanas/${id}/deshacer/`, { method: "POST", body: "{}" });
export const getCambios = (id) => req(`/semanas/${id}/cambios/`);

// Club → Personas y funciones (solo dirección).
export const getPersonal = () => req("/auth/personal/");
export const guardarFuncion = (id, codigo, activa) =>
  req(`/auth/personal/${id}/`, { method: "POST", body: JSON.stringify({ codigo, activa }) });
export const guardarPerfil = (id, role) =>
  req(`/auth/personal/${id}/`, { method: "PATCH", body: JSON.stringify({ role }) });
export const cambiarPassword = (actual, nueva) =>
  req("/auth/password/", { method: "POST", body: JSON.stringify({ actual, nueva }) })
    .then((r) => {
      // El token viejo deja de valer: guardamos el nuevo para no perder la sesión.
      if (r?.token) try { localStorage.setItem("gt_token", r.token); } catch {}
      return r;
    });

export const getConfig = () => req("/configuracion/");
export const saveConfig = (body) =>
  req("/configuracion/", { method: "PATCH", body: JSON.stringify(body) });

export const getAhora = () => req("/ahora/");
export const getTabla = (id) => req(`/semanas/${id}/tabla/`);
export const getPanel = (id, dia) => req(`/semanas/${id}/panel/?dia=${dia}`);
// Un entrenador, una sola pista por franja (18/12/2026). Si ya tiene otra a esa
// hora el servidor contesta 409: se pregunta si se le traslada.
async function conTraslado(path, body) {
  try {
    return await req(path, { method: "POST", body: JSON.stringify(body) });
  } catch (e) {
    if (e.status !== 409 || !e.cuerpo?.pregunta_traslado) throw e;
    const { confirmar } = await import("./preguntar");
    const si = await confirmar(
      `${e.cuerpo.error}\n\nUn entrenador solo puede tener una pista a la misma hora. Si sigues, ${e.cuerpo.consecuencia}`,
      { si: "Trasladar" });
    if (!si) return null;
    return req(path, { method: "POST", body: JSON.stringify({ ...body, trasladar: true }) });
  }
}
// Pista no disponible esa franja (21/12/2026): el servidor contesta 409 y se
// pregunta si se pone igualmente.
async function conNoDisponible(path, body) {
  try {
    return await req(path, { method: "POST", body: JSON.stringify(body) });
  } catch (e) {
    if (e.status !== 409 || !e.cuerpo?.pregunta_no_disponible) throw e;
    const { confirmar } = await import("./preguntar");
    const si = await confirmar(`${e.cuerpo.error}\n\n¿Ponerlo ahí igualmente?`,
      { si: "Ponerlo igualmente" });
    if (!si) return null;
    return req(path, { method: "POST", body: JSON.stringify({ ...body, aun_asi: true }) });
  }
}
export const swapAsignacion = (a, b, campo) =>
  conTraslado("/asignaciones/swap/", { a, b, campo });
export const manualAssign = (body) => conNoDisponible("/asignaciones/manual_assign/", body);
export const moverAsignacion = (body) => conNoDisponible("/asignaciones/mover/", body);
export const moverPista = (body) => conNoDisponible("/asignaciones/mover_pista/", body);

// --- Pistas no disponibles (21/12/2026) ---
export const getNoDisponibles = (desde) =>
  req(`/pistas-no-disponibles/${desde ? `?desde=${desde}` : ""}`);
export const crearNoDisponibles = (body) =>
  req("/pistas-no-disponibles/", { method: "POST", body: JSON.stringify(body) });
export const borrarNoDisponible = (id) =>
  req(`/pistas-no-disponibles/${id}/`, { method: "DELETE" });
export const recolocarNoDisponibles = (ids) =>
  req("/pistas-no-disponibles/recolocar/", { method: "POST", body: JSON.stringify({ ids }) });

// --- Festivos (22/12/2026) ---
export const getFestivos = () => req("/festivos/");
export const borrarFestivo = (id) => req(`/festivos/${id}/`, { method: "DELETE" });
// Si ya hay gente puesta, el servidor contesta 409 y se pregunta antes de
// quitarla. Devuelve null si se prefiere no seguir.
export async function crearFestivos(body) {
  try {
    return await req("/festivos/", { method: "POST", body: JSON.stringify(body) });
  } catch (e) {
    if (e.status !== 409 || !e.cuerpo?.pregunta_festivo) throw e;
    const { preguntar } = await import("./preguntar");
    const si = await preguntar({
      titulo: "Ya hay gente puesta en el cuadrante",
      texto: "Al declararlo festivo se les quita de la pista, también a los fijados a mano. "
        + "Se puede deshacer desde el cuadrante.",
      lista: e.cuerpo.detalle,
      opciones: [
        { valor: true, texto: "Declararlo y quitarlos" },
        { valor: null, texto: "Cancelar", tipo: "ghost" },
      ],
    });
    if (!si) return null;
    return req("/festivos/", { method: "POST", body: JSON.stringify({ ...body, confirmar: true }) });
  }
}
// --- A qué satélite se va (22/12/2026) ---
const conFiltros = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v)).toString();
export const getSatelitesPendientes = () => req("/satelites-usados/pendientes/");
export const getSateliteDia = (fecha) => req(`/satelites-usados/dia/?fecha=${fecha}`);
export const guardarSatelite = (body) =>
  req("/satelites-usados/", { method: "POST", body: JSON.stringify(body) });
export const getSatelitesUsados = (filtros) => req(`/satelites-usados/?${conFiltros(filtros)}`);
export const descargarExcelSatelites = (filtros) =>
  fichero(`/satelites-usados/excel/?${conFiltros(filtros)}`, "satelites.xlsx");
// --- Cambios de horario por fechas (22/12/2026) ---
export const getCambiosHorario = async (jugador) =>
  rows(await req(entera(`/cambios-horario/?jugador=${jugador}`)));
export const guardarCambioHorario = (body, id) =>
  req(id ? `/cambios-horario/${id}/` : "/cambios-horario/",
    { method: id ? "PATCH" : "POST", body: JSON.stringify(body) });
export const borrarCambioHorario = (id) => req(`/cambios-horario/${id}/`, { method: "DELETE" });
export const setCoach = (body) => conTraslado("/asignaciones/set_coach/", body);
export const removeAsignacion = (id) =>
  req(`/asignaciones/${id}/`, { method: "DELETE" });

// --- Avisos in-app (perfil) ---
export const getAvisos = async () => rows(await req(entera("/avisos/")));
export const marcarAvisoLeido = (id) =>
  req(`/avisos/${id}/leer/`, { method: "POST", body: "{}" });

// --- Invitados (aprobación del Director Deportivo) ---
export const getInvitados = async () => rows(await req(entera("/invitados/")));
export const crearInvitado = (body) =>
  req("/invitados/", { method: "POST", body: JSON.stringify(body) });
export const aprobarInvitado = (id) =>
  req(`/invitados/${id}/aprobar/`, { method: "POST", body: "{}" });
export const editarInvitado = (id, body) =>
  req(`/invitados/${id}/`, { method: "PATCH", body: JSON.stringify(body) });
// Volver a invitarle: solo días, sin tocar la ficha.
export const anadirDiasInvitado = (id, fechas) =>
  req(`/invitados/${id}/dias/`, { method: "POST", body: JSON.stringify({ fechas }) });
export const borrarInvitado = (id) => req(`/invitados/${id}/`, { method: "DELETE" });
// Cada día que viene un invitado (el calendario).
export const editarVisita = (id, body) =>
  req(`/visitas-invitado/${id}/`, { method: "PATCH", body: JSON.stringify(body) });
export const quitarVisita = (id) => req(`/visitas-invitado/${id}/`, { method: "DELETE" });
export const aprobarVisita = (id) =>
  req(`/visitas-invitado/${id}/aprobar/`, { method: "POST", body: "{}" });
export const rechazarVisita = (id) =>
  req(`/visitas-invitado/${id}/rechazar/`, { method: "POST", body: "{}" });
export const rechazarInvitado = (id, motivo = "") =>
  req(`/invitados/${id}/rechazar/`, { method: "POST", body: JSON.stringify({ motivo }) });

// --- Agenda del entrenador (lo suyo, no el general de la app) -------------
// `de` = id de entrenador; solo dirección puede pasarlo, para mirar la agenda
// de otro desde el selector.
const q = (de) => (de ? `?entrenador=${de}` : "");
export const getMiAgenda = (de) => req(`/mi-agenda/${q(de)}`);
export const getMiDia = (de) => req(`/mi-agenda/dia/${q(de)}`);
// Sus pistas de un día: turno, hora, número y quién le toca.
export const getMisSesiones = (de, fecha) => {
  const p = new URLSearchParams();
  if (de) p.set("entrenador", de);
  if (fecha) p.set("fecha", fecha);
  const s = p.toString();
  return req(`/mi-agenda/sesiones/${s ? `?${s}` : ""}`);
};
export const saveMiSemana = (semana, de) =>
  req(`/mi-agenda/semana/${q(de)}`, { method: "PATCH", body: JSON.stringify({ semana }) });
export const getMisAusencias = (de) => req(`/mi-agenda/ausencias/${q(de)}`);
export const addMiAusencia = (body, de) =>
  req(`/mi-agenda/ausencias/${q(de)}`, { method: "POST", body: JSON.stringify(body) });
export const delMiAusencia = (id, de) =>
  req(`/mi-agenda/ausencias/${id}/${q(de)}`, { method: "DELETE" });
export const getEntrenadoresAgenda = () => req("/mi-agenda/entrenadores/");

// --- Agenda del propio alumno (lo que ve su entrenador) --------------------
// Lo que tiene hoy y lo que tiene esta semana: pista, hora, entrenador y con
// quién. Si la semana aún no está generada devuelve lo previsto por su horario.
export const getAgendaJugador = (id, fecha) =>
  req(`/jugadores/${id}/agenda/${fecha ? `?fecha=${fecha}` : ""}`);
// «Viene además»: ese día, en esa franja, aunque su horario no lo diga.
export const jugadorExtra = (id, body) =>
  req(`/jugadores/${id}/extra/`, { method: "POST", body: JSON.stringify(body) });
export const quitarExtra = (id, { fecha, turno }) =>
  req(`/jugadores/${id}/extra/?fecha=${fecha}&turno=${turno}`, { method: "DELETE" });

export const getEntrenadoresJugador = (jugadorId, responsable) =>
  req(`/jugadores/${jugadorId}/entrenadores/${responsable ? `?responsable=${responsable}` : ""}`);
export const guardarEntrenadoresJugador = (jugadorId, body) =>
  req(`/jugadores/${jugadorId}/entrenadores/`, { method: "POST", body: JSON.stringify(body) });

// --- Grupos de entrenamiento (entrenador ↔ alumnos) ------------------------
export const getGrupos = () => req("/grupos/");
export const getGruposDivisiones = () => req("/grupos/divisiones/");
// Las faltas de un día por grupos (25/11/2026); sin fecha, hoy.
export const getFaltasDelDia = (fecha) => req(`/grupos/faltas/${fecha ? `?fecha=${fecha}` : ""}`);
// Registro de asistencia (18/12/2026): lo que pasó cada día, dirección y Administración.
const entre = ({ desde, hasta }, mas = {}) => new URLSearchParams({ desde, hasta, ...mas });
export const getAsistencia = (periodo) => req(`/asistencia/?${entre(periodo)}`);
// `quien`: { jugador: id } o { entrenador: id }; con la ficha borrada, id "" y su nombre.
export const getAsistenciaDe = (periodo, quien) => req(`/asistencia/detalle/?${entre(periodo, quien)}`);
// Por persona (23/12/2026): sus entrenos y sus torneos entre dos fechas.
export const getPersonasAsistencia = () => req("/asistencia/personas/");
export const getAsistenciaPersona = (periodo, quien) => req(`/asistencia/persona/?${entre(periodo, quien)}`);
export const descargarAsistenciaPersona = (periodo, quien) =>
  fichero(`/asistencia/persona/excel/?${entre(periodo, quien)}`, "asistencia.xlsx");
export const getAsistenciaDia = (fecha) => req(`/asistencia/dia/?fecha=${fecha}`);
export const marcarSinEntreno = (fecha, que, motivo = "") =>
  req("/asistencia/dia/", { method: "POST", body: JSON.stringify({ fecha, que, motivo }) });
export const descargarAsistencia = (periodo) => fichero(`/asistencia/excel/?${entre(periodo)}`, "asistencia.xlsx");
// Divisiones: ¿puede mover alumnos? y moverlos (division null = sin división).
export const getPermisosDivisiones = () => req("/divisiones/permisos/");
export const moverDeDivision = (jugador, division) =>
  req("/divisiones/mover/", { method: "POST", body: JSON.stringify({ jugador, division }) });
// Ranking dentro de una división (27/10/2026): los alumnos, del mejor al último.
export const ordenarDivision = (division, orden) =>
  req("/divisiones/ordenar/", { method: "POST", body: JSON.stringify({ division, orden }) });
export const grupoAnadir = (jugador, entrenador) =>
  req("/grupos/anadir/", { method: "POST", body: JSON.stringify({ jugador, entrenador }) });
export const grupoQuitar = (jugador, entrenador) =>
  req("/grupos/quitar/", { method: "POST", body: JSON.stringify({ jugador, entrenador }) });
// Compartir = este entrenador también gestiona al alumno (sale en su columna).
export const grupoCompartir = (jugador, entrenador) =>
  req("/grupos/compartir/", { method: "POST", body: JSON.stringify({ jugador, entrenador }) });
// Mover = este entrenador pasa a responder por el alumno.
export const grupoMover = (jugador, entrenador) =>
  req("/grupos/mover/", { method: "POST", body: JSON.stringify({ jugador, entrenador }) });
// Mover un entrenador de bloque: se lleva a sus alumnos con él. `desde` es el
// bloque en el que se le veía (los de Sergio e Iván no los pierde).
export const grupoMoverEntrenador = (entrenador, coach, desde) =>
  req("/grupos/mover_entrenador/", {
    method: "POST", body: JSON.stringify({ entrenador, coach, desde }),
  });
// Ordenar las columnas de un bloque, de izquierda a derecha.
export const grupoOrdenar = (coach, orden) =>
  req("/grupos/ordenar/", { method: "POST", body: JSON.stringify({ coach, orden }) });

// --- Ausencias de jugador por rango de fechas ------------------------------
export const getAusenciasFechas = async (jugador) =>
  rows(await req(entera(`/ausencias-fechas/${jugador ? `?jugador=${jugador}` : ""}`)));
// Faltas de todos los jugadores que se ven, que pisan un periodo (lista de Faltas).
// Reglas del jugador (rencillas, contratos, vetos, pareja, franja, superficie).
export const getReglasJugador = (id) => req(`/jugadores/${id}/reglas/`);
export const guardarReglaJugador = (id, body, method = "POST") =>
  req(`/jugadores/${id}/reglas/`, { method, body: JSON.stringify(body) });
// Jugadores › Contactos y envíos: a quién van sus informes y calendarios, y sus contactos (18/12/2026).
export const getEnvios = () => req("/jugadores/envios/");
export const guardarEnviosJugador = (id, datos) =>
  req(`/jugadores/${id}/envios/`, { method: "PUT", body: JSON.stringify(datos) });
export const getFaltas = async (desde, hasta) =>
  rows(await req(entera(`/ausencias-fechas/?desde=${desde}&hasta=${hasta}`)));
export const getVienenAdemas = async (semanaId) =>
  rows(await req(entera(`/disponibilidades/?semana=${semanaId}`))).filter((d) => d.estado === "EXTRA");
export const addAusenciaFechas = (body) =>
  req("/ausencias-fechas/", { method: "POST", body: JSON.stringify(body) });
export const delAusenciaFechas = (id) =>
  req(`/ausencias-fechas/${id}/`, { method: "DELETE" });
// Quitar solo unos días («ha vuelto el miércoles»); sin `hasta`, hasta el final.
export const quitarDiasAusencia = (id, desde, hasta) =>
  req(`/ausencias-fechas/${id}/quitar_dias/`, {
    method: "POST", body: JSON.stringify({ desde, ...(hasta ? { hasta } : {}) }),
  });

// --- Superficie por fechas («del 5 al 9, resina») ----------------------------
export const getPreferenciasSuperficie = async (jugador) =>
  rows(await req(entera(`/preferencias-superficie/${jugador ? `?jugador=${jugador}` : ""}`)));
export const addPreferenciaSuperficie = (body) =>
  req("/preferencias-superficie/", { method: "POST", body: JSON.stringify(body) });
export const delPreferenciaSuperficie = (id) =>
  req(`/preferencias-superficie/${id}/`, { method: "DELETE" });
export const quitarDiasSuperficie = (id, desde, hasta) =>
  req(`/preferencias-superficie/${id}/quitar_dias/`, {
    method: "POST", body: JSON.stringify({ desde, ...(hasta ? { hasta } : {}) }),
  });

// --- Torneos (módulo aparte: comparte jugadores y entrenadores) -----------
export const getTorneos = async (params = {}) => {
  const p = new URLSearchParams();
  // Una lista (varios circuitos) va como el mismo parámetro repetido.
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) v.forEach((x) => p.append(k, x));
    else if (v) p.set(k, v);
  }
  const s = p.toString();
  return rows(await req(entera(`/torneos/${s ? `?${s}` : ""}`)));
};
export const getTorneo = (id) => req(`/torneos/${id}/`);
export const crearTorneo = (body) => req("/torneos/", { method: "POST", body: JSON.stringify(body) });
export const guardarTorneo = (id, body) =>
  req(`/torneos/${id}/`, { method: "PATCH", body: JSON.stringify(body) });
export const borrarTorneo = (id) => req(`/torneos/${id}/`, { method: "DELETE" });
export const getTorneosResumen = () => req("/torneos/resumen/");
// Validar torneos (14/12/2026), aparte de confirmar jugadores: cualquier head
// coach o dirección.
export const validarTorneos = (ids) =>
  req("/torneos/validar/", { method: "POST", body: JSON.stringify({ ids }) });
export const getTorneosPorJugador = () => req("/torneos/por_jugador/");
export const addParticipante = (body) =>
  req("/torneos-participantes/", { method: "POST", body: JSON.stringify(body) });
export const updParticipante = (id, body) =>
  req(`/torneos-participantes/${id}/`, { method: "PATCH", body: JSON.stringify(body) });
export const delParticipante = (id) => req(`/torneos-participantes/${id}/`, { method: "DELETE" });
// Lo que han apuntado los entrenadores y falta confirmar (al head coach, los de
// su grupo; al entrenador, lo suyo).
export const getPorConfirmar = () => req("/torneos-participantes/por_confirmar/");
// Visto bueno a varios a la vez (25/11/2026): el head coach los deja para
// dirección; dirección, confirmados.
export const validarParticipantes = (ids) =>
  req("/torneos-participantes/validar/", { method: "POST", body: JSON.stringify({ ids }) });
// La página de un jugador: sus torneos por delante, y el mismo contenido en PDF.
export const getTorneosDeJugador = (id) => req(`/torneos/jugador/${id}/`);
export const descargarPdfTorneosJugador = (id, idioma = "ES", periodo = {}) => {
  const q = paramsPeriodo(periodo);
  q.set("idioma", idioma);
  return fichero(`/torneos/jugador/${id}/pdf/?${q}`, `torneos-${id}.pdf`);
};
// Los calendarios de varios jugadores de una vez, en un ZIP (10/12/2026).
// idioma vacío = el de cada familia.
export const descargarCalendariosTorneos = ({ ids, periodo = {}, idioma = "", grupo = "" }) => {
  const q = paramsPeriodo(periodo);
  q.set("jugadores", ids.join(","));
  if (idioma) q.set("idioma", idioma);
  if (grupo) q.set("grupo", grupo);
  return fichero(`/torneos/calendarios/?${q}`, "calendarios.zip");
};
// Correos del día 1 a las familias.
export const getCorreosTorneos = (mes) => req(`/torneos-correos/${mes ? `?mes=${mes}` : ""}`);
export const getCorreoTorneos = (id) => req(`/torneos-correos/${id}/`);
export const validarCorreosTorneos = (ids, destinatarios) =>
  req("/torneos-correos/validar/", { method: "POST", body: JSON.stringify({ ids, ...(destinatarios && { destinatarios }) }) });
export const accionCorreoTorneos = (id, accion) =>
  req(`/torneos-correos/${id}/${accion}/`, { method: "POST", body: "{}" });
export const generarCorreosTorneos = (mes) =>
  req("/torneos-correos/generar/", { method: "POST", body: JSON.stringify({ mes }) });
export const descargarPdfCorreoTorneos = (id) => fichero(`/torneos-correos/${id}/pdf/`, `torneos-${id}.pdf`);
export const getNormasTorneos = () => req("/torneos-correos/normas/");
// Mandar el calendario a las familias de un grupo cuando se quiera (11/12/2026).
export const getEnvioGrupoTorneos = (grupo) =>
  req(`/torneos-correos/grupo/${grupo ? `?grupo=${encodeURIComponent(grupo)}` : ""}`);
export const mandarCalendarioGrupo = (grupo) =>
  req("/torneos-correos/grupo/", { method: "POST", body: JSON.stringify({ grupo }) });
// A la familia de un solo jugador, también de baja (16/12/2026): cómo saldría, y mandarlo.
export const getCalendarioJugador = (id) => req(`/torneos-correos/jugador/${id}/`);
export const mandarCalendarioJugador = (id, destinatarios) =>
  req(`/torneos-correos/jugador/${id}/`, { method: "POST", body: JSON.stringify({ destinatarios }) });
export const guardarNormasTorneos = (texto, texto_en) =>
  req("/torneos-correos/normas/", { method: "PUT", body: JSON.stringify({ texto, texto_en }) });
// A quién puede apuntar cada uno: los de su columna en Grupos (el head coach,
// los de sus entrenadores; dirección, todos), con su entrenador.
// Con `torneo`, solo los que entran por categoría y con la suya ese año.
// Desde el 10/12/2026 vienen por grupos (el de quien mira primero) y, con
// `conBaja`, también los dados de baja, al final y marcados.
export const getJugadoresApuntables = (torneo, conBaja = false) => {
  const qs = new URLSearchParams({ ...(torneo && { torneo }), ...(conBaja && { con_baja: "1" }) }).toString();
  return req(`/torneos-participantes/jugadores/${qs ? `?${qs}` : ""}`);
};
// Varios jugadores a un torneo de una vez (10/12/2026). Devuelve cuántos se
// apuntaron y, de los demás, por qué no.
export const apuntarJugadores = (torneo, jugadores, { detalle = "", con_baja = false } = {}) =>
  req("/torneos-participantes/apuntar/", { method: "POST", body: JSON.stringify({ torneo, jugadores, detalle, con_baja }) });
// Entrenadores activos con sus vacaciones en el tramo: para el desplegable de «acompaña».
export const getTorneosEntrenadores = (desde, hasta) =>
  req(`/torneos/entrenadores/?${new URLSearchParams({ ...(desde && { desde }), ...(hasta && { hasta }) })}`);
// Dos filas que son el mismo torneo: `con` se vuelca en `id` y desaparece.
export const fusionarTorneo = (id, con) =>
  req(`/torneos/${id}/fusionar/`, { method: "POST", body: JSON.stringify({ con }) });
// Deshacer en torneos: los últimos cambios de quien pregunta y deshacer el último.
export const getCambiosTorneos = () => req("/torneos-cambios/");
export const deshacerTorneos = () =>
  req("/torneos-cambios/deshacer/", { method: "POST", body: "{}" });

// --- Evaluaciones (Informe de Rendimiento) ---------------------------------
export const getCatalogoEvaluacion = () => req("/evaluaciones/catalogo/");
export const getEvaluaciones = async (params = {}) => {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  return rows(await req(entera(`/evaluaciones/${s ? `?${s}` : ""}`)));
};
export const getEvaluacion = (id) => req(`/evaluaciones/${id}/`);
// Jugadores que puede evaluar de tenis quien pregunta (incluye Competición de tardes si le toca).
export const getJugadoresTenis = () => req("/evaluaciones/jugadores/");
export const crearEvaluacion = (body) => req("/evaluaciones/", { method: "POST", body: JSON.stringify(body) });
export const guardarEvaluacion = (id, body) =>
  req(`/evaluaciones/${id}/`, { method: "PATCH", body: JSON.stringify(body) });
export const borrarEvaluacion = (id) => req(`/evaluaciones/${id}/`, { method: "DELETE" });
// Claude pule el comentario del bloque y lo deja guardado ({comentario, aviso}).
export const pulirComentario = (id, bloque, texto) =>
  req(`/evaluaciones/${id}/pulir/`, { method: "POST", body: JSON.stringify({ bloque, texto }) });
// Termina la evaluación con las fortalezas y mejoras que escribe el entrenador; Claude las pasa a limpio.
// En qué idioma se le manda el PDF a la familia del jugador ({…evaluación}).
export const cambiarIdiomaFamilia = (id, idioma) =>
  req(`/evaluaciones/${id}/idioma-familia/`, { method: "POST", body: JSON.stringify({ idioma }) });
export const terminarEvaluacion = (id, frases = {}) =>
  req(`/evaluaciones/${id}/terminar/`, { method: "POST", body: JSON.stringify(frases) });
export const getFicheroEvaluacion = (id) => req(`/evaluaciones/${id}/fichero/`);
// Informe de texto (03/12/2026): guarda el texto y Claude lo pasa a limpio en apartados ({…evaluación, aviso}).
export const formatearEvaluacion = (id, texto) =>
  req(`/evaluaciones/${id}/formatear/`, { method: "POST", body: JSON.stringify({ texto }) });
// Notas o texto, a elegir en el grupo amarillo mientras está a medias (22/12/2026).
export const cambiarFormatoEvaluacion = (id, formato) =>
  req(`/evaluaciones/${id}/formato/`, { method: "POST", body: JSON.stringify({ formato }) });
export const cambiarFormatoFisica = (id, formato) =>
  req(`/evaluaciones-fisicas/${id}/formato/`, { method: "POST", body: JSON.stringify({ formato }) });
// Sube (o reescribe) el informe terminado en la carpeta del jugador en Drive ({…evaluación, aviso}).
export const guardarEvaluacionEnDrive = (id) =>
  req(`/evaluaciones/${id}/drive/`, { method: "POST", body: "{}" });
// El informe en PDF como fichero (no es JSON: va aparte de req()).
// `idioma` (ES/EN) pide uno concreto; sin él, el que toca (el de la familia tras validar).
export async function descargarPdfEvaluacion(id, idioma) {
  const res = await fetch(`${BASE}/evaluaciones/${id}/pdf/${idioma ? `?idioma=${idioma}` : ""}`, {
    headers: { Authorization: `Token ${getToken()}` }, cache: "no-store",
  });
  if (!res.ok) throw new Error(`No se ha podido generar el PDF (${res.status}).`);
  const disp = res.headers.get("Content-Disposition") || "";
  const m = disp.match(/filename\*=utf-8''([^;]+)/i) || disp.match(/filename="?([^";]+)"?/i);
  return { blob: await res.blob(), nombre: m ? decodeURIComponent(m[1]) : `informe-${id}.pdf` };
}

// --- Informes de Competición de tardes (tenis + físico, validación) -------
export const getPanelInformes = () => req("/informes/panel/");
// Rendimiento › Resumen (14/12/2026), solo dirección.
export const getResumenInformes = () => req("/informes/resumen/");
// Competición de tardes: lo lleva el coordinador (02/11/2026).
export const getJugadoresTardes = (bajas = false) => req(`/tardes/jugadores/${bajas ? "?bajas=1" : ""}`);
export const crearJugadorTardes = (datos) =>
  req("/tardes/jugadores/", { method: "POST", body: JSON.stringify(datos) });
export const editarJugadorTardes = (id, datos) =>
  req(`/tardes/jugadores/${id}/`, { method: "PATCH", body: JSON.stringify(datos) });
export const bajaJugadorTardes = (id, fecha) =>
  req(`/tardes/jugadores/${id}/baja/`, { method: "POST", body: JSON.stringify({ fecha }) });
export const reactivarJugadorTardes = (id) =>
  req(`/tardes/jugadores/${id}/reactivar/`, { method: "POST", body: "{}" });
export const getEquipoTardes = () => req("/tardes/equipo/");
export const altaEquipoTardes = (usuario, funcion) =>
  req("/tardes/equipo/", { method: "POST", body: JSON.stringify({ usuario, funcion }) });
export const bajaEquipoTardes = (id) => req(`/tardes/equipo/${id}/`, { method: "DELETE" });
export const asignarInforme = (jugadores, evaluador) =>
  req("/informes/asignar/", { method: "POST", body: JSON.stringify({ jugadores, evaluador }) });
// Invitados (01/12/2026): dirección elige quién evalúa el tenis y la física de cada uno.
export const getInformesInvitados = () => req("/informes/invitados/");
export const asignarInvitado = (jugador, partes) =>
  req("/informes/invitados/asignar/", { method: "POST", body: JSON.stringify({ jugador, ...partes }) });
export const getInformes = async (params = {}) => {
  const s = new URLSearchParams(params).toString();
  return rows(await req(entera(`/informes/${s ? `?${s}` : ""}`)));
};
export const getInforme = (id) => req(`/informes/${id}/`);
// Pone o cambia el correo de la familia de un informe aprobado; queda en la ficha (14/12/2026).
export const cambiarCorreoInforme = (id, destinatarios) =>
  req(`/informes/${id}/correo-familia/`, { method: "POST", body: JSON.stringify({ destinatarios }) });
export const aprobarInforme = (id, destinatarios, enviar = false) =>
  req(`/informes/${id}/aprobar/`, { method: "POST", body: JSON.stringify({ destinatarios, enviar }) });
// `cuando`: "ahora" o "manana" (sale a las 8:30 del día siguiente, 19/11/2026).
export const enviarInforme = (id, cuando = "ahora") =>
  req(`/informes/${id}/enviar/`, { method: "POST", body: JSON.stringify({ cuando }) });
export const cancelarEnvioInforme = (id) => req(`/informes/${id}/cancelar_envio/`, { method: "POST", body: "{}" });
// «Enviar por WhatsApp» (21/12/2026): solo por WhatsApp, desde el número de G Tennis.
export const enviarInformeWhatsApp = (id) => req(`/informes/${id}/enviar-whatsapp/`, { method: "POST", body: "{}" });
// Reunión con el jugador (02/12/2026): `{cuando}` pone la fecha (null la quita),
// `{hecha: true, nota}` la confirma y `{hecha: false}` lo deshace.
export const reunionInforme = (id, datos) =>
  req(`/informes/${id}/reunion/`, { method: "POST", body: JSON.stringify(datos) });
export const comprobarCorreo = () => req("/informes/correo/");
export const guardarCorreoPersona = (id, email) =>
  req(`/auth/personal/${id}/`, { method: "PATCH", body: JSON.stringify({ email }) });
export const reabrirInforme = (id) => req(`/informes/${id}/reabrir/`, { method: "POST", body: "{}" });
export const devolverInforme = (id, partes, nota) =>
  req(`/informes/${id}/devolver/`, { method: "POST", body: JSON.stringify({ partes, nota }) });
export const guardarInformeEnDrive = (id) => req(`/informes/${id}/guardar-drive/`, { method: "POST", body: "{}" });
async function fichero(path, porDefecto) {
  const res = await fetch(`${BASE}${path}`, { headers: { Authorization: `Token ${getToken()}` }, cache: "no-store" });
  if (res.status === 404) return null;
  if (!res.ok) {
    let msg = `No se ha podido descargar (${res.status}).`;
    try { const j = await res.json(); msg = j.detail || msg; } catch { /* sin cuerpo */ }
    throw new Error(Array.isArray(msg) ? msg.join(" ") : msg);
  }
  const disp = res.headers.get("Content-Disposition") || "";
  const m = disp.match(/filename\*=utf-8''([^;]+)/i) || disp.match(/filename="?([^";]+)"?/i);
  return { blob: await res.blob(), nombre: m ? decodeURIComponent(m[1]) : porDefecto };
}
// En español para revisarlo; con idioma "EN", el PDF que se envía a la familia.
export const descargarPdfInforme = (id, idioma = "ES") =>
  fichero(`/informes/${id}/pdf/?idioma=${idioma}`, `informe-${id}.pdf`);
// La foto del jugador para el informe (null si no tiene).
export const getFotoJugador = (jugadorId) => fichero(`/informes/foto/${jugadorId}/`, "foto.jpg");
export async function subirFotoJugador(jugadorId, file) {
  const datos = new FormData();
  datos.append("foto", file);
  const res = await fetch(`${BASE}/informes/foto/${jugadorId}/`, {
    method: "POST", body: datos, headers: { Authorization: `Token ${getToken()}` },
  });
  if (!res.ok) {
    let msg = `No se ha podido subir la foto (${res.status}).`;
    try { const j = await res.json(); msg = j.foto || j.detail || msg; } catch { /* sin cuerpo */ }
    throw new Error(Array.isArray(msg) ? msg.join(" ") : msg);
  }
  return res.json();
}

// --- Evaluaciones físicas (preparador físico y gestión deportiva) ----------
export const getCatalogoFisico = () => req("/evaluaciones-fisicas/catalogo/");
export const getJugadoresFisico = () => req("/evaluaciones-fisicas/jugadores/");
// Lo evaluado antes de «empezar de cero» (19/11/2026), para consultarlo al rehacer ({anterior} o {anterior: null}).
export const getEvaluacionAnterior = (jugadorId) => req(`/evaluaciones/anterior/?jugador=${jugadorId}`);
export const getEvaluacionFisicaAnterior = (jugadorId) => req(`/evaluaciones-fisicas/anterior/?jugador=${jugadorId}`);
// Quién hace la física de cada jugador (19/11/2026): lo reparte quien coordina la preparación física.
export const getRepartoFisico = () => req("/evaluaciones-fisicas/reparto/");
// `evaluador`: un id, null (sin asignar) o "externo" (la hace por su cuenta, 18/12/2026).
export const asignarFisico = (jugadores, evaluador) =>
  req("/evaluaciones-fisicas/asignar/", { method: "POST", body: JSON.stringify(
    evaluador === "externo" ? { jugadores, externo: true } : { jugadores, evaluador }) });
export const getEvaluacionesFisicas = async () => rows(await req(entera("/evaluaciones-fisicas/")));
export const getEvaluacionFisica = (id) => req(`/evaluaciones-fisicas/${id}/`);
export const crearEvaluacionFisica = (body) =>
  req("/evaluaciones-fisicas/", { method: "POST", body: JSON.stringify(body) });
export const guardarEvaluacionFisica = (id, body) =>
  req(`/evaluaciones-fisicas/${id}/`, { method: "PATCH", body: JSON.stringify(body) });
export const borrarEvaluacionFisica = (id) => req(`/evaluaciones-fisicas/${id}/`, { method: "DELETE" });
export const terminarEvaluacionFisica = (id) =>
  req(`/evaluaciones-fisicas/${id}/terminar/`, { method: "POST", body: "{}" });
export const formatearEvaluacionFisica = (id, texto) =>
  req(`/evaluaciones-fisicas/${id}/formatear/`, { method: "POST", body: JSON.stringify({ texto }) });

// WhatsApp a las familias (15/12/2026): móviles y permiso, mensajes y ajustes.
export const getWhatsApp = () => req("/whatsapp/");
export const guardarAjustesWhatsApp = (datos) => req("/whatsapp/ajustes/", { method: "PUT", body: JSON.stringify(datos) });
export const getPlantillasWhatsApp = () => req("/whatsapp/plantillas/");
export const probarWhatsApp = (datos) => req("/whatsapp/prueba/", { method: "POST", body: JSON.stringify(datos) });
export const getFamiliasWhatsApp = () => req("/whatsapp/familias/");
export const guardarFamiliaWhatsApp = (jugador, contactos) =>
  req(`/whatsapp/familias/${jugador}/`, { method: "PUT", body: JSON.stringify({ contactos }) });
// Los chats del número de la escuela: leerlos, contestar a mano y parar al asistente (23/12/2026).
export const getConversacionesWhatsApp = () => req("/whatsapp/conversaciones/");
export const getConversacionWhatsApp = (id) => req(`/whatsapp/conversaciones/${id}/`);
export const leidaConversacionWhatsApp = (id, hasta) =>
  req(`/whatsapp/conversaciones/${id}/leida/`, { method: "POST", body: JSON.stringify({ hasta }) });
export const responderWhatsApp = (id, texto) =>
  req(`/whatsapp/conversaciones/${id}/responder/`, { method: "POST", body: JSON.stringify({ texto }) });
// Pasadas 24 horas, o a quien aún no ha escrito: el texto aprobado por Meta.
export const abrirConversacionWhatsApp = (id) => req(`/whatsapp/conversaciones/${id}/abrir/`, { method: "POST", body: "{}" });
export const pararAsistenteWhatsApp = (id, parado) =>
  req(`/whatsapp/conversaciones/${id}/asistente/`, { method: "POST", body: JSON.stringify({ parado }) });
export const getMensajesWhatsApp = () => req("/whatsapp/mensajes/");
export const reintentarWhatsApp = (id) => req(`/whatsapp/mensajes/${id}/reintentar/`, { method: "POST", body: "{}" });
// La conversación con los entrenadores sobre quién falta (y su ensayo).
export const getEntrenadoresWhatsApp = () => req("/whatsapp/entrenadores/");
export const guardarEntrenadorWhatsApp = (id, datos) =>
  req(`/whatsapp/entrenadores/${id}/`, { method: "PUT", body: JSON.stringify(datos) });
export const ensayarWhatsApp = (entrenador) => req(`/whatsapp/entrenadores/${entrenador}/ensayo/`, { method: "POST", body: "{}" });
export const getParteWhatsApp = (id) => req(`/whatsapp/partes/${id}/`);
export const decirEnEnsayoWhatsApp = (id, datos) =>
  req(`/whatsapp/partes/${id}/decir/`, { method: "POST", body: JSON.stringify(datos) });

// Físico (17/12/2026): lesiones, tests físicos y movilidad de Alto rendimiento.
const conDatos = (metodo, datos) => ({ method: metodo, body: JSON.stringify(datos || {}) });
export const getCatalogoLesiones = () => req("/fisico/catalogo/");
export const getLesiones = (filtro = {}) => {
  const q = new URLSearchParams(Object.entries(filtro).filter(([, v]) => v)).toString();
  return req(`/fisico/lesiones/${q ? `?${q}` : ""}`);
};
export const getLesion = (id) => req(`/fisico/lesiones/${id}/`);
export const abrirLesion = (datos) => req("/fisico/lesiones/", conDatos("POST", datos));
export const guardarLesion = (id, datos) => req(`/fisico/lesiones/${id}/`, conDatos("PATCH", datos));
export const borrarLesion = (id) => req(`/fisico/lesiones/${id}/`, { method: "DELETE" });
export const altaLesion = (id, datos) => req(`/fisico/lesiones/${id}/alta/`, conDatos("POST", datos));
export const reabrirLesion = (id) => req(`/fisico/lesiones/${id}/reabrir/`, conDatos("POST"));
export const separarLesion = (id, faltas) => req(`/fisico/lesiones/${id}/separar/`, conDatos("POST", { faltas }));
export const juntarLesion = (id, con) => req(`/fisico/lesiones/${id}/juntar/`, conDatos("POST", { con }));
export const getJugadoresTestsFisicos = () => req("/fisico/jugadores/");
export const getFichaFisica = (id) => req(`/fisico/jugadores/${id}/`);
export const guardarSesionTests = (id, datos) =>
  (id ? req(`/fisico/sesiones/${id}/`, conDatos("PATCH", datos)) : req("/fisico/sesiones/", conDatos("POST", datos)));
export const borrarSesionTests = (id) => req(`/fisico/sesiones/${id}/`, { method: "DELETE" });
export const guardarValoracion = (id, datos) =>
  (id ? req(`/fisico/valoraciones/${id}/`, conDatos("PATCH", datos)) : req("/fisico/valoraciones/", conDatos("POST", datos)));
export const borrarValoracion = (id) => req(`/fisico/valoraciones/${id}/`, { method: "DELETE" });
