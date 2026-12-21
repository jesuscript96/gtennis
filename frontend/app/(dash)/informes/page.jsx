"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { asignarFisico, asignarInforme, getInformes, getPanelInformes } from "../../../lib/api";
import InvitadosInformes from "../../../components/InvitadosInformes";
import { correoDe } from "../../../lib/envios";
import { ESTADO_INFORME, abrirParte, textoCiclo, textoParte } from "../../../lib/informes";
import { estadoReunion } from "../../../components/ReunionInforme";
import { fmtLarga } from "../../../lib/torneos";

/** Filtros del panel: «Asignados a mí» para quien evalúa (tenis o física) y «Sin entrenador» /
 * «Sin preparador» para quien reparte cada parte. («Mis jugadores» es la columna de Grupos,
 * 10/11/2026: en Alto rendimiento, los que gestiona.) «Por hacer» (antes «Les toca», 10/12/2026):
 * sin informe en marcha y ya le toca, el primero o el siguiente. */
function filtros(panel, ar, jugadores) {
  const mios = ar ? jugadores.some((j) => pasa(j, "mios", panel.yo)) : panel.evalua_tenis || panel.evalua_fisico;
  return [
    ...(mios ? [["mios", ar ? "Mis jugadores" : "Asignados a mí"]] : []),
    ["todos", "Todos"],
    ...(!ar && panel.puede_asignar ? [["sin", "Sin entrenador"]] : []),
    ...(panel.puede_asignar_fisico ? [["sinfis", "Sin preparador"]] : []),
    ["porhacer", "Por hacer"],
    ["marcha", "En marcha"],
    ["devueltos", "Devueltos"],
  ];
}

const porHacer = (j) => !j.informe && ["primera", "pronto", "vencido"].includes(j.ciclo.estado);

function pasa(j, filtro, yo) {
  if (filtro === "mios") return j.evaluador?.id === yo || !!j.evaluador?.ids?.includes(yo) || j.preparador?.id === yo;
  if (filtro === "sin") return !j.evaluador;
  if (filtro === "sinfis") return !j.preparador && !j.externo;
  if (filtro === "porhacer") return porHacer(j);
  if (filtro === "marcha") return !!j.informe;
  if (filtro === "devueltos") return j.informe?.estado === "DEVUELTO";
  return true;
}

