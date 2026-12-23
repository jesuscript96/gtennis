"use client";

// Menú de la aplicación (orden del 10/11/2026): 13 entradas, y dentro de cada
// una sus pestañas. Cada perfil ve solo lo suyo: lo que alguien no puede usar
// no le sale. Las reglas vienen del servidor (/auth/me/): perfil y funciones.
//
// Una ruta pertenece a la entrada en la que aparece como pestaña visible para
// ese usuario (p. ej. /mi-agenda es «Hoy» para el entrenador y una pestaña de
// «Entrenadores» para dirección).

export const perfil = (u) => u?.perfil
  || (u?.is_superadmin ? "direccion" : u?.is_coach ? "head_coach"
    : u?.is_preparador ? "preparador" : "entrenador");

export const esDireccion = (u) => perfil(u) === "direccion";
export const esHeadCoach = (u) => perfil(u) === "head_coach";
export const esEntrenador = (u) => perfil(u) === "entrenador";
export const esAdministracion = (u) => perfil(u) === "administracion";
export const esPreparador = (u) => perfil(u) === "preparador";
export const esFisio = (u) => perfil(u) === "fisio";
const club = (u) => esDireccion(u) || esHeadCoach(u);
const deportivo = (u) => club(u) || esEntrenador(u);
// Administración ve el cuadrante y quién está ahora en pista, sin tocarlos
// (04/12/2026, Mireia): los botones de cambiar los da «Toca el cuadrante».
const veHoy = (u) => club(u) || esAdministracion(u);
// El cuadrante, además, quien tenga la función «Ve el cuadrante» (18/12/2026,
// los preparadores Josep Mari y Alex Ante).
const veCuadrante = (u) => veHoy(u) || Boolean(u?.ve_cuadrante);
const todos = () => true;

export const MENU = [
  { key: "hoy", label: "Hoy", ve: (u) => deportivo(u) || esAdministracion(u), tabs: [
    { href: "/", label: "Todo el club", ve: veHoy },
    { href: "/mi-agenda", label: "Mi día", ve: esEntrenador },
  ] },
  { key: "cuadrante", label: "Cuadrante", ve: veCuadrante, tabs: [
    { href: "/cuadrante", label: "Cuadrante" },
    { href: "/semanas", label: "Todas las semanas" },
    // Las pistas que el club ocupa o que no se usan por la lluvia (21/12/2026):
    // dirección, Administración y head coaches.
    { href: "/pistas-no-disponibles", label: "Pistas no disponibles", ve: (u) => Boolean(u?.cierra_pistas) },
    // Los declara dirección; los demás que ven el cuadrante los consultan (22/12/2026).
    { href: "/festivos", label: "Festivos" },
    // A cuál se llevó a cada jugador (22/12/2026).
    { href: "/satelites", label: "Satélites usados" },
  ] },
  // «Del día» (25/11/2026): las faltas de un día por grupos, pensada para el
  // móvil; es lo primero que se abre. «Semana» es la lista para apuntarlas.
  { key: "faltas", label: "Faltas", ve: deportivo, tabs: [
    { href: "/faltas/dia", label: "Del día" },
    { href: "/faltas", label: "Semana" },
  ] },
  // Lo que pasó cada día, guardado para consultarlo meses después y para la
  // contabilidad (18/12/2026): dirección y Administración.
  { key: "asistencia", label: "Asistencia", ve: (u) => Boolean(u?.ve_asistencia), tabs: [
    { href: "/asistencia", label: "Por periodo" },
    { href: "/asistencia/dia", label: "Por día" },
    { href: "/asistencia/persona", label: "Por persona" },
  ] },
  { key: "avisos", label: "Avisos", ve: todos, tabs: [
    { href: "/avisos", label: "Avisos" },
  ] },
  { key: "jugadores", label: "Jugadores", ve: (u) => deportivo(u) || esAdministracion(u), tabs: [
    { href: "/jugadores", label: (u) => (esDireccion(u) || esAdministracion(u) ? "Fichas" : "Jugadores") },
    { href: "/mis-jugadores", label: "Día a día", ve: esDireccion },
    { href: "/jugador-turnos", label: "Horario habitual", ve: club },
    { href: "/rencillas", label: "Rencillas", ve: (u) => Boolean(u?.ve_reglas_jugador) },
    { href: "/contratos", label: "Contratos de patrocinio", ve: (u) => Boolean(u?.ve_reglas_jugador) },
    // La lista de todas a la vez (antes «Pref. superficie»), 11/11/2026.
    { href: "/preferencias-superficie", label: "Superficie", ve: (u) => Boolean(u?.ve_reglas_jugador) },
    // Correos y teléfonos de los padres y del jugador, y a quién va cada cosa (18/12/2026).
    { href: "/contactos", label: "Contactos y envíos" },
    // Móviles de las familias, lo que sale por WhatsApp y sus ajustes (15/12/2026).
    { href: "/whatsapp", label: "WhatsApp", ve: (u) => esDireccion(u) || esAdministracion(u) },
  ], ocultas: [{ href: "/jugador-responsables", ve: club }] },
  { key: "grupos", label: "Grupos", ve: deportivo, tabs: [
    { href: "/grupos", label: "Grupos" },
  ] },
  { key: "entrenadores", label: "Entrenadores", ve: deportivo, tabs: [
    { href: "/entrenadores", label: (u) => (esEntrenador(u) ? "Mi ficha" : "Entrenadores") },
    { href: "/mi-agenda", label: "Agenda", ve: club },
    { href: "/coaches", label: "Head coaches", ve: esDireccion },
  ] },
  { key: "torneos", label: "Torneos", ve: deportivo, tabs: [
    { href: "/torneos", label: "Calendario" },
    { href: "/torneos/jugadores", label: "Por jugador" },
    // También quien coordina Competición de tardes, para sus jugadores (25/11/2026).
    { href: "/torneos/nuevo", label: "Nuevo torneo", ve: (u) => club(u) || Boolean(u?.lleva_torneos) },
    // El correo del día 1 a las familias, que validan head coaches y dirección (25/11/2026).
    { href: "/torneos/correos", label: "Correos a familias", ve: (u) => club(u) || Boolean(u?.lleva_torneos) },
  ] },
  { key: "invitados", label: "Invitados", ve: (u) => Boolean(u?.aprueba_invitados), tabs: [
    { href: "/invitados", label: "Invitados" },
  ] },
  { key: "rendimiento", label: "Rendimiento", ve: (u) => deportivo(u) || esPreparador(u) || Boolean(u?.ve_informes), tabs: [
    // De un vistazo, cada jugador con su informe: tenis, física, validado, reunión y correo (14/12/2026).
    { href: "/informes/resumen", label: "Resumen", ve: esDireccion },
    { href: "/evaluaciones", label: (u) => (esPreparador(u) ? "Evaluaciones físicas" : "Evaluaciones"), ve: (u) => deportivo(u) || esPreparador(u) },
    { href: "/informes", label: "Informes", ve: (u) => Boolean(u?.ve_informes) },
    { href: "/tardes", label: "Competición de tardes", ve: (u) => Boolean(u?.coordina_informes) },
  ] },
  // Lesiones, tests físicos y movilidad de Alto rendimiento (17/12/2026). Las
  // lesiones las ven también head coaches y entrenadores (las de sus
  // jugadores); los tests y la movilidad, solo el equipo físico.
  { key: "fisico", label: "Físico", ve: (u) => Boolean(u?.ve_lesiones), tabs: [
    { href: "/fisico", label: "Lesiones" },
    { href: "/fisico/jugadores", label: "Tests y movilidad", ve: (u) => Boolean(u?.equipo_fisico) },
  ] },
  { key: "club", label: "Club", ve: esDireccion, tabs: [
    { href: "/sedes", label: "Sedes" },
    { href: "/pistas", label: "Pistas" },
    { href: "/divisiones-club", label: "Divisiones" },
    { href: "/escuelas", label: "Escuelas" },
    { href: "/configuracion", label: "Criterios del motor" },
    { href: "/funciones", label: "Personas y funciones" },
  ] },
  { key: "mantenimiento", label: "Mantenimiento e incidencias", ve: deportivo, tabs: [
    { href: "/mantenimiento", label: "Mantenimiento" },
    { href: "/feedback", label: "Peticiones de la app", ve: club },
  ] },
  { key: "cuenta", label: "Mi cuenta", ve: todos, tabs: [
    { href: "/mi-cuenta", label: "Mi cuenta" },
  ] },
];

