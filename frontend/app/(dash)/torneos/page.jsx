"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  delParticipante, getPorConfirmar, getTorneos, getTorneosEntrenadores, getTorneosResumen, guardarTorneo, updParticipante,
  validarParticipantes,
} from "../../../lib/api";
import { apuntaATorneos, mandaEnTorneos } from "../../../lib/perms";
import DeshacerTorneos from "../../../components/DeshacerTorneos";
import SeleccionMultiple from "../../../components/SeleccionMultiple";
import {
  CERTEZA_AYUDA, CERTEZA_CLASS, CERTEZA_LABEL, ESTADO_CLASS, MESES, SUPERFICIES, diasHasta, fmtCorta, fmtRango, fmtSemana, hoyISO,
  inicioEfectivo, lunesDe, nombreCategoria, nombreColor, nombreSuperficie, semanasDe, semanasOcupadas, solapa,
} from "../../../lib/torneos";

// El año en curso y el siguiente: en otoño ya se apuntan torneos de enero
// (03/11/2026: el calendario acababa el 31/12 y no salía uno de 2027).
const ANIO = new Date().getFullYear();
const ANIOS = [ANIO, ANIO + 1];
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
function JugadoresCell({ t, sel, setSel, onMover, puedeEditar, destacar }) {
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
      {t.jugadores.map((j) => (
        <span key={j.id} draggable={puedeEditar}
          className={`jug-chip${destacar && j.color === destacar ? " de-grupo" : ""}${j.certeza === "VALIDADO_COACH" ? " falta-dir" : j.certeza !== "CONFIRMADO" ? " dudoso" : ""}${j.de_baja ? " baja" : ""}${sel?.id === j.id ? " sel" : ""}${puedeEditar ? " movible" : ""}`}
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
        </span>
      ))}
      {!t.jugadores.length && <span className="muted">{esDestino ? "soltar aquí" : "—"}</span>}
    </div>
  );
}

// Lo que falta por validar (25/11/2026): primero lo que espera al head coach
// (lo apuntado por los entrenadores), luego lo que el head coach ya validó y
// espera a dirección. Cada uno valida lo suyo, de uno en uno o todo a la vez;
// para reasignar, se arrastra el jugador a otro torneo en el calendario.
function PorValidar({ filas, puedeEditar, onAccion }) {
  const [verDireccion, setVerDireccion] = useState(false);
  if (!filas?.length) return null;
  const mias = filas.filter((p) => p.puede_validar);
  const deHC = filas.filter((p) => p.espera === "head_coach" && !p.puede_validar);
  const deDir = filas.filter((p) => p.espera === "direccion" && !p.puede_validar);
  const fila = (p) => (
    <li key={p.id}>
      <b>{p.jugador ? <Link href={`/torneos/jugadores/${p.jugador}`}>{p.nombre}</Link> : p.nombre}</b>
      <Link href={`/torneos/${p.torneo_detalle.id}`}>{p.torneo_detalle.nombre}</Link>
      <span className={`pill ${CERTEZA_CLASS[p.certeza]}`} title={CERTEZA_AYUDA[p.certeza]}>{CERTEZA_LABEL[p.certeza]}</span>
      <span className="muted">
        {fmtRango(p.torneo_detalle.qualy_inicio || p.torneo_detalle.fecha_inicio, p.torneo_detalle.fecha_fin)}
        {p.torneo_detalle.cierre_inscripcion && ` · cierra el ${fmtCorta(p.torneo_detalle.cierre_inscripcion)}`}
        {p.apuntado_por_nombre && ` · apuntado por ${p.apuntado_por_mi ? "ti" : p.apuntado_por_nombre}`}
        {p.validado_coach_por_nombre && p.espera === "direccion" && ` · validado por ${p.validado_coach_por_nombre}`}
        {p.detalle && ` · «${p.detalle}»`}
      </span>
      <span className="row-actions">
        {p.puede_validar && (
          <button type="button" className="btn sm ghost" onClick={() => onAccion(() => validarParticipantes([p.id]))}>Validar</button>
        )}
        {(puedeEditar || (p.apuntado_por_mi && p.certeza === "PENDIENTE")) && (
          <button type="button" className="btn sm danger" onClick={() => onAccion(() => delParticipante(p.id))}>Quitar</button>
        )}
      </span>
    </li>
  );
  if (!puedeEditar) {
    return (
      <div className="card cierres-card por-confirmar">
        <div className="cierres-head">Lo que has apuntado y falta validar</div>
        <ul className="cierres-lista">{filas.map(fila)}</ul>
      </div>
    );
  }
  return (
    <div className="card cierres-card por-confirmar">
      <div className="por-validar-cab">
        <div className="cierres-head">Por validar · {mias.length ? `te toca${mias.length > 1 ? "n" : ""} ${mias.length}` : "nada tuyo"}</div>
        {mias.length > 1 && (
          <button type="button" className="btn sm" onClick={() => onAccion(() => validarParticipantes(mias.map((p) => p.id)))}>
            Validar los {mias.length}
          </button>
        )}
      </div>
      <p className="muted por-validar-ayuda">
        El entrenador apunta, su head coach valida (o lo arrastra a otro torneo) y dirección da el visto bueno final.
      </p>
      {mias.length > 0 && <ul className="cierres-lista">{mias.map(fila)}</ul>}
      {deHC.length > 0 && (
        <>
          <div className="cierres-head por-validar-sub">Esperan a su head coach ({deHC.length})</div>
          <ul className="cierres-lista">{deHC.map(fila)}</ul>
        </>
      )}
      {deDir.length > 0 && (
        <>
          <button type="button" className="link-mas por-validar-sub" onClick={() => setVerDireccion((v) => !v)}>
            {verDireccion ? "Ocultar" : "Ver"} los que ya has validado y esperan a dirección ({deDir.length})
          </button>
          {verDireccion && <ul className="cierres-lista">{deDir.map(fila)}</ul>}
        </>
      )}
    </div>
  );
}

