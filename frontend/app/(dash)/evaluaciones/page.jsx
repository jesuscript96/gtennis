"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  crearEvaluacion, crearEvaluacionFisica, getEvaluaciones, getEvaluacionesFisicas, getJugadoresFisico,
  getJugadoresTenis, getUser, refrescarUsuario,
} from "../../../lib/api";
import { fmtLarga } from "../../../lib/torneos";
import RepartoFisico from "../../../components/RepartoFisico";
import ReunionInforme, { estadoReunion } from "../../../components/ReunionInforme";

// En qué punto está el informe de una evaluación terminada (10/11/2026).
const ESTADO_INFORME = {
  PENDIENTE: ["Pendiente de validar", "pend"],
  DEVUELTO: ["Devuelta: corregir", "no"],
  VALIDADO: ["Validada", "ok"],
};

/** Las opciones del desplegable por escuela; con una sola, sin grupos.
 * Invitados (01/12/2026): los que dirección te ha pedido evaluar. */
function Grupos({ grupos, opcion }) {
  const llenos = grupos.filter(([, l]) => l.length > 0);
  if (llenos.length <= 1) return llenos.flatMap(([, l]) => l.map(opcion));
  return llenos.map(([t, l]) => <optgroup key={t} label={t}>{l.map(opcion)}</optgroup>);
}

// Alto rendimiento, después Competición de tardes y los invitados, en todas
// partes (10/12/2026, Sergio): en el desplegable y en la lista.
const CIRCUITOS = [["alto_rendimiento", "Alto rendimiento"], ["tardes", "Competición de tardes"], ["invitado", "Invitados"]];

function PorCircuito({ lista, fila }) {
  return CIRCUITOS.map(([c, titulo]) => {
    const suyas = lista.filter((e) => (e.circuito || "alto_rendimiento") === c);
    if (suyas.length === 0) return null;
    return (
      <section key={c} className="eval-seccion">
        <h2 className="eval-seccion-titulo">{titulo} <span>· {suyas.length}</span></h2>
        <ul className="eval-lista">{suyas.map(fila)}</ul>
      </section>
    );
  });
}

// En qué punto está cada evaluación de tenis, para filtrar la lista.
const ESTADOS = [
  ["todas", "Todas", () => true],
  ["medias", "A medias", (e) => e.estado === "BORRADOR"],
  ["validar", "Por validar", (e) => e.estado !== "BORRADOR" && e.informe?.estado === "PENDIENTE"],
  ["devueltas", "Devueltas", (e) => e.informe?.estado === "DEVUELTO"],
  ["validadas", "Validadas", (e) => e.informe?.estado === "VALIDADO"],
];

function EstadoEvaluacion({ e }) {
  if (e.estado === "BORRADOR") return <span className="pill pend">A medias{e.formato === "TEXTO" ? "" : ` · ${e.puntuados}/34`}</span>;
  const [texto, pill] = ESTADO_INFORME[e.informe?.estado] || ["Terminada", "ok"];
  // Validada: cómo va la reunión con el jugador (02/12/2026).
  const reunion = e.informe?.estado === "VALIDADO" && estadoReunion(e.informe.reunion);
  return (
    <>
      <span className={`pill ${pill}`}>{texto}</span>
      {reunion && <span className={`pill ${reunion[1]}`}>{reunion[0]}</span>}
    </>
  );
}

/** Las reuniones que le tocan a este entrenador (02/12/2026): sus informes
 * validados en los que aún no ha confirmado la reunión con el jugador. Desde
 * el 21/12/2026 también los de los jugadores que lleva ahora y evaluó otro
 * (`por_gestion`: el jugador cambió de entrenador después de la evaluación). */