// Pantallas que se juntaron con otra (10/11/2026): quien llegue por un enlace
// viejo va a la nueva.
export const RUTAS_VIEJAS = {
  "/ausencias": "/faltas",
  "/ausencias-fechas": "/faltas",
  "/vacaciones": "/mi-agenda",
  "/disponibilidad-entrenador": "/mi-agenda",
  "/responsables": "/jugadores",
  "/semana": "/cuadrante?vista=semana",
  "/divisiones": "/grupos?vista=division",
  "/ahora": "/",
};

const etiqueta = (x, u) => (typeof x === "function" ? x(u) : x);

/** Las entradas que ve el usuario, cada una con sus pestañas visibles. */
export function menuDe(u) {
  return MENU.filter((e) => e.ve(u))
    .map((e) => ({
      ...e,
      tabs: e.tabs.filter((t) => !t.ve || t.ve(u)).map((t) => ({ ...t, label: etiqueta(t.label, u) })),
    }))
    .filter((e) => e.tabs.length > 0)
    .map((e) => ({ ...e, href: e.tabs[0].href }));
}

const encaja = (path, href) => path === href || (href !== "/" && path.startsWith(href + "/"));

/** La entrada y la pestaña a las que pertenece una ruta (la pestaña más larga que encaje). */
export function dondeEsta(path, u) {
  // Una pestaña que existe pero no es para este usuario no se cuela por
  // prefijo (p. ej. /torneos/nuevo para el entrenador por estar en /torneos).
  const oculta = MENU.flatMap((e) => [...e.tabs, ...(e.ocultas || [])].map((t) => ({ e, t })))
    .filter(({ e, t }) => encaja(path, t.href) && !(e.ve(u) && (!t.ve || t.ve(u))))
    .reduce((m, { t }) => Math.max(m, t.href.length), -1);
  let mejor = null;
  for (const e of menuDe(u)) {
    const ocultas = (MENU.find((m) => m.key === e.key).ocultas || [])
      .filter((t) => !t.ve || t.ve(u)).map((t) => ({ ...t, oculta: true }));
    for (const t of [...e.tabs, ...ocultas]) {
      if (encaja(path, t.href) && (!mejor || t.href.length > mejor.largo)) {
        mejor = { entrada: e, tab: t.oculta ? e.tabs[0] : t, largo: t.href.length };
      }
    }
  }
  return mejor && mejor.largo >= oculta ? mejor : null;
}
