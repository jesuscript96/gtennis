"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  getGrupos, grupoCompartir, grupoMover, grupoMoverEntrenador, grupoOrdenar,
  grupoQuitar, resource,
} from "../../../lib/api";
import DivisionesRanking from "../../../components/DivisionesRanking";
import { estaFuera } from "../../../lib/baja";
import { confirmar } from "../../../lib/preguntar";

/**
 * El organigrama de la academia, como está en el Excel de dirección: cada
 * bloque es un coach, dentro van las columnas de sus entrenadores y bajo cada
 * columna sus alumnos.
 *
 * Se reorganiza arrastrando, y cada cosa solo entra donde tiene sentido: un
 * alumno cae en una columna de entrenador, y una columna entera —el entrenador
 * con sus alumnos— cae en un bloque. Al soltar se guarda.
 *
 * El arrastre va con eventos de puntero y NO con el drag-and-drop de HTML5. No
 * es capricho: la fila del alumno es un botón, y un control de formulario se
 * come el gesto, así que con `draggable` el navegador no llegaba a empezar el
 * arrastre nunca. Con punteros da igual lo que haya dentro, y de paso se puede
 * pintar el fantasma que sigue al cursor y desplazar la página sola al llegar
 * a los bordes.
 *
 * En táctil no se arrastra —el dedo tiene que poder desplazar la lista— así
 * que ahí se toca a quien se mueve y luego "Traer aquí" en el destino. Eso
 * funciona también con ratón, para quien lo prefiera.
 *
 * Los bloques con color son los grupos de gestión de la tabla del club
 * (13/10/2026): cada entrenador gestiona su columna y ve al resto de jugadores
 * de su color. Salen primero y pintados de ese color. Su head coach (Dani,
 * Pablo, Santi) mueve a los alumnos de su color; las columnas entre bloques
 * solo las mueve dirección.
 *
 * Desde el 14/10/2026 la ven todos igual (el entrenador, solo mirando), y las
 * columnas de un bloque se ordenan de izquierda a derecha arrastrándolas por la
 * cabecera: dirección en todos los bloques, el head coach en el suyo.
 *
 * 21/10/2026: segunda pestaña, «Por división». Desde el 10/11/2026 es la
 * antigua pantalla Divisiones: ranking y cambio de división, solo dirección.
 *
 * 10/11/2026: mover a un alumno solo cambia quién le gestiona; sus porcentajes
 * se cambian en su ficha (si el nuevo no le entrena, se avisa).
 *
 * 17/11/2026: el head coach tiene siempre su columna (Santi no tenía dónde
 * recibir a nadie) y dos entrenadores que llevan el mismo grupo salen como una
 * sola columna, «Mario Muniesa / Jorge Ibáñez» (`entrenador.ids`).
 *
 * 19/11/2026: solo los grupos de color. Los bloques grises del final («ALVARO
 * MANTOAN», «Sin bloque») ya no salen; los entrenadores sin grupo de color van
 * en una línea para dirección, desde la que se arrastran a un grupo. En «Sin
 * grupo» no salen invitados ni quien ya se fue, y las altas que aún no han
 * empezado llevan la fecha en que llegan.
 *
 * 19/11/2026 (tarde): el head coach de un color veía solo su bloque (y «Sin
 * grupo»), también en «Por división».
 *
 * 03/12/2026: el head coach vuelve a ver todos los grupos y divisiones, con el
 * suyo el primero; solo mueve alumnos en las columnas de su color
 * (`editar_en`), los demás bloques salen en solo lectura.
 */
