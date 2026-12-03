"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { asignarFisico, asignarInforme, getInformes, getPanelInformes } from "../../../lib/api";
import InvitadosInformes from "../../../components/InvitadosInformes";
import { ESTADO_INFORME, abrirParte, textoCiclo, textoParte } from "../../../lib/informes";
import { estadoReunion } from "../../../components/ReunionInforme";
import { fmtLarga } from "../../../lib/torneos";

/** Filtros del panel: «Asignados a mí» para quien evalúa (tenis o física) y «Sin entrenador» /
 * «Sin preparador» para quien reparte cada parte. («Mis jugadores» quedó solo para la columna de
 * Grupos, 10/11/2026.) */
function filtros(panel) {
  return [
    ...(panel.evalua_tenis || panel.evalua_fisico ? [["mios", "Asignados a mí"]] : []),
    ["todos", "Todos"],
    ...(panel.puede_asignar ? [["sin", "Sin entrenador"]] : []),
    ...(panel.puede_asignar_fisico ? [["sinfis", "Sin preparador"]] : []),
    ["toca", "Les toca"],
    ["marcha", "En marcha"],
    ["devueltos", "Devueltos"],
  ];
}

function pasa(j, filtro, yo) {
  if (filtro === "mios") return j.evaluador?.id === yo || j.preparador?.id === yo;
  if (filtro === "sin") return !j.evaluador;
  if (filtro === "sinfis") return !j.preparador;
  if (filtro === "toca") return !j.informe && ["primera", "pronto", "vencido"].includes(j.ciclo.estado);
  if (filtro === "marcha") return !!j.informe;
  if (filtro === "devueltos") return j.informe?.estado === "DEVUELTO";
  return true;
}

function Parte({ j, parte, titulo, puede }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const inf = j.informe;
  const p = inf?.[parte === "tenis" ? "tenis" : "fisica"];
  const [texto, pill] = textoParte(p, inf?.devuelto_partes.includes(parte));
  return (
    <span className="inf-parte">
      <span className="inf-parte-nombre">{titulo}</span>
      <span className={`pill ${pill}`}>{texto}</span>
      {puede && (
        <button type="button" className="btn ghost sm"
          onClick={() => abrirParte(router, j.id, parte, p?.id).catch((e) => setError(e.message))}>
          {p ? "Abrir" : "Evaluar"}
        </button>
      )}
      {error && <span className="err">{error}</span>}
    </span>
  );
}

/** Quién hace cada parte: el entrenador del tenis (lo elige quien coordina tardes) y, desde el
 * 19/11/2026, el preparador de la física (lo elige quien coordina la preparación física). */
function Evaluador({ etiqueta, actual, opciones, puede, onCambiar }) {
  const [error, setError] = useState("");
  if (!puede) {
    return <span className="inf-asignado">{etiqueta}: <b>{actual?.nombre || "sin asignar"}</b></span>;
  }
  async function cambiar(e) {
    setError("");
    try { await onCambiar(e.target.value ? Number(e.target.value) : null); }
    catch (err) { setError(err.message); }
  }
  const lista = actual && !opciones.some((u) => u.id === actual.id) ? [...opciones, actual] : opciones;
  return (
    <label className="inf-asignado">
      {etiqueta}:
      <select value={actual?.id || ""} onChange={cambiar}>
        <option value="">Sin asignar</option>
        {lista.map((u) => <option key={u.id} value={u.id}>{u.nombre}</option>)}
      </select>
      {error && <span className="err">{error}</span>}
    </label>
  );
}