export default function TorneosPage() {
  const hoy = hoyISO();
  const [items, setItems] = useState(null);
  const [resumen, setResumen] = useState(null);
  const [entrenadores, setEntrenadores] = useState([]);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  // Grupo de color destacado (04/12/2026): sus torneos salen en su color y los
  // primeros de cada semana. Por defecto, el de quien mira; dirección, ninguno.
  const [destacar, setDestacar] = useState(null);
  // Varios circuitos a la vez (26/11/2026); vacío = todos.
  const [circuitos, setCircuitos] = useState([]);
  const [mes, setMes] = useState("prox");
  const [soloConJug, setSoloConJug] = useState(false);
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
  const [pendientes, setPendientes] = useState([]);

  const rango = useMemo(() => {
    // «Desde hoy» no tiene final; «todo-2027» es el año entero; «2027-01», un mes.
    if (mes === "prox") return { desde: hoy, hasta: "" };
    if (mes.startsWith("todo-")) { const a = mes.slice(5); return { desde: `${a}-01-01`, hasta: `${a}-12-31` }; }
    const [a, m] = mes.split("-").map(Number);
    return { desde: `${a}-${String(m).padStart(2, "0")}-01`, hasta: `${a}-${String(m).padStart(2, "0")}-${new Date(a, m, 0).getDate()}` };
  }, [mes, hoy]);

  const cargar = useCallback(() => getTorneos({ q, circuito: circuitos, ...rango, con_jugadores: soloConJug ? 1 : "" })
    .then(setItems).catch((e) => setError(e.message)), [q, circuitos, rango, soloConJug]);

  const cargarResumen = useCallback(() => getTorneosResumen().then((r) => {
    setResumen(r);
    setDestacar((d) => (d === null ? r.mi_color || "" : d));
  }).catch(() => {}), []);
  useEffect(() => { cargarResumen(); }, [cargarResumen]);
  const cargarPendientes = useCallback(() => {
    if (apunta) getPorConfirmar().then(setPendientes).catch(() => {});
  }, [apunta]);
  useEffect(() => { cargarPendientes(); }, [cargarPendientes]);
  useEffect(() => { setItems(null); cargar(); }, [cargar]);
  useEffect(() => {
    getTorneosEntrenadores(rango.desde, rango.hasta).then(setEntrenadores).catch(() => {});
  }, [rango]);

  // Semanas: cada torneo sale en todas las de sus fechas (un circuito de fines
  // de semana de un mes sale en las cuatro); la previa no cuenta. Solo las
  // semanas del tramo elegido.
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
        // Primero los torneos a los que va alguien; el resto, plegado debajo.
        // Los dados de alta a mano salen siempre a la vista (10/11/2026): si
        // no, quien lo acaba de crear cree que no se ha guardado.
        (t.jugadores.length || t.creado_por ? g.con : g.sin).push(fila);
      });
    }
    // Los del grupo destacado, los primeros de la semana (el resto, en su orden).
    if (destacar) {
      const suyo = (f) => (f.t.jugadores.some((j) => j.color === destacar) ? 0 : 1);
      for (const g of porLunes.values()) g.con.sort((a, b) => suyo(a) - suyo(b));
    }
    return [...porLunes.values()].sort((a, b) => (a.lunes < b.lunes ? -1 : 1));
  }, [items, rango, destacar]);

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

  // Validar o quitar desde «Por validar».
  async function accionPendiente(fn) {
    setError("");
    try { await fn(); setTick((n) => n + 1); cargar(); cargarPendientes(); cargarResumen(); }
    catch (e) { setError(e.message); }
  }

  // Una fila de torneo del calendario.
  function filaTorneo({ t, lunes, n, total }) {
    const pasado = t.fecha_fin < hoy;
    const enCurso = inicioEfectivo(t) <= hoy && t.fecha_fin >= hoy;
    const enPrevia = enCurso && hoy < t.fecha_inicio;
    const dCierre = diasHasta(t.cierre_inscripcion);
    const dBorrado = diasHasta(t.fecha_borrado);
    const delGrupo = destacar && t.jugadores.some((j) => j.color === destacar);
    const clases = [pasado ? "pasado" : enCurso ? "en-curso" : "", delGrupo ? `fila-grupo color-${destacar}` : ""];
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
        </td>
        <td className="td-jug" data-label="Jugadores">
          <JugadoresCell t={t} sel={sel} setSel={setSel} onMover={mover} puedeEditar={puedeEditar} destacar={destacar} />
        </td>
        <td className="td-estado">
          {t.estado !== "VALIDADO" && <span className={`pill ${ESTADO_CLASS[t.estado]}`}>{t.estado_display}</span>}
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
          (ir de torneo no cuenta como vacaciones). Los jugadores se pueden
          <b> arrastrar de un torneo a otro</b> (en el móvil: tocar el jugador y luego el torneo de destino).
          Los nombres en <span className="jug-chip dudoso">naranja</span> esperan al head coach (los ha apuntado un
          entrenador o son dudas del Excel) y los <span className="jug-chip falta-dir">azules</span>, a dirección.
        </p>
      ) : apunta ? (
        <p className="help">
          Semana a semana: cada torneo sale en todas las semanas que dura, con quién
          acompaña y qué jugadores van. Para <b>apuntar a uno de tus jugadores</b>, abre el torneo y elígelo: lo valida tu
          head coach y después dirección. Los nombres en <span className="jug-chip dudoso">naranja</span> esperan al head
          coach y los <span className="jug-chip falta-dir">azules</span>, a dirección.
        </p>
      ) : (
        <p className="help">
          Semana a semana: cada torneo sale en todas las semanas que dura, con quién
          acompaña y qué jugadores van. Es solo consulta: los cambios los hacen los head coaches y dirección.
          Los nombres en <span className="jug-chip dudoso">naranja</span> esperan al head coach y los
          <span className="jug-chip falta-dir">azules</span>, a dirección.
        </p>
      )}

      <PorValidar filas={pendientes} puedeEditar={puedeEditar} onAccion={accionPendiente} />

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
      {resumen?.grupos?.length > 0 && (
        <div className="destacar-grupo">
          <span className="muted">Destacar los torneos del grupo</span>
          {resumen.grupos.map((g) => (
            <button key={g.color} type="button" title={`Grupo de ${g.head_coach}`}
              className={`chip-grupo color-${g.color}${destacar === g.color ? " on" : ""}`}
              onClick={() => setDestacar(destacar === g.color ? "" : g.color)}>
              <span className="punto" />{nombreColor(g.color)}
            </button>
          ))}
          {destacar && <button type="button" className="link-mas" onClick={() => setDestacar("")}>ninguno</button>}
        </div>
      )}

      {sel && (
        <div className="mover-bar">
          <span>Moviendo a <b>{sel.nombre}</b>: toca el torneo de destino.</span>
          <button type="button" className="btn ghost sm" onClick={() => setSel(null)}>Cancelar</button>
        </div>
      )}
      {error && <p className="err">{error}</p>}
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
              return (
                <tbody key={s.lunes} className={`semana ${color}`}>
                  <tr className="fila-semana">
                    <td colSpan={6}>
                      <span className="sem-marca" />
                      <b>Semana {fmtSemana(s.lunes)}</b>
                      <span className="muted"> · {s.con.length} con jugadores{s.sin.length ? ` · ${s.sin.length} sin jugadores` : ""}</span>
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
                          {verSin(s.lunes) ? "Ocultar" : "Ver"} {s.con.length ? "los otros " : "los "}
                          {s.sin.length} torneo{s.sin.length !== 1 ? "s" : ""} de la semana sin jugadores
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