const VISTAS = [["entrenador", "Por entrenador"], ["division", "Por división"]];

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const fechaCorta = (iso) => {
  const [, m, d] = String(iso).split("-").map(Number);
  return `${d} ${MESES[m - 1]}`;
};
const hoyIso = () => {
  const h = new Date();
  return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, "0")}-${String(h.getDate()).padStart(2, "0")}`;
};
// «llega el 20 nov» / «del 30 nov al 12 dic»: solo para quien aún no ha empezado.
function cuandoLlega(j) {
  if (estaFuera(j) && j.fecha_vuelta) return `fuera, vuelve el ${fechaCorta(j.fecha_vuelta)}`;
  if (!j.fecha_alta || j.fecha_alta <= hoyIso()) return "";
  return j.fecha_baja
    ? `del ${fechaCorta(j.fecha_alta)} al ${fechaCorta(j.fecha_baja)}`
    : `llega el ${fechaCorta(j.fecha_alta)}`;
}

export default function Page() {
  const [vista, setVista] = useState("entrenador");
  // La pestaña viene en el enlace (?vista=division) o se recuerda la última.
  useEffect(() => {
    try {
      const pedida = new URLSearchParams(window.location.search).get("vista");
      const v = pedida || localStorage.getItem("gt_grupos_vista");
      if (VISTAS.some(([k]) => k === v)) setVista(v);
    } catch {}
  }, []);
  const elegir = (v) => {
    setVista(v);
    try { localStorage.setItem("gt_grupos_vista", v); } catch {}
  };
  const pestanas = (
    <div className="tabs-inv" role="tablist">
      {VISTAS.map(([k, t]) => (
        <button key={k} type="button" role="tab" aria-selected={vista === k}
          className={`chip${vista === k ? " on" : ""}`} onClick={() => elegir(k)}>
          {t}
        </button>
      ))}
    </div>
  );
  return vista === "division"
    ? <DivisionesRanking pestanas={pestanas} />
    : <PorEntrenador pestanas={pestanas} />;
}

function PorEntrenador({ pestanas }) {
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [busca, setBusca] = useState("");
  // Lo que se está moviendo, se arrastre o se toque: { tipo, id, nombre, desde }
  const [cogido, setCogido] = useState(null);
  const [encima, setEncima] = useState(null);
  // Al arrastrar una columna: en qué bloque cae y delante de quién
  // ({ coach, antes }; `antes` null = al final).
  const [insercion, setInsercion] = useState(null);
  const [fantasma, setFantasma] = useState(null);
  // Se arrastra con el puntero (true) o se ha cogido tocando (false). Importa
  // porque los botones "Traer aquí" solo valen para el toque: si salieran
  // mientras se arrastra, empujarían la página y el destino se movería.
  const [arrastrando, setArrastrando] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const arrastre = useRef(null);
  // Los manejadores de ventana viven en el efecto (necesitan `soltarEn`), pero
  // quien los engancha es el pointerdown de cada fila: se pasan por aquí.
  const manejadores = useRef({});

  const cargar = useCallback(async () => {
    try {
      setDatos(await getGrupos());
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => { cargar(); }, [cargar]);

  // Mover alumnos (dirección y el head coach de un color) y mover columnas
  // de un bloque a otro (solo dirección).
  const editable = !!datos?.puede_editar;
  // En qué columnas mueve alumnos: todas (dirección, `editar_en` null) o las
  // de su color (head coach); el resto de grupos los ve sin tocarlos.
  const editarEn = datos?.editar_en == null ? null : new Set(datos.editar_en);
  const editaColumna = (entrenadorId) =>
    editable && (editarEn === null || editarEn.has(entrenadorId));
  const columnasEditables = !!datos?.puede_mover_entrenadores;
  const ordenables = new Set(datos?.puede_ordenar || []);
  const puedeOrdenar = (coachId) => coachId != null && ordenables.has(coachId);

  const limpiar = useCallback(() => {
    setCogido(null);
    setEncima(null);
    setInsercion(null);
    setFantasma(null);
    setArrastrando(false);
    document.body.classList.remove("arrastrando");
  }, []);

  const accion = useCallback(async (fn, mensaje) => {
    setOcupado(true); setError(""); setAviso("");
    try {
      const extra = await fn();
      setAviso(typeof extra === "string" ? `${mensaje} ${extra}` : mensaje);
      await cargar();
    } catch (e) {
      setError(e.message);
    }
    setOcupado(false);
  }, [cargar]);

  // --- soltar: lo mismo para el arrastre y para el toque --------------------
  const soltarEn = useCallback(async (zona, q) => {
    limpiar();
    if (!q || !zona) return;
    if (q.tipo === "jugador") {
      if (zona.entrenador === null) {
        if (!q.desde) return;
        return accion(
          () => grupoQuitar(q.id, q.desde),
          `${q.nombre} sale de su grupo.`
        );
      }
      if (zona.entrenador === q.desde) return;
      if (zona.compartir) {
        return accion(
          () => grupoCompartir(q.id, zona.entrenador),
          `${zona.nombre} comparte la gestión de ${q.nombre}.`
        );
      }
      // Mover solo cambia quién le gestiona; los porcentajes, en su ficha.
      return accion(
        async () => ((await grupoMover(q.id, zona.entrenador))?.revisar_porcentajes
          ? "Sigue entrenando con los mismos porcentajes: cámbialos en su ficha si hace falta."
          : null),
        `${q.nombre} pasa al grupo de ${zona.nombre}.`
      );
    }
    if (zona.quitar) {
      if (!await confirmar(
        `¿Quitar a ${q.nombre} de la lista de grupos?\n\n` +
        "Deja de estar activo: no entra en el reparto ni sale aquí. Sus " +
        "alumnos se quedan sin responsable hasta que los lleves a otro grupo. " +
        "Se puede volver a activar desde Entrenadores."
      )) return;
      // Una columna de dos (Mario / Jorge) se quita entera.
      return accion(
        () => Promise.all((q.ids || [q.id]).map(
          (id) => resource("entrenadores").update(id, { activo: false }))),
        `${q.nombre} fuera de la lista de grupos.`
      );
    }
    if (zona.orden) {
      // Orden nuevo del bloque: sus columnas sin la que se mueve, y esta
      // delante de `antes` (o al final).
      const bloque = datos?.bloques.find((b) => b.coach?.id === zona.coach);
      const ids = (bloque?.grupos || []).map((g) => g.entrenador.id)
        .filter((id) => id !== q.id);
      const i = zona.antes == null ? ids.length : ids.indexOf(zona.antes);
      ids.splice(i < 0 ? ids.length : i, 0, q.id);
      if (zona.coach === q.desde) {
        const antes = (bloque?.grupos || []).map((g) => g.entrenador.id);
        if (antes.join() === ids.join()) return;
        return accion(() => grupoOrdenar(zona.coach, ids),
          `Orden de ${zona.nombre} guardado.`);
      }
      return accion(async () => {
        await grupoMoverEntrenador(q.id, zona.coach, q.desde);
        await grupoOrdenar(zona.coach, ids);
      }, `${q.nombre} y sus alumnos pasan al bloque de ${zona.nombre}.`);
    }
    if (zona.coach === q.desde) return;
    return accion(
      () => grupoMoverEntrenador(q.id, zona.coach, q.desde),
      zona.coach
        ? `${q.nombre} y sus alumnos pasan al bloque de ${zona.nombre}.`
        : `${q.nombre} se queda sin grupo.`
    );
  }, [accion, limpiar, datos]);

  // --- arrastre con eventos de puntero -------------------------------------
  // Delante de qué columna del bloque cae el puntero, en orden de lectura (de
  // izquierda a derecha y, si se apilan, de arriba abajo). null = al final.
  function columnaSiguiente(bloque, x, y, mover) {
    const cols = [...bloque.querySelectorAll(".columnas > .columna")]
      .filter((c) => Number(c.dataset.entrenador) !== mover);
    for (const c of cols) {
      const r = c.getBoundingClientRect();
      if (y < r.top || (y <= r.bottom && x < r.left + r.width / 2)) {
        return Number(c.dataset.entrenador);
      }
    }
    return null;
  }

  // Zona de destino bajo el cursor, de las que aceptan lo que se lleva.
  function zonaEn(x, y, tipo, payload) {
    const el = document.elementFromPoint(x, y);
    if (!el) return null;
    if (tipo === "entrenador") {
      const papelera = el.closest('[data-zona="quitar"]');
      if (papelera) return { clave: "quitar", quitar: true };
      // Una columna cae en un bloque, delante de la columna que toque: en el
      // suyo se reordena (dirección y su head coach) y en otro, se muda
      // (solo dirección).
      const bloque = el.closest('[data-zona="entrenador"]');
      if (!bloque) return null;
      const coach = bloque.dataset.coach ? Number(bloque.dataset.coach) : null;
      // Los de la línea «sin grupo» llevan `desde: 0` (no están en ningún
      // grupo de color, pero sí en los bloques generales de Sergio e Iván, que
      // no hay que tocar al darles grupo).
      const mismo = coach === payload.desde || (coach == null && payload.desde === 0);
      if (coach == null) {
        // «Sin grupo»: ahí no hay orden, solo se saca del grupo (dirección).
        return payload.muda && !mismo
          ? { clave: "bloque-sin", coach: null, nombre: bloque.dataset.nombre }
          : null;
      }
      if (mismo ? !payload.ordena : !payload.muda) return null;
      const antes = columnaSiguiente(bloque, x, y, payload.id);
      return {
        clave: `orden-${coach}-${antes ?? "fin"}`, orden: true,
        coach, antes, nombre: bloque.dataset.nombre,
      };
    }
    const destino = el.closest(`[data-zona="${tipo}"]`);
    if (!destino) return null;
    const d = destino.dataset;
    return {
      clave: d.clave,
      nombre: d.nombre,
      entrenador: d.entrenador ? Number(d.entrenador) : null,
      coach: d.coach ? Number(d.coach) : null,
    };
  }

  useEffect(() => {
    function alMover(e) {
      const a = arrastre.current;
      if (!a) return;
      if (!a.activo) {
        // Umbral: sin esto, un clic con un temblor de 1px ya sería arrastre.
        if (Math.hypot(e.clientX - a.x, e.clientY - a.y) < 5) return;
        a.activo = true;
        setCogido(a.payload);
        setArrastrando(true);
        document.body.classList.add("arrastrando");
      }
      setFantasma({ x: e.clientX, y: e.clientY, nombre: a.payload.nombre });
      const zona = zonaEn(e.clientX, e.clientY, a.payload.tipo, a.payload);
      setEncima(zona ? zona.clave : null);
      setInsercion(zona?.orden ? { coach: zona.coach, antes: zona.antes } : null);

      // Al llegar a los bordes la página se desplaza sola: si no, no se puede
      // llevar a nadie de la lista de arriba a un bloque de más abajo.
      const margen = 70, paso = 14;
      if (e.clientY < margen) window.scrollBy(0, -paso);
      else if (e.clientY > window.innerHeight - margen) window.scrollBy(0, paso);
    }

    function alSoltar(e) {
      const a = arrastre.current;
      arrastre.current = null;
      window.removeEventListener("pointermove", alMover);
      window.removeEventListener("pointerup", alSoltar);
      window.removeEventListener("pointercancel", alCancelar);
      if (!a || !a.activo) return;  // fue un clic: lo recoge el onClick
      soltarEn(zonaEn(e.clientX, e.clientY, a.payload.tipo, a.payload), a.payload);
    }

    function alCancelar() {
      arrastre.current = null;
      window.removeEventListener("pointermove", alMover);
      window.removeEventListener("pointerup", alSoltar);
      window.removeEventListener("pointercancel", alCancelar);
      limpiar();
    }

    manejadores.current = { alMover, alSoltar, alCancelar };
    return () => {
      window.removeEventListener("pointermove", alMover);
      window.removeEventListener("pointerup", alSoltar);
      window.removeEventListener("pointercancel", alCancelar);
    };
  }, [soltarEn, limpiar]);

  function empezarArrastre(e, payload) {
    if (ocupado) return;
    if (payload.tipo === "jugador" && !payload.edita) return;
    if (payload.tipo === "entrenador" && !payload.ordena && !payload.muda) return;
    // El dedo tiene que poder desplazar la lista: en táctil se mueve tocando.
    if (e.pointerType === "touch" || e.button !== 0) return;
    if (e.target.closest("button.quitar, button.traer")) return;
    const h = manejadores.current;
    if (!h.alMover) return;
    arrastre.current = { payload, x: e.clientX, y: e.clientY, activo: false };
    window.addEventListener("pointermove", h.alMover);
    window.addEventListener("pointerup", h.alSoltar);
    window.addEventListener("pointercancel", h.alCancelar);
  }

  if (!datos) {
    return (
      <div className="page grupos">
        <h1>Grupos</h1>
        {pestanas}
        {error ? <p className="err">{error}</p> : <p className="msg">Cargando…</p>}
      </div>
    );
  }

  const coincide = (j) =>
    !busca.trim() || j.nombre.toLowerCase().includes(busca.trim().toLowerCase());
  const moviendoJugador = cogido?.tipo === "jugador";
  const moviendoEntrenador = cogido?.tipo === "entrenador";
  // Los botones de destino son la alternativa al arrastre, no su compañía.
  const conBotones = !!cogido && !arrastrando;

  // --- piezas --------------------------------------------------------------
  const alumno = (j, entrenador) => {
    // Los de «Sin grupo» los coloca quien edita; los de una columna, quien
    // puede editar esa columna.
    const edita = entrenador ? editaColumna(entrenador.id) : editable;
    const payload = {
      tipo: "jugador", id: j.id, nombre: j.nombre,
      desde: entrenador ? entrenador.id : null, edita,
    };
    return (
      <li key={`${entrenador ? entrenador.id : "sin"}-${j.id}`}
        className={moviendoJugador && cogido.id === j.id ? "cogido" : ""}
        onPointerDown={(e) => { e.stopPropagation(); empezarArrastre(e, payload); }}>
        <button type="button" className="nombre-alumno" disabled={!edita}
          title={edita ? "Arrástralo, o tócalo y elige destino" : undefined}
          onClick={() => setCogido(payload)}>
          <span className="div-badge">{j.division ? `D${j.division}` : "—"}</span>
          <span className="txt">{j.nombre}</span>
          {!entrenador && j.edad != null && <span className="edad">{j.edad} años</span>}
          {(!entrenador || estaFuera(j)) && cuandoLlega(j) && <span className="llega">{cuandoLlega(j)}</span>}
        </button>
        {edita && entrenador && (
          <button type="button" className="quitar" disabled={ocupado}
            title={`${entrenador.nombre} deja de llevarle`}
            onClick={() => accion(
              () => grupoQuitar(j.id, entrenador.id),
              `${entrenador.nombre} ya no lleva a ${j.nombre}.`
            )}>
            ✕
          </button>
        )}
      </li>
    );
  };

  const columna = (g, coachId, ultima) => {
    const e = g.entrenador;
    const propios = g.jugadores.filter(coincide);
    const clave = `col-${e.id}`;
    const payload = {
      tipo: "entrenador", id: e.id, ids: e.ids, nombre: e.nombre, desde: coachId,
      ordena: puedeOrdenar(coachId), muda: columnasEditables,
    };
    const arrastrable = payload.ordena || payload.muda;
    const aqui = insercion && insercion.coach === coachId;
    // Una columna de otro grupo no recibe alumnos del head coach.
    const recibe = editaColumna(e.id);
    return (
      <article key={e.id}
        onPointerDown={(ev) => empezarArrastre(ev, payload)}
        data-zona={recibe ? "jugador" : undefined}
        data-clave={clave} data-entrenador={e.id} data-nombre={e.nombre}
        className={[
          "columna",
          moviendoEntrenador && cogido.id === e.id ? "cogido" : "",
          encima === clave ? "encima" : "",
          moviendoJugador && recibe ? "esperando" : "",
          aqui && insercion.antes === e.id ? "insertar-antes" : "",
          aqui && insercion.antes == null && ultima ? "insertar-despues" : "",
        ].filter(Boolean).join(" ")}>
        <header className="col-head"
          style={arrastrable ? undefined : { cursor: "default" }}
          onClick={() => columnasEditables && setCogido(payload)}
          title={arrastrable
            ? (columnasEditables
              ? "Arrastra la columna para ordenarla o llevarla a otro bloque"
              : "Arrastra la columna para ordenarla")
            : undefined}>
          {arrastrable && <span className="agarre" aria-hidden="true">⠿</span>}
          <div>
            <h3>{e.nombre}</h3>
            <p className="sub">{e.divisiones} · {g.jugadores.length} alumno
              {g.jugadores.length === 1 ? "" : "s"}</p>
          </div>
        </header>

        {moviendoJugador && conBotones && recibe && (
          <div className="traer-acciones">
            <button className="btn sm traer" disabled={ocupado}
              onClick={() => soltarEn({ entrenador: e.id, nombre: e.nombre }, cogido)}>
              Traer aquí
            </button>
            {cogido?.desde && cogido.desde !== e.id && (
              <button className="btn ghost sm traer" disabled={ocupado}
                title="Lo gestionan los dos: sale en las dos columnas"
                onClick={() => soltarEn({ entrenador: e.id, nombre: e.nombre, compartir: true }, cogido)}>
                Compartir gestión
              </button>
            )}
          </div>
        )}

        {propios.length === 0 ? (
          <p className="msg">{busca ? "Ninguno con ese nombre." : "Sin alumnos."}</p>
        ) : (
          <ul className="miembros">{propios.map((j) => alumno(j, e))}</ul>
        )}

      </article>
    );
  };

  const sinGrupo = datos.sin_grupo.filter(coincide);
  const sinGrupoEnt = datos.sin_grupo_entrenadores || [];

  return (
    <div className="page grupos">
      <div className="page-head">
        <h1>Grupos</h1>
        {!editable && <span className="pill no">Solo lectura</span>}
      </div>
      {pestanas}
      {editable && (
        <p className="help">
          Arrastra un <b>alumno</b> a la columna de otro entrenador
          {columnasEditables && <>, o una <b>columna entera</b> (por su cabecera) a otro bloque</>}.
          {ordenables.size > 0 && <> Las columnas se ordenan de izquierda a derecha
          arrastrándolas por la cabecera.</>}{" "}
          El alumno pasa a ese grupo: le gestiona el de la columna. Con quién entrena
          y en qué porcentaje no cambia: se retoca en su ficha. Con <b>Compartir gestión</b>
          lo llevan los dos. En el móvil, toca a quien mueves y luego <b>Traer aquí</b>.
          {editarEn !== null && <> Ves todos los grupos, pero solo mueves alumnos
          en el <b>tuyo</b>; los demás son de solo lectura.</>}
        </p>
      )}
      <p className="help">
        Los bloques de <b>color</b> son los grupos de gestión: cada entrenador
        gestiona los alumnos de su columna y ve —y puede editar— al resto de
        alumnos de su color, aunque los suyos le salen primero.
      </p>

      <div className="toolbar">
        <input className="search" placeholder="Buscar alumno…" value={busca}
          onChange={(e) => setBusca(e.target.value)} />
      </div>

      {error && <p className="err">{error}</p>}
      {aviso && <p className="ok-msg">{aviso}</p>}

      {conBotones && (
        <div className="barra-cogido">
          <span>
            Moviendo {moviendoJugador ? "a" : "la columna de"}{" "}
            <b>{cogido.nombre}</b>. Suéltalo en{" "}
            {moviendoJugador ? "una columna" : "un bloque"} o toca «Traer aquí».
          </span>
          <button className="btn ghost sm" onClick={limpiar}>Cancelar</button>
        </div>
      )}

      {moviendoEntrenador && columnasEditables && (
        <div data-zona="quitar"
          className={`zona-quitar${encima === "quitar" ? " encima" : ""}`}>
          <span>Soltar aquí para quitar a <b>{cogido.nombre}</b> de la lista</span>
          {conBotones && (
            <button className="btn ghost sm" disabled={ocupado}
              onClick={() => soltarEn({ quitar: true }, cogido)}>
              Quitar de la lista
            </button>
          )}
        </div>
      )}

      {datos.sin_grupo.length > 0 && (
        <section
          data-zona="jugador" data-clave="sin-grupo" data-nombre="Sin grupo"
          className={`bloque huerfanos${encima === "sin-grupo" ? " encima" : ""}${moviendoJugador ? " esperando" : ""}`}>
          <header className="bloque-head">
            <h2>Sin grupo</h2>
            <span className="cuenta">
              {datos.sin_grupo.length} alumno{datos.sin_grupo.length === 1 ? "" : "s"} · todavía en ninguna columna
            </span>
            {moviendoJugador && conBotones && editable && cogido.desde && (
              <button className="btn sm traer" disabled={ocupado}
                onClick={() => soltarEn({ entrenador: null }, cogido)}>
                Dejar sin grupo
              </button>
            )}
          </header>
          {sinGrupo.length === 0
            ? <p className="msg">Ninguno con ese nombre.</p>
            : <ul className="miembros sueltos">{sinGrupo.map((j) => alumno(j, null))}</ul>}
        </section>
      )}

      {datos.bloques.map((b) => {
        const clave = b.coach ? `bloque-${b.coach.id}` : "bloque-sin";
        const alumnos = new Set(b.grupos.flatMap((g) => g.jugadores.map((j) => j.id))).size;
        // Una columna de dos (Mario / Jorge) son dos entrenadores.
        const entrenadores = b.grupos.reduce(
          (n, g) => n + (g.entrenador.ids?.length || 1), 0);
        const color = b.coach?.color;
        // Para el head coach, los grupos de los demás: se ven, no se tocan.
        const ajeno = editable && editarEn !== null
          && !b.grupos.some((g) => editaColumna(g.entrenador.id));
        return (
          <section key={clave}
            data-zona="entrenador" data-clave={clave}
            data-coach={b.coach ? b.coach.id : ""}
            data-nombre={b.coach ? b.coach.nombre : "sin bloque"}
            className={[
              "bloque",
              color ? `grupo-color color-${color}` : "",
              encima === clave
                || (moviendoEntrenador && b.coach && insercion?.coach === b.coach.id
                    && b.coach.id !== cogido.desde) ? "encima" : "",
              moviendoEntrenador && (columnasEditables || b.coach?.id === cogido.desde)
                ? "esperando" : "",
            ].filter(Boolean).join(" ")}>
            <header className="bloque-head">
              <h2>{b.coach ? b.coach.nombre : "Sin bloque"}</h2>
              {color && <span className="pill-color">Grupo {b.coach.color_nombre.toLowerCase()}</span>}
              {ajeno && <span className="pill no">Solo lectura</span>}
              <span className="cuenta">
                {entrenadores} entrenador{entrenadores === 1 ? "" : "es"}
                {" · "}{alumnos} alumno{alumnos === 1 ? "" : "s"}
              </span>
              {color && (
                <span className="nota-grupo">
                  Cada entrenador gestiona su columna y ve al resto de alumnos
                  del grupo.
                </span>
              )}
              {moviendoEntrenador && conBotones && columnasEditables && (
                <button className="btn sm traer" disabled={ocupado}
                  onClick={() => soltarEn({
                    coach: b.coach ? b.coach.id : null,
                    nombre: b.coach ? b.coach.nombre : "sin bloque",
                  }, cogido)}>
                  Traer aquí
                </button>
              )}
            </header>
            {b.grupos.length === 0 ? (
              <p className="msg">
                Bloque vacío{columnasEditables ? " · arrastra aquí una columna" : ""}.
              </p>
            ) : (
              <div className="columnas">
                {b.grupos.map((g, i) => columna(g, b.coach ? b.coach.id : null,
                  i === b.grupos.length - 1))}
              </div>
            )}
          </section>
        );
      })}

      {columnasEditables && (sinGrupoEnt.length > 0 || moviendoEntrenador) && (
        <section data-zona="entrenador" data-clave="bloque-sin" data-coach=""
          data-nombre="sin grupo"
          className={[
            "sin-grupo-ent",
            encima === "bloque-sin" ? "encima" : "",
            moviendoEntrenador && cogido.desde !== 0 ? "esperando" : "",
          ].filter(Boolean).join(" ")}>
          <span className="titulo">Entrenadores sin grupo</span>
          {sinGrupoEnt.length === 0
            ? <span className="msg">Suelta aquí una columna para sacarla de su grupo.</span>
            : sinGrupoEnt.map((e) => {
              const payload = {
                tipo: "entrenador", id: e.id, ids: e.ids, nombre: e.nombre,
                desde: 0, ordena: false, muda: true,
              };
              return (
                <button key={e.id} type="button"
                  className={`ent-suelto${moviendoEntrenador && cogido.id === e.id ? " cogido" : ""}`}
                  title="Arrástralo a un grupo de color, o tócalo y elige «Traer aquí»"
                  onPointerDown={(ev) => empezarArrastre(ev, payload)}
                  onClick={() => setCogido(payload)}>
                  {e.nombre}
                </button>
              );
            })}
          {moviendoEntrenador && conBotones && cogido.desde !== 0 && (
            <button className="btn sm traer" disabled={ocupado}
              onClick={() => soltarEn({ coach: null, nombre: "sin grupo" }, cogido)}>
              Traer aquí
            </button>
          )}
        </section>
      )}

      {fantasma && (
        <div className="fantasma" style={{ left: fantasma.x, top: fantasma.y }}>
          {fantasma.nombre}
        </div>
      )}
    </div>
  );
}