function Parte({ j, parte, titulo, puede }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const inf = j.informe;
  const p = inf?.[parte === "tenis" ? "tenis" : "fisica"];
  // Hace la física por su cuenta (18/12/2026): no está pendiente de nadie.
  const externo = parte === "fisico" && j.externo && !p;
  const [texto, pill] = externo ? ["Externo", "gris"] : textoParte(p, inf?.devuelto_partes.includes(parte));
  return (
    <span className="inf-parte">
      <span className="inf-parte-nombre">{titulo}</span>
      <span className={`pill ${pill}`}>{texto}</span>
      {puede && !externo && (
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
 * 19/11/2026, el preparador de la física (lo elige quien coordina la preparación física).
 * `externo` (solo en la física, 18/12/2026): true si la hace por su cuenta. */
function Evaluador({ etiqueta, actual, opciones, puede, onCambiar, externo }) {
  const [error, setError] = useState("");
  if (!puede) {
    return <span className="inf-asignado">{etiqueta}: <b>{externo ? "externo" : actual?.nombre || "sin asignar"}</b></span>;
  }
  async function cambiar(e) {
    setError("");
    const v = e.target.value;
    try { await onCambiar(v === "externo" ? v : v ? Number(v) : null); }
    catch (err) { setError(err.message); }
  }
  const lista = actual && !opciones.some((u) => u.id === actual.id) ? [...opciones, actual] : opciones;
  return (
    <label className="inf-asignado">
      {etiqueta}:
      <select value={externo ? "externo" : actual?.id || ""} onChange={cambiar}>
        <option value="">Sin asignar</option>
        {lista.map((u) => <option key={u.id} value={u.id}>{u.nombre}</option>)}
        {externo !== undefined && <option value="externo">Externo (la hace por su cuenta)</option>}
      </select>
      {error && <span className="err">{error}</span>}
    </label>
  );
}

/** Los jugadores de un circuito con su informe: los de Competición de tardes y, desde el
 * 10/12/2026, los de Alto rendimiento (dirección, todos; el head coach, los de su color). */
function Jugadores({ panel, onPanel, circuito }) {
  const ar = circuito === "alto_rendimiento";
  const jugadores = (ar ? panel.jugadores_ar : panel.jugadores) || [];
  const opciones = filtros(panel, ar, jugadores);
  const cuenta = Object.fromEntries(opciones.map(([k]) => [k, jugadores.filter((j) => pasa(j, k, panel.yo)).length]));
  const [busca, setBusca] = useState("");
  // Tardes: se abre en «Asignados a mí» si tiene; quien reparte, en los que faltan por repartir.
  // Alto rendimiento: en los que tienen el informe por hacer.
  const [filtro, setFiltro] = useState(() => (ar ? (cuenta.porhacer ? "porhacer" : "todos")
    : cuenta.mios ? "mios" : cuenta.sin ? "sin" : cuenta.sinfis ? "sinfis" : "todos"));
  const q = busca.trim().toLowerCase();
  const lista = jugadores.filter((j) => pasa(j, filtro, panel.yo) && (!q || j.nombre.toLowerCase().includes(q)));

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
                    puede={!ar && panel.puede_asignar} onCambiar={async (id) => onPanel(await asignarInforme([j.id], id))} />
                  <Evaluador etiqueta="Preparador" actual={j.preparador} externo={!!j.externo}
                    opciones={(ar ? panel.preparadores_ar : panel.preparadores) || []}
                    puede={panel.puede_asignar_fisico} onCambiar={async (id) => {
                      await asignarFisico([j.id], id);
                      onPanel(await getPanelInformes());
                    }} />
                </div>
                <div className="inf-fila-partes">
                  <Parte j={j} parte="tenis" titulo="Tenis" puede={ar ? j.puede_tenis : panel.evalua_tenis} />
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

// Alto rendimiento y después Competición de tardes en todas partes
// (10/12/2026, Sergio: «me vuelvo loco para encontrar los informes para
// validar»). Primero el circuito y, dentro, por validar, por enviar y validados.
const CIRCUITOS = [
  ["alto_rendimiento", "Alto rendimiento"],
  ["tardes", "Competición de tardes"],
  ["invitado", "Invitados"],
];

const AYUDA = {
  alto_rendimiento: (
    <>
      El tenis lo hace el entrenador de su grupo y, si el preparador la hace, la física va en el mismo PDF.
      Los validan <b>dirección</b> y el <b>head coach</b> de su color. Una vez validado, el entrenador se
      reúne con el jugador y lo confirma; entonces se envía a la familia desde «Por enviar» (dirección y el
      head coach pueden enviarlo antes). En «Jugadores › Por hacer», a quién le falta el informe.
    </>
  ),
  tardes: (
    <>
      El informe trimestral: quien coordina asigna el entrenador del tenis y quien coordina la física, el
      preparador (en «Jugadores»). La física es opcional, pero si se empieza hay que terminarla antes de
      aprobarlo. Lo valida quien tiene la función «Valida informes»; después, la reunión con el jugador y el
      envío a la familia, por correo o por WhatsApp (lo envían quien coordina tardes, dirección y Administración). El siguiente toca a los 90 días de validarlo. En «Jugadores › Por hacer», a quién
      le falta el informe.
    </>
  ),
  invitado: (
    <>
      Dirección elige quién evalúa a cada invitado (tenis y física). Los validan dirección y el head coach del
      entrenador que lo evalúa, y no pasan por reunión: aprobado, se envía a la familia.
    </>
  ),
};

const desde = (fecha) => fmtLarga(fecha.slice(0, 10));
const busca = (lista, q) => (q ? lista.filter((i) => i.jugador_nombre.toLowerCase().includes(q)) : lista);

function Vacio({ q, children }) {
  return <p className="msg">{q ? "Nadie con ese nombre aquí." : children}</p>;
}

function PorValidar({ informes, q }) {
  const lista = busca(informes, q);
  if (lista.length === 0) return <Vacio q={q}>No hay informes pendientes de validar.</Vacio>;
  return (
    <ul className="eval-lista">
      {lista.map((i) => (
        <li key={i.id}>
          <Link href={`/informes/${i.id}`} className="card">
            <span className="eval-lista-nombre">{i.jugador_nombre}</span>
            <span className="eval-lista-meta">
              {i.fisica_opcional
                ? `Tenis: ${i.tenis?.evaluador || "—"}${i.fisica ? ` · Físico: ${i.fisica.evaluador || "—"}${i.fisica.estado === "TERMINADA" ? "" : " (a medias)"}` : " · sin física"}`
                : `Tenis: ${i.tenis?.evaluador || "—"} · Físico: ${i.fisica?.evaluador || "—"}`}
              {i.version > 1 && ` · corregido (v${i.version})`}
            </span>
            <span className="pill pend">Desde {desde(i.actualizado)}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Los aprobados que aún no han salido hacia la familia (24/11/2026), para quien los envía:
 * antes se quedaban en «Validados» sin que nadie lo supiera. Desde el 02/12/2026, primero
 * los que ya tienen hecha la reunión con el jugador; los demás, con cómo va la reunión. */
function PorEnviar({ informes, q }) {
  const lista = busca(informes, q);
  if (lista.length === 0) return <Vacio q={q}>No hay informes aprobados esperando a enviarse.</Vacio>;
  const ordenados = [...lista].sort((a, b) => Number(a.falta_reunion) - Number(b.falta_reunion));
  return (
    <ul className="eval-lista">
      {ordenados.map((i) => (
        <li key={i.id}>
          <Link href={`/informes/${i.id}`} className="card">
            <span className="eval-lista-nombre">{i.jugador_nombre}</span>
            <span className="eval-lista-meta">
              {i.validado_por_nombre ? `Aprobado por ${i.validado_por_nombre}` : "Aprobado"}
              {(i.para_familia || i.destinatarios).length === 0 && (i.whatsapp?.no_sale === ""
                ? " · sin correo: por WhatsApp" : ` · falta el ${correoDe(i.informes_a)}`)}
              {i.falta_reunion && i.reunion?.entrenador && ` · se reúne ${i.reunion.entrenador}`}
            </span>
            {i.falta_reunion && !i.envio_programado && (
              <span className={`pill ${estadoReunion(i.reunion)[1]}`}>{estadoReunion(i.reunion)[0]}</span>
            )}
            {i.envio_programado
              ? <span className="pill ok">Sale el {desde(i.envio_programado)} a las 8:30</span>
              : !i.falta_reunion && <span className="pill pend">Desde {desde(i.validado_en || i.actualizado)}</span>}
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Todos los validados (10/12/2026), con dónde está su PDF y si ya ha salido hacia la familia. */
function Validados({ informes, q, carpeta, drive }) {
  const lista = busca(informes, q);
  return (
    <>
      {carpeta && (
        <div className="inf-donde">
          <b>¿Dónde se guardan?</b> Al validarlo, el PDF pasa a la carpeta <b>«Validados»</b> del Drive del
          club{drive?.cuenta ? <> (en «Mi unidad» de {drive.cuenta})</> : null}:
          <span className="inf-ruta">{carpeta.validados}</span>
          Mientras espera, está en <span className="inf-ruta en-linea">«{carpeta.pendientes.split(" › ").pop()}»</span>
          de la misma carpeta. Además se envía por correo a la familia (desde «Por enviar»). Aquí tienes todos los
          validados, cada uno con su PDF.
          {drive && !drive.activo && <span className="muted"> (Drive no está conectado en este servidor.)</span>}
        </div>
      )}
      {lista.length === 0 ? <Vacio q={q}>Todavía no hay informes validados.</Vacio> : (
        <ul className="inf-validados">
          {lista.map((i) => (
            <li key={i.id} className="card">
              <Link href={`/informes/${i.id}`} className="eval-lista-nombre">{i.jugador_nombre}</Link>
              <span className="eval-lista-meta">
                Validado el {desde(i.validado_en || i.actualizado)}
                {i.validado_por_nombre && ` por ${i.validado_por_nombre}`}
              </span>
              {i.enviado_en
                ? <span className="pill ok">Enviado{i.enviado_canal === "WHATSAPP" ? " por WhatsApp" : ""} el {desde(i.enviado_en)}</span>
                : i.envio_programado
                  ? <span className="pill ok">Sale el {desde(i.envio_programado)}</span>
                  : <span className="pill pend">Sin enviar</span>}
              {i.drive_url
                ? <a className="btn ghost sm" href={i.drive_url} target="_blank" rel="noreferrer">PDF en Drive</a>
                : <Link className="btn ghost sm" href={`/informes/${i.id}`}>Ver</Link>}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function vistasDe(c, panel) {
  return [
    ...(panel.puede_validar ? [["validar", "Por validar"]] : []),
    ...(panel.puede_enviar ? [["enviar", "Por enviar"]] : []),
    ["validados", "Validados"],
    ...((c === "tardes" && panel.ve_tardes) || (c === "alto_rendimiento" && panel.ve_alto_rendimiento)
      ? [["jugadores", "Jugadores"]] : []),
    ...(c === "invitado" && panel.ve_invitados ? [["asignar", "Quién los evalúa"]] : []),
  ];
}

function Informes() {
  const params = useSearchParams();
  const router = useRouter();
  const [panel, setPanel] = useState(null);
  const [pendientes, setPendientes] = useState([]);
  const [validados, setValidados] = useState([]);
  const [eleccion, setEleccion] = useState({ circuito: params.get("circuito"), vista: params.get("vista") });
  const [q, setQ] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    getPanelInformes().then((p) => {
      setPanel(p);
      if (p.puede_validar) {
        getInformes({ estado: "PENDIENTE" }).then((l) => setPendientes(
          l.filter((i) => i.puede_validar).sort((a, b) => a.actualizado.localeCompare(b.actualizado)),
        )).catch(() => {});
      }
      getInformes({ estado: "VALIDADO" }).then((l) => setValidados(
        l.sort((a, b) => (b.validado_en || b.actualizado).localeCompare(a.validado_en || a.actualizado)),
      )).catch(() => {});
    }).catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="err">{error}</p>;
  if (!panel) return <p className="msg">Cargando…</p>;

  const porEnviar = panel.puede_enviar ? validados.filter((i) => !i.enviado_en && i.puede_enviar) : [];
  const hay = (c) => pendientes.some((i) => i.circuito === c) || validados.some((i) => i.circuito === c);
  const circuitos = CIRCUITOS.filter(([c]) => (
    c === "alto_rendimiento" ? panel.ve_alto_rendimiento || hay(c)
      : c === "tardes" ? panel.ve_tardes
        : panel.ve_invitados || hay(c)));
  const delCircuito = (l, c) => l.filter((i) => i.circuito === c);

  // Enlaces de antes: ?vista=invitados es el reparto de invitados.
  const pedido = eleccion.vista === "invitados" ? { circuito: "invitado", vista: "asignar" } : eleccion;
  const circuito = circuitos.some(([c]) => c === pedido.circuito) ? pedido.circuito
    : (circuitos.find(([c]) => delCircuito(pendientes, c).length) || circuitos[0] || [null])[0];
  if (!circuito) return <p className="msg">No tienes informes que ver.</p>;
  const vistas = vistasDe(circuito, panel);
  const pendC = delCircuito(pendientes, circuito);
  const enviarC = delCircuito(porEnviar, circuito);
  const validadosC = delCircuito(validados, circuito);
  const conJugadores = vistas.some(([v]) => v === "jugadores");
  const vista = vistas.some(([v]) => v === pedido.vista) ? pedido.vista
    : panel.puede_validar && pendC.length ? "validar"
      : conJugadores ? "jugadores"
        : vistas[0][0];

  // Lo elegido queda en la dirección: al volver de un informe se sigue donde se estaba.
  function elegir(c, v) {
    setEleccion({ circuito: c, vista: v });
    const u = new URLSearchParams({ circuito: c, ...(v ? { vista: v } : {}) });
    router.replace(`/informes?${u}`, { scroll: false });
  }
  const jugadoresC = (circuito === "alto_rendimiento" ? panel.jugadores_ar : circuito === "tardes" ? panel.jugadores : []) || [];
  const cuenta = { validar: pendC.length, enviar: enviarC.length, validados: validadosC.length,
    porhacer: jugadoresC.filter(porHacer).length };
  const conBuscador = ["validar", "enviar", "validados"].includes(vista);

  return (
    <div>
      <div className="page-head"><h1>Informes</h1></div>
      {circuitos.length > 1 ? (
        <div className="inf-circuitos" role="tablist" aria-label="Circuito">
          {circuitos.map(([c, t]) => {
            const n = delCircuito(pendientes, c).length;
            return (
              <button key={c} type="button" role="tab" aria-selected={c === circuito}
                className={`inf-circuito${c === circuito ? " on" : ""}`} onClick={() => elegir(c, null)}>
                {t}
                {n > 0 && <span className="nav-badge" title={`${n} por validar`}>{n}</span>}
              </button>
            );
          })}
        </div>
      ) : <h2 className="inf-circuito-titulo">{circuitos[0][1]}</h2>}
      <p className="help">{AYUDA[circuito]}</p>
      <div className="inf-filtros">
        <div className="tabs-inv" role="tablist">
          {vistas.map(([v, t]) => (
            <button key={v} type="button" role="tab" aria-selected={v === vista}
              className={`chip${v === vista ? " on" : ""}`} onClick={() => elegir(circuito, v)}>
              {t}
              {v === "validar" && cuenta.validar > 0 && <span className="nav-badge">{cuenta.validar}</span>}
              {v === "enviar" && cuenta.enviar > 0 && <span className="nav-badge">{cuenta.enviar}</span>}
              {v === "validados" && <span className="inf-cuenta"> · {cuenta.validados}</span>}
              {v === "jugadores" && cuenta.porhacer > 0 && <span className="inf-cuenta"> · {cuenta.porhacer} por hacer</span>}
            </button>
          ))}
        </div>
        {conBuscador && (
          <input className="eval-busca" type="search" placeholder="Buscar jugador"
            value={q} onChange={(e) => setQ(e.target.value)} />
        )}
      </div>
      {vista === "validar" ? <PorValidar informes={pendC} q={q.trim().toLowerCase()} />
        : vista === "enviar" ? <PorEnviar informes={enviarC} q={q.trim().toLowerCase()} />
          : vista === "validados" ? (
            <Validados informes={validadosC} q={q.trim().toLowerCase()}
              carpeta={panel.drive?.rutas?.[circuito]} drive={panel.drive} />
          )
            : vista === "asignar" ? <InvitadosInformes jugadorInicial={params.get("jugador")} />
              : <Jugadores key={circuito} panel={panel} onPanel={setPanel} circuito={circuito} />}
    </div>
  );
}

export default function InformesPage() {
  return <Suspense fallback={<p className="msg">Cargando…</p>}><Informes /></Suspense>;
}