function ReunionesPendientes({ evaluaciones, onCambio }) {
  const mias = evaluaciones.filter((e) => e.informe?.estado === "VALIDADO" && e.informe.reunion?.es_mia
    && !e.informe.reunion.hecha_en);
  if (mias.length === 0) return null;
  return (
    <section>
      <h2 className="reuniones-titulo">Reuniones con jugadores · {mias.length}</h2>
      <p className="eval-nota">
        Su informe ya está validado: reúnete con el jugador para comentárselo. Pon el día y la hora y, cuando
        la hayas hecho, confírmalo; entonces se envía a la familia.
      </p>
      <ul className="reuniones-mias">
        {mias.map((e) => (
          <li key={e.id} className="card">
            <div className="reuniones-cab">
              <Link href={`/evaluaciones/${e.id}`} className="eval-lista-nombre">{e.jugador_nombre}</Link>
              <span className="eval-lista-meta">
                validado · evaluación {e.informe.reunion.por_gestion && e.nombre_evaluador
                  ? `de ${e.nombre_evaluador} ` : ""}del {fmtLarga(e.fecha)}
              </span>
            </div>
            <ReunionInforme informeId={e.informe.id} reunion={e.informe.reunion} titulo={false}
              onCambio={(inf) => onCambio(e.id, inf.reunion)} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function Tenis({ pestanas }) {
  const router = useRouter();
  const params = useSearchParams();
  const [evaluaciones, setEvaluaciones] = useState(null);
  const [jugadores, setJugadores] = useState([]);
  const [elegido, setElegido] = useState(params.get("jugador") || "");
  const [busca, setBusca] = useState("");
  const [estado, setEstado] = useState("todas");
  const [creando, setCreando] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    getEvaluaciones().then(setEvaluaciones).catch((e) => setError(e.message));
    getJugadoresTenis().then(setJugadores).catch(() => {});
  }, []);

  async function empezar() {
    setCreando(true); setError("");
    try {
      const ev = await crearEvaluacion({ jugador: Number(elegido) });
      router.push(`/evaluaciones/${ev.id}`);
    } catch (e) {
      // Competición de tardes: ya hay una de tenis en su informe en curso → a esa.
      if (e.cuerpo?.existente) { router.push(`/evaluaciones/${e.cuerpo.existente}`); return; }
      setError(e.message); setCreando(false);
    }
  }

  const q = busca.trim().toLowerCase();
  const buscadas = (evaluaciones || []).filter((e) =>
    !q || e.jugador_nombre.toLowerCase().includes(q) || e.nombre_evaluador.toLowerCase().includes(q));
  const cuenta = Object.fromEntries(ESTADOS.map(([k, , f]) => [k, buscadas.filter(f).length]));
  const lista = buscadas.filter(ESTADOS.find(([k]) => k === estado)[2]);
  const cambiaReunion = (evId, reunion) => setEvaluaciones((l) => l.map((e) => (
    e.id === evId ? { ...e, informe: { ...e.informe, reunion } } : e)));
  // Competición de tardes va aparte en el desplegable (27/10/2026).
  const tardes = jugadores.filter((j) => j.solo_informes);
  const invitados = jugadores.filter((j) => j.invitado);
  const resto = jugadores.filter((j) => !j.solo_informes && !j.invitado);
  const opcion = (j) => (
    <option key={j.id} value={j.id}>{j.nombre}{j.ultima ? ` · última ${fmtLarga(j.ultima)}` : ""}</option>
  );

  return (
    <div>
      <div className="page-head"><h1>Evaluaciones</h1></div>
      {pestanas}
      <p className="help">
        El <b>Informe de Rendimiento</b> de un jugador: notas del 1 al 10 por bloque y, si quieres, un
        comentario, escrito o dictado con el micrófono del teclado. Al final escribes sus fortalezas y
        lo que tiene que mejorar, y Claude lo deja bien redactado sin cambiarle el sentido.
        En <b>Alto rendimiento</b> evalúas a los jugadores de tu grupo (el head coach, a los de su
        color); al terminar, el informe pasa a validar (lo validan el <b>head coach</b> de su
        color y <b>dirección</b>) y, si te lo devuelven, te llega un aviso con lo que hay que corregir.
        Si dirección te pide evaluar a un <b>invitado</b>, te sale en el grupo «Invitados»: su informe
        lleva también la física y lo valida el head coach de tu color.
        Con el informe <b>validado</b>, te reúnes con el jugador para comentárselo: pones el día y la hora
        aquí y, cuando la hayas hecho, lo confirmas; entonces se envía a la familia (los invitados no
        pasan por reunión).
        En el <b>grupo amarillo</b> eliges el tipo de informe al abrir la evaluación: con notas o de texto.
      </p>

      <div className="card eval-nueva">
        <label htmlFor="eval-jugador">Nueva evaluación</label>
        <div className="eval-nueva-fila">
          <select id="eval-jugador" value={elegido} onChange={(e) => setElegido(e.target.value)}>
            <option value="">Elige jugador…</option>
            <Grupos grupos={[["Alto rendimiento", resto], ["Competición de tardes", tardes],
              ["Invitados", invitados]]} opcion={opcion} />
          </select>
          <button type="button" className="btn" disabled={!elegido || creando} onClick={empezar}>
            {creando ? "Creando…" : "Empezar"}
          </button>
        </div>
      </div>

      {error && <p className="err">{error}</p>}

      {evaluaciones !== null && <ReunionesPendientes evaluaciones={evaluaciones} onCambio={cambiaReunion} />}

      {evaluaciones === null ? <p className="msg">Cargando…</p> : (
        <>
          {evaluaciones.length > 0 && (
            <div className="inf-filtros eval-filtros">
              <input className="eval-busca" type="search" placeholder="Buscar jugador o entrenador"
                value={busca} onChange={(e) => setBusca(e.target.value)} />
              <div className="tabs-inv">
                {ESTADOS.filter(([k]) => k === "todas" || cuenta[k] > 0 || k === estado).map(([k, t]) => (
                  <button key={k} type="button" className={`chip${estado === k ? " on" : ""}`} onClick={() => setEstado(k)}>
                    {t} · {cuenta[k]}
                  </button>
                ))}
              </div>
            </div>
          )}
          {lista.length === 0
            ? <p className="msg">{evaluaciones.length ? "Ninguna con ese filtro." : "Todavía no hay evaluaciones."}</p>
            : (
              <PorCircuito lista={lista} fila={(e) => (
                <li key={e.id}>
                  <Link href={`/evaluaciones/${e.id}`} className="card">
                    <span className="eval-lista-nombre">{e.jugador_nombre}</span>
                    <span className="eval-lista-meta">
                      {fmtLarga(e.fecha)} · {e.nombre_evaluador}
                    </span>
                    <EstadoEvaluacion e={e} />
                  </Link>
                </li>
              )} />
            )}
        </>
      )}
    </div>
  );
}

/** La parte física (21/10/2026): la hace el preparador físico y también
 *  gestión deportiva, para los jugadores de Competición de tardes y (desde el
 *  17/11/2026) de Alto rendimiento. */
const VISTAS_FISICO = [["jugadores", "Jugadores"], ["hechas", "Evaluaciones hechas"]];

/** Dos vistas (19/11/2026): los jugadores con quién les evalúa (el reparto) y
 *  las evaluaciones físicas ya hechas. */
function Fisico({ pestanas, soloFisico }) {
  const params = useSearchParams();
  const [vista, setVista] = useState(params.get("vista") === "hechas" ? "hechas" : "jugadores");
  return (
    <div>
      <div className="page-head"><h1>{soloFisico ? "Evaluaciones físicas" : "Evaluaciones"}</h1></div>
      {pestanas}
      <div className="tabs-inv eval-pestanas" role="tablist">
        {VISTAS_FISICO.map(([k, t]) => (
          <button key={k} type="button" role="tab" aria-selected={vista === k}
            className={`chip${vista === k ? " on" : ""}`} onClick={() => setVista(k)}>{t}</button>
        ))}
      </div>
      {vista === "jugadores" ? <RepartoFisico /> : <FisicoHechas />}
    </div>
  );
}

function FisicoHechas() {
  const router = useRouter();
  const [evaluaciones, setEvaluaciones] = useState(null);
  const [jugadores, setJugadores] = useState([]);
  const [elegido, setElegido] = useState("");
  const [busca, setBusca] = useState("");
  const [creando, setCreando] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    getEvaluacionesFisicas().then(setEvaluaciones).catch((e) => setError(e.message));
    getJugadoresFisico().then(setJugadores).catch((e) => setError(e.message));
  }, []);

  async function empezar() {
    setCreando(true); setError("");
    try {
      const ev = await crearEvaluacionFisica({ jugador: Number(elegido) });
      router.push(`/evaluaciones/fisica/${ev.id}`);
    } catch (e) {
      if (e.cuerpo?.existente) { router.push(`/evaluaciones/fisica/${e.cuerpo.existente}`); return; }
      setError(e.message); setCreando(false);
    }
  }

  const q = busca.trim().toLowerCase();
  const lista = (evaluaciones || []).filter((e) =>
    !q || e.jugador_nombre.toLowerCase().includes(q) || e.nombre_evaluador.toLowerCase().includes(q));
  const sinEvaluar = jugadores.filter((j) => !j.ultima).length;
  // Desde el 17/11/2026 la física también es de Alto rendimiento: dos grupos en el desplegable.
  const tardes = jugadores.filter((j) => j.solo_informes);
  const invitados = jugadores.filter((j) => j.invitado);
  const resto = jugadores.filter((j) => !j.solo_informes && !j.invitado);
  const opcion = (j) => (
    <option key={j.id} value={j.id}>
      {j.nombre}{j.ultima ? ` · última ${fmtLarga(j.ultima)}` : " · sin evaluar"}
    </option>
  );

  return (
    <>
      <p className="help">
        La parte de <b>preparación física</b> del informe trimestral de cada jugador de Competición de
        tardes y de Alto rendimiento: 11 aspectos del 1 al 10 en tres bloques y tus observaciones. Se
        guarda bloque a bloque, así que puedes dejarla a medias y seguir otro día. En Competición de
        tardes y en Alto rendimiento la física se suma al informe de tenis (en el mismo PDF) y no hace
        falta para validarlo, pero si la empiezas hay que terminarla antes de aprobarlo. Los
        <b> invitados</b> que dirección te pide evaluar salen en su propio grupo: su informe espera a que
        estén tenis y física.
      </p>

      <div className="card eval-nueva">
        <label htmlFor="fis-jugador">Nueva evaluación física</label>
        <div className="eval-nueva-fila">
          <select id="fis-jugador" value={elegido} onChange={(e) => setElegido(e.target.value)}>
            <option value="">Elige jugador…</option>
            <Grupos grupos={[["Alto rendimiento", resto], ["Competición de tardes", tardes],
              ["Invitados", invitados]]} opcion={opcion} />
          </select>
          <button type="button" className="btn" disabled={!elegido || creando} onClick={empezar}>
            {creando ? "Creando…" : "Empezar"}
          </button>
        </div>
        {jugadores.length > 0 && (
          <p className="eval-nota">{jugadores.length} jugadores · {sinEvaluar} todavía sin evaluar.</p>
        )}
      </div>

      {error && <p className="err">{error}</p>}

      {evaluaciones === null ? <p className="msg">Cargando…</p> : (
        <>
          {evaluaciones.length > 0 && (
            <input className="eval-busca" type="search" placeholder="Buscar jugador"
              value={busca} onChange={(e) => setBusca(e.target.value)} />
          )}
          {lista.length === 0 ? <p className="msg">Todavía no hay evaluaciones físicas.</p> : (
            <PorCircuito lista={lista} fila={(e) => (
              <li key={e.id}>
                <Link href={`/evaluaciones/fisica/${e.id}`} className="card">
                  <span className="eval-lista-nombre">{e.jugador_nombre}</span>
                  <span className="eval-lista-meta">{fmtLarga(e.fecha)} · {e.nombre_evaluador}</span>
                  {e.estado === "BORRADOR"
                    ? <span className="pill pend">A medias{e.formato === "TEXTO" ? "" : ` · ${e.puntuados}/11`}</span>
                    : <span className="pill ok">Terminada</span>}
                </Link>
              </li>
            )} />
          )}
        </>
      )}
    </>
  );
}

const PESTANAS = [["tenis", "Tenis"], ["fisico", "Físico"]];

function Evaluaciones() {
  const params = useSearchParams();
  const [user, setUser] = useState(getUser());
  // Lo guardado al entrar puede ser de antes de este permiso: se pide otra vez.
  useEffect(() => { refrescarUsuario().then(setUser).catch(() => {}); }, []);
  const verTenis = !user?.is_preparador;
  const verFisico = !!user?.evalua_fisico;
  const [vista, setVista] = useState(params.get("tipo") === "fisico" ? "fisico" : "tenis");

  if (!verTenis) return <Fisico soloFisico />;
  if (!verFisico) return <Tenis />;
  const pestanas = (
    <div className="tabs-inv eval-pestanas" role="tablist">
      {PESTANAS.map(([k, t]) => (
        <button key={k} type="button" role="tab" aria-selected={vista === k}
          className={`chip${vista === k ? " on" : ""}`} onClick={() => setVista(k)}>{t}</button>
      ))}
    </div>
  );
  return vista === "fisico" ? <Fisico pestanas={pestanas} /> : <Tenis pestanas={pestanas} />;
}

export default function EvaluacionesPage() {
  return <Suspense fallback={<p className="msg">Cargando…</p>}><Evaluaciones /></Suspense>;
}