function Jugadores({ panel, onPanel }) {
  const opciones = filtros(panel);
  const cuenta = Object.fromEntries(opciones.map(([k]) => [k, panel.jugadores.filter((j) => pasa(j, k, panel.yo)).length]));
  const [busca, setBusca] = useState("");
  // Se abre en «Asignados a mí» si tiene; quien reparte, en los que faltan por repartir.
  const [filtro, setFiltro] = useState(() => (cuenta.mios ? "mios" : cuenta.sin ? "sin" : cuenta.sinfis ? "sinfis" : "todos"));
  const q = busca.trim().toLowerCase();
  const lista = panel.jugadores.filter((j) => pasa(j, filtro, panel.yo) && (!q || j.nombre.toLowerCase().includes(q)));

  return (
    <>
      <div className="inf-filtros">
        <input className="eval-busca" type="search" placeholder="Buscar jugador"
          value={busca} onChange={(e) => setBusca(e.target.value)} />
        <div className="tabs-inv">
          {opciones.map(([k, t]) => (
            <button key={k} type="button" className={`chip${filtro === k ? " on" : ""}`} onClick={() => setFiltro(k)}>
              {t} · {cuenta[k]}
            </button>
          ))}
        </div>
      </div>
      {lista.length === 0 ? <p className="msg">Nadie con ese filtro.</p> : (
        <ul className="inf-lista">
          {lista.map((j) => {
            const [ciclo, pillCiclo] = textoCiclo(j.ciclo);
            const est = j.informe && ESTADO_INFORME[j.informe.estado];
            return (
              <li key={j.id} className="card inf-fila">
                <div className="inf-fila-cab">
                  <span className="eval-lista-nombre">{j.nombre}</span>
                  {j.edad != null && <span className="eval-lista-meta">{j.edad} años</span>}
                  {!j.foto && <span className="pill gris" title="Sin foto para el informe">sin foto</span>}
                  <span className={`pill ${pillCiclo}`}>{ciclo}</span>
                </div>
                <div className="inf-fila-partes">
                  <Evaluador etiqueta="Entrenador" actual={j.evaluador} opciones={panel.evaluadores}
                    puede={panel.puede_asignar} onCambiar={async (id) => onPanel(await asignarInforme([j.id], id))} />
                  <Evaluador etiqueta="Preparador" actual={j.preparador} opciones={panel.preparadores || []}
                    puede={panel.puede_asignar_fisico} onCambiar={async (id) => {
                      await asignarFisico([j.id], id);
                      onPanel(await getPanelInformes());
                    }} />
                </div>
                <div className="inf-fila-partes">
                  <Parte j={j} parte="tenis" titulo="Tenis" puede={panel.evalua_tenis} />
                  <Parte j={j} parte="fisico" titulo="Físico" puede={panel.evalua_fisico} />
                </div>
                <div className="inf-fila-pie">
                  {j.informe ? (
                    <>
                      <span className={`pill ${est[1]}`}>{est[0]}</span>
                      <Link href={`/informes/${j.informe.id}`} className="btn sm">Ver informe</Link>
                    </>
                  ) : <span className="eval-nota">Sin informe en marcha.</span>}
                  {j.ultimo && (
                    <Link href={`/informes/${j.ultimo.id}`} className="inf-ultimo">
                      Último validado: {fmtLarga(j.ultimo.fecha)}
                    </Link>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

function PorValidar({ informes }) {
  if (informes.length === 0) return <p className="msg">No hay informes pendientes de validar.</p>;
  return (
    <ul className="eval-lista">
      {informes.map((i) => (
        <li key={i.id}>
          <Link href={`/informes/${i.id}`} className="card">
            <span className="eval-lista-nombre">{i.jugador_nombre}</span>
            <span className="eval-lista-meta">
              {i.circuito === "invitado" ? "Invitado · " : ""}
              {i.fisica_opcional
                ? `${i.circuito === "alto_rendimiento" ? "Alto rendimiento · " : ""}Tenis: ${i.tenis?.evaluador || "—"}${i.fisica ? ` · Físico: ${i.fisica.evaluador || "—"}${i.fisica.estado === "TERMINADA" ? "" : " (a medias)"}` : " · sin física"}`
                : `Tenis: ${i.tenis?.evaluador || "—"} · Físico: ${i.fisica?.evaluador || "—"}`}
              {i.version > 1 && ` · corregido (v${i.version})`}
            </span>
            <span className="pill pend">Desde {fmtLarga(i.actualizado.slice(0, 10))}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Los aprobados que aún no han salido hacia la familia (24/11/2026), para quien los envía:
 * antes se quedaban en «Validados» sin que nadie lo supiera. Desde el 02/12/2026, primero
 * los que ya tienen hecha la reunión con el jugador; los demás, con cómo va la reunión. */
function PorEnviar({ informes }) {
  if (informes.length === 0) return <p className="msg">No hay informes aprobados esperando a enviarse.</p>;
  const ordenados = [...informes].sort((a, b) => Number(a.falta_reunion) - Number(b.falta_reunion));
  return (
    <ul className="eval-lista">
      {ordenados.map((i) => (
        <li key={i.id}>
          <Link href={`/informes/${i.id}`} className="card">
            <span className="eval-lista-nombre">{i.jugador_nombre}</span>
            <span className="eval-lista-meta">
              {{ alto_rendimiento: "Alto rendimiento", invitado: "Invitado" }[i.circuito] || "Competición de tardes"}
              {i.validado_por_nombre && ` · aprobado por ${i.validado_por_nombre}`}
              {i.destinatarios.length === 0 && " · falta el correo de la familia"}
              {i.falta_reunion && i.reunion?.entrenador && ` · se reúne ${i.reunion.entrenador}`}
            </span>
            {i.falta_reunion && !i.envio_programado && (
              <span className={`pill ${estadoReunion(i.reunion)[1]}`}>{estadoReunion(i.reunion)[0]}</span>
            )}
            {i.envio_programado
              ? <span className="pill ok">Sale el {fmtLarga(i.envio_programado.slice(0, 10))} a las 8:30</span>
              : !i.falta_reunion && <span className="pill pend">Desde {fmtLarga((i.validado_en || i.actualizado).slice(0, 10))}</span>}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Informes() {
  const params = useSearchParams();
  const [panel, setPanel] = useState(null);
  const [pendientes, setPendientes] = useState([]);
  const [porEnviar, setPorEnviar] = useState([]);
  const [vista, setVista] = useState(["validar", "enviar", "invitados"].includes(params.get("vista")) ? params.get("vista") : "jugadores");
  const [error, setError] = useState("");

  useEffect(() => {
    getPanelInformes().then((p) => {
      setPanel(p);
      if (p.puede_validar) {
        getInformes({ estado: "PENDIENTE" }).then((l) => setPendientes(l.filter((i) => i.puede_validar))).catch(() => {});
      }
      if (p.puede_enviar) {
        getInformes({ estado: "VALIDADO" }).then((l) => setPorEnviar(l.filter((i) => !i.enviado_en && i.puede_enviar))).catch(() => {});
      }
    }).catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="err">{error}</p>;
  if (!panel) return <p className="msg">Cargando…</p>;

  // El head coach (12/11/2026) solo entra a validar los de Alto rendimiento de
  // su color y, desde el 25/11/2026, a enviarlos a la familia.
  if (!panel.ve_tardes) {
    const enviar = vista === "enviar" && panel.puede_enviar;
    return (
      <div>
        <div className="page-head"><h1>Informes</h1></div>
        <p className="help">
          Los informes de <b>Alto rendimiento</b> de tu color y los de los <b>invitados</b> que evalúa un
          entrenador tuyo (o tú). En «Por validar», los que esperan tu visto
          bueno: ábrelos, revisa el PDF y apruébalos o devuélvelos al entrenador con una nota. Una vez
          aprobado, el entrenador se reúne con el jugador para comentárselo y lo confirma; entonces lo
          envías a la familia desde «Por enviar», ahora o mañana a las 8:30 (si hace falta, puedes enviarlo
          sin esperar a la reunión). Los de invitados no pasan por reunión. Dirección también puede
          validarlos y enviarlos.
        </p>
        {panel.puede_enviar && (
          <div className="tabs-inv" role="tablist">
            <button type="button" role="tab" aria-selected={!enviar}
              className={`chip${!enviar ? " on" : ""}`} onClick={() => setVista("validar")}>
              Por validar{pendientes.length > 0 && <span className="nav-badge">{pendientes.length}</span>}
            </button>
            <button type="button" role="tab" aria-selected={enviar}
              className={`chip${enviar ? " on" : ""}`} onClick={() => setVista("enviar")}>
              Por enviar{porEnviar.length > 0 && <span className="nav-badge">{porEnviar.length}</span>}
            </button>
          </div>
        )}
        {enviar ? <PorEnviar informes={porEnviar} /> : <PorValidar informes={pendientes} />}
      </div>
    );
  }

  return (
    <div>
      <div className="page-head"><h1>Informes</h1></div>
      <p className="help">
        El informe trimestral de cada jugador de <b>Competición de tardes</b>: la evaluación de tenis y la
        de preparación física van en un solo PDF. Quien coordina asigna a cada jugador el entrenador que
        hace su parte de tenis, y quien coordina la preparación física, el preparador de la parte física
        (también en Evaluaciones físicas). Cuando el tenis está terminado, se avisa a quien coordina y pasa
        a validar; la física es opcional: si el preparador la hace, va en el mismo PDF (si la empieza, hay que
        terminarla antes de aprobarlo). Para validar, quien tiene la función «Valida informes» lo aprueba (y lo envía a la familia) o lo
        devuelve con una nota. Los de <b>Alto rendimiento</b> (el tenis lo hace el entrenador de su
        grupo; la preparación física se suma si el preparador la hace) los validan y los envían <b>dirección</b> y el <b>head coach</b> de
        su color, también aquí en «Por validar». Una vez validado, el entrenador que hizo el tenis se
        reúne con el jugador para comentárselo y lo confirma; después se envía a la familia desde «Por
        enviar» (dirección y el head coach pueden enviarlo antes). El siguiente toca a los 90 días de validarlo.
      </p>
      {(panel.puede_validar || panel.puede_enviar || panel.ve_invitados) && (
        <div className="tabs-inv" role="tablist">
          <button type="button" role="tab" aria-selected={vista === "jugadores"}
            className={`chip${vista === "jugadores" ? " on" : ""}`} onClick={() => setVista("jugadores")}>Jugadores</button>
          {panel.puede_validar && (
            <button type="button" role="tab" aria-selected={vista === "validar"}
              className={`chip${vista === "validar" ? " on" : ""}`} onClick={() => setVista("validar")}>
              Por validar{pendientes.length > 0 && <span className="nav-badge">{pendientes.length}</span>}
            </button>
          )}
          {panel.puede_enviar && (
            <button type="button" role="tab" aria-selected={vista === "enviar"}
              className={`chip${vista === "enviar" ? " on" : ""}`} onClick={() => setVista("enviar")}>
              Por enviar{porEnviar.length > 0 && <span className="nav-badge">{porEnviar.length}</span>}
            </button>
          )}
          {panel.ve_invitados && (
            <button type="button" role="tab" aria-selected={vista === "invitados"}
              className={`chip${vista === "invitados" ? " on" : ""}`} onClick={() => setVista("invitados")}>
              Invitados
            </button>
          )}
        </div>
      )}
      {vista === "validar" && panel.puede_validar ? <PorValidar informes={pendientes} />
        : vista === "enviar" && panel.puede_enviar ? <PorEnviar informes={porEnviar} />
          : vista === "invitados" && panel.ve_invitados ? <InvitadosInformes jugadorInicial={params.get("jugador")} />
            : <Jugadores panel={panel} onPanel={setPanel} />}
    </div>
  );
}

export default function InformesPage() {
  return <Suspense fallback={<p className="msg">Cargando…</p>}><Informes /></Suspense>;
}
