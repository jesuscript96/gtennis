"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import TorneoForm from "../../../../components/TorneoForm";
import ApuntarJugadores from "../../../../components/ApuntarJugadores";
import {
  addParticipante, borrarTorneo, delParticipante, fusionarTorneo, getTorneo, getTorneos,
  getTorneosResumen, guardarTorneo, validarParticipantes, validarTorneos,
} from "../../../../lib/api";
import { apuntaATorneos, mandaEnTorneos, nivelTorneos } from "../../../../lib/perms";
import DeshacerTorneos from "../../../../components/DeshacerTorneos";
import {
  CERTEZA_AYUDA, CERTEZA_CLASS, CERTEZA_LABEL, ESTADO_AYUDA, ESTADO_CLASS, nombreSuperficie, puedeValidarCerteza, diasHasta, fmtLarga, fmtRango, hoyISO, nombreCategoria, sumaDias,
} from "../../../../lib/torneos";
import { confirmar } from "../../../../lib/preguntar";

export default function TorneoDetallePage() {
  const { id } = useParams();
  const router = useRouter();
  const [t, setT] = useState(null);
  const [error, setError] = useState("");
  const [editando, setEditando] = useState(false);
  const [guardando, setGuardando] = useState(false);
  const [circuitos, setCircuitos] = useState([]);
  const [nuevo, setNuevo] = useState({ nombre: "", notas: "" });
  // Lo que ha pasado al apuntar a varios (10/12/2026).
  const [resultado, setResultado] = useState(null);
  const [verFuente, setVerFuente] = useState(false);
  const [vecinos, setVecinos] = useState([]);
  const [dup, setDup] = useState("");
  const [tick, setTick] = useState(0);
  const hecho = () => setTick((n) => n + 1);
  const puedeEditar = mandaEnTorneos();
  // El entrenador apunta a los de su columna en Grupos (el desplegable ya trae
  // solo esos) y quita lo que apuntó mientras siga pendiente; el resto, head
  // coach y dirección.
  const apunta = puedeEditar || apuntaATorneos();
  const perfil = nivelTorneos();

  const cargar = useCallback(() => getTorneo(id).then(setT).catch((e) => setError(e.message)), [id]);
  useEffect(() => { cargar(); }, [cargar]);
  // Posibles duplicados: torneos a ±2 semanas, para fusionarlos si son el mismo.
  useEffect(() => {
    if (!t) return;
    getTorneos({ desde: sumaDias(t.fecha_inicio, -14), hasta: sumaDias(t.fecha_fin, 14) })
      .then((xs) => setVecinos(xs.filter((x) => x.id !== t.id))).catch(() => {});
  }, [t?.id, t?.fecha_inicio, t?.fecha_fin]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    getTorneosResumen().then((r) => setCircuitos(r.circuitos.map((c) => c.nombre))).catch(() => {});
  }, []);
  // Quién entra depende de las categorías y las fechas del torneo: el
  // desplegable de apuntar se rehace si cambian.
  const claveApuntar = `${id}-${t?.fecha_inicio}-${(t?.categorias || []).join(",")}`;

  async function guardar(body) {
    setGuardando(true); setError("");
    try { setT(await guardarTorneo(id, body)); setEditando(false); hecho(); }
    catch (e) { setError(e.message); }
    finally { setGuardando(false); }
  }
  async function borrar() {
    if (!await confirmar(`¿Borrar «${t.nombre}» del calendario? Se quitan también sus ${t.participantes.length} jugadores apuntados.`)) return;
    try { await borrarTorneo(id); router.push("/torneos"); } catch (e) { setError(e.message); }
  }
  // Alguien que no está en las fichas (solo head coaches y dirección).
  async function apuntarSinFicha(e) {
    e.preventDefault();
    if (!nuevo.nombre.trim()) return;
    try {
      await addParticipante({ torneo: Number(id), jugador: null, nombre: nuevo.nombre.trim(), detalle: nuevo.notas.trim() });
      setNuevo({ nombre: "", notas: "" });
      await cargar();
      hecho();
    } catch (e) { setError(e.message); }
  }
  async function apuntadosVarios(r) {
    setResultado(r);
    await cargar();
    hecho();
  }
  async function fusionar() {
    const otro = vecinos.find((x) => String(x.id) === dup);
    if (!otro) return;
    if (!await confirmar(`«${otro.nombre}» se fundirá en «${t.nombre}»: sus ${otro.n_jugadores} jugadores pasan aquí y esa fila desaparece. ¿Seguir?`)) return;
    try { setT(await fusionarTorneo(id, otro.id)); setDup(""); hecho(); }
    catch (e) { setError(e.message); }
  }
  async function accion(fn) {
    setError("");
    try { await fn(); await cargar(); hecho(); } catch (e) { setError(e.message); }
  }

  if (error && !t) return <p className="err">{error}</p>;
  if (!t) return <p className="msg">Cargando torneo…</p>;

  const dCierre = diasHasta(t.cierre_inscripcion);
  const dBorrado = diasHasta(t.fecha_borrado);
  const yaApuntados = new Set(t.participantes.map((p) => p.jugador).filter(Boolean));
  // Quitar, esté validado o no (10/12/2026): lo dice el servidor para cada uno.
  const conAcciones = puedeEditar || t.participantes.some((p) => p.puede_quitar);
  const sePuedeApuntar = t.fecha_fin >= hoyISO() && t.estado !== "CANCELADO";
  const avisoCategorias = t.categorias?.length
    ? ` Solo salen los de ${t.categorias.map(nombreCategoria).join(", ").toLowerCase()} o más pequeños en ${t.fecha_inicio.slice(0, 4)}.`
    : "";

  return (
    <div>
      <p className="volver"><Link href="/torneos">← Calendario de torneos</Link></p>
      <div className="page-head">
        <div>
          <h1>{t.nombre}</h1>
          <div className="torneo-sub grande">
            {t.circuito && <span className="pill circ">{t.circuito}</span>}
            {t.nivel && <span className="pill nivel">{t.nivel}</span>}
            {t.superficie && <span className={`pill sup sup-${t.superficie}`}>{nombreSuperficie(t.superficie)}</span>}
            {(t.categorias || []).map((c) => <span key={c} className="pill cat">{nombreCategoria(c)}</span>)}
            {t.estado !== "VALIDADO" && <span className={`pill ${ESTADO_CLASS[t.estado]}`} title={ESTADO_AYUDA[t.estado]}>{t.estado_display}</span>}
            {t.estado === "VALIDADO" && t.validado_por_nombre && (
              <span className="pill ok" title={t.validado_en ? `El ${fmtLarga(t.validado_en.slice(0, 10))}` : ""}>
                Validado por {t.validado_por_nombre}</span>
            )}
          </div>
        </div>
        {apunta && !editando && (
          <div className="row-actions">
            <DeshacerTorneos tick={tick} onDeshecho={(r) => {
              // Si lo deshecho era el alta de este torneo, ya no existe.
              if (r.torneos.includes(Number(id)) && !r.existen.includes(Number(id))) router.push("/torneos");
              else cargar();
            }} />
            {/* Lo valida cualquier head coach o dirección (14/12/2026); los
                jugadores se confirman aparte, abajo. */}
            {puedeEditar && t.estado === "POR_VALIDAR" && (
              <button className="btn" onClick={() => accion(async () => {
                const r = await validarTorneos([t.id]);
                if (!r.validados && r.saltados.length) throw new Error(r.saltados[0]);
              })}>✓ Validar torneo</button>
            )}
            {puedeEditar && <button className="btn ghost" onClick={() => setEditando(true)}>Editar</button>}
            {puedeEditar && t.puede_borrar && <button className="btn danger" onClick={borrar}>Borrar</button>}
          </div>
        )}
      </div>

      {editando ? (
        <TorneoForm inicial={t} circuitos={circuitos} onGuardar={guardar} onCancelar={() => setEditando(false)}
          guardando={guardando} error={error} />
      ) : (
        <div className="ficha-torneo">
          <div className="dato"><span>Fechas</span><b>{fmtRango(t.fecha_inicio, t.fecha_fin)}</b><small>{fmtLarga(t.fecha_inicio)}{t.fecha_fin !== t.fecha_inicio ? ` → ${fmtLarga(t.fecha_fin)}` : ""}</small>
            {t.solo_fines_semana && <small>Solo fines de semana</small>}</div>
          {t.qualy_inicio && (
            <div className="dato"><span>Previa (clasificación)</span><b>{fmtRango(t.qualy_inicio, t.qualy_fin || t.qualy_inicio)}</b>
              <small>{fmtLarga(t.qualy_inicio)}{t.qualy_fin && t.qualy_fin !== t.qualy_inicio ? ` → ${fmtLarga(t.qualy_fin)}` : ""}</small></div>
          )}
          <div className="dato"><span>Cierre de inscripción</span>
            <b>{t.cierre_inscripcion ? fmtLarga(t.cierre_inscripcion) : "Sin fecha"}</b>
            {dCierre !== null && <small className={dCierre >= 0 && dCierre <= 7 ? "aviso" : ""}>
              {dCierre < 0 ? "cerrado" : dCierre === 0 ? "¡cierra hoy!" : `faltan ${dCierre} días`}</small>}
          </div>
          <div className="dato"><span>Fecha límite de borrado</span>
            <b>{t.fecha_borrado ? fmtLarga(t.fecha_borrado) : "Sin fecha"}</b>
            {dBorrado !== null && <small className={dBorrado >= 0 && dBorrado <= 7 ? "aviso" : ""}>
              {dBorrado < 0 ? "ya no se puede borrar" : dBorrado === 0 ? "¡último día para borrar!" : `faltan ${dBorrado} días`}</small>}
          </div>
          <div className="dato"><span>Lugar</span><b>{t.lugar || "—"}</b></div>
          <div className="dato"><span>{t.acompanantes_detalle.length > 1 ? "Entrenadores que acompañan" : "Coach que acompaña"}</span>
            <b>{t.acompanantes_detalle.map((e) => e.nombre).join(", ") || (t.acompanante_nota ? "" : "Sin decidir")}</b>
            {t.acompanante_nota && <small>{t.acompanante_nota}</small>}
          </div>
          {t.notas && <div className="dato col-todo"><span>Notas</span><b className="normal">{t.notas}</b></div>}
        </div>
      )}
      {error && !editando && <p className="err">{error}</p>}

      <div className="card bloque-participantes">
        <div className="bloque-head"><h2>Jugadores apuntados <span className="muted">({t.participantes.length})</span></h2></div>
        {t.participantes.length === 0 ? (
          <p className="msg sin-margen">Todavía no hay nadie apuntado.</p>
        ) : (
          <table className="data">
            <thead><tr><th>Jugador</th><th>Certeza</th><th>Entrenador</th><th>Notas</th>{conAcciones && <th></th>}</tr></thead>
            <tbody>
              {t.participantes.map((p) => (
                <tr key={p.id}>
                  <td>
                    {p.jugador ? <Link href={`/torneos/jugadores/${p.jugador}`}>{p.nombre}</Link> : p.nombre}
                    {!p.jugador && <span className="pill gris" title="No está en las fichas de la academia">sin ficha</span>}
                    {p.de_baja && <span className="pill no" title="Ya no entrena en el club">de baja</span>}
                    {p.categoria && <span className="muted cat-jug"> · {p.categoria}</span>}
                    {p.fuera_de_categoria && <span className="pill no" title="Su categoría es mayor que las del torneo">fuera de categoría</span>}
                    {p.apuntado_por_nombre && <div className="apuntado-por">apuntado por {p.apuntado_por_mi ? "ti" : p.apuntado_por_nombre}</div>}
                  </td>
                  <td>
                    <span className={`pill ${CERTEZA_CLASS[p.certeza]}`} title={CERTEZA_AYUDA[p.certeza]}>{CERTEZA_LABEL[p.certeza]}</span>
                    {(p.confirmado_por_nombre || p.validado_coach_por_nombre) && (
                      <div className="apuntado-por">
                        {p.certeza === "CONFIRMADO" && p.confirmado_por_nombre ? `por ${p.confirmado_por_nombre}`
                          : p.validado_coach_por_nombre && p.validado_coach_por_nombre !== p.apuntado_por_nombre
                            ? `movido por ${p.validado_coach_por_nombre}` : ""}
                      </div>
                    )}
                  </td>
                  <td className="muted">{p.entrenador || "—"}</td>
                  <td className="muted">{p.detalle || "—"}</td>
                  {conAcciones && (
                    <td>
                      <div className="row-actions">
                        {puedeEditar && puedeValidarCerteza(p.certeza, perfil) && (
                          <button className="btn sm ghost" onClick={() => accion(async () => {
                            // El servidor se salta lo que no es de su grupo: que se vea por qué.
                            const r = await validarParticipantes([p.id]);
                            if (!r.validados && r.saltados.length) throw new Error(r.saltados[0]);
                          })}>Confirmar</button>
                        )}
                        {p.puede_quitar && (
                          <button className="btn sm danger" onClick={() => accion(() => delParticipante(p.id))}>Quitar</button>
                        )}
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {resultado && (
          <div className={`aviso-apuntar${resultado.saltados.length ? " con-saltados" : ""}`} role="status">
            <span>
              {resultado.apuntados ? <b>{resultado.apuntados === 1 ? "1 jugador apuntado." : `${resultado.apuntados} jugadores apuntados.`}</b>
                : "No se ha apuntado a nadie."}
              {resultado.saltados.length > 0 && <> No se pudo: {resultado.saltados.join("; ")}.</>}
            </span>
            <button type="button" className="btn ghost sm" onClick={() => setResultado(null)}>Cerrar</button>
          </div>
        )}
        {apunta && (puedeEditar || sePuedeApuntar) && (
          <div className="apuntar">
            {/* Varios a la vez y por grupos, como en el calendario (10/12/2026). */}
            <ApuntarJugadores key={claveApuntar} torneoId={Number(id)} yaApuntados={[...yaApuntados]}
              onHecho={apuntadosVarios}
              ayuda={puedeEditar ? "" : "Lo confirma tu head coach."} />
            {puedeEditar && (
              <form className="apuntar-sin-ficha" onSubmit={apuntarSinFicha}>
                <span className="muted">o</span>
                <input placeholder="Nombre de alguien que no está en las fichas" value={nuevo.nombre}
                  onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} />
                {nuevo.nombre.trim() && (
                  <input className="apuntar-notas" placeholder="Notas (opcional)" maxLength={200}
                    value={nuevo.notas} onChange={(e) => setNuevo({ ...nuevo, notas: e.target.value })} />
                )}
                <button className="btn ghost" disabled={!nuevo.nombre.trim()}>Apuntar</button>
              </form>
            )}
          </div>
        )}
        {apunta && avisoCategorias && <p className="muted apuntar-nota apuntar-pie">{avisoCategorias.trim()}</p>}
      </div>

      {puedeEditar && vecinos.length > 0 && (
        <div className="card dup-card">
          <div>
            <b>¿Está repetido?</b>
            <span className="muted"> Si otra fila de estas fechas es este mismo torneo, fúndela aquí: sus jugadores pasan a esta ficha y la otra desaparece.</span>
          </div>
          <div className="dup-row">
            <select value={dup} onChange={(e) => setDup(e.target.value)}>
              <option value="">Elegir el torneo repetido…</option>
              {vecinos.map((x) => (
                <option key={x.id} value={x.id}>{x.nombre} · {fmtRango(x.fecha_inicio, x.fecha_fin)} · {x.n_jugadores} jug.</option>
              ))}
            </select>
            <button type="button" className="btn ghost" disabled={!dup} onClick={fusionar}>Fusionar aquí</button>
          </div>
        </div>
      )}

      {(t.fuente || t.alias) && (
        <p className="fuente-excel">
          <button type="button" className="link-mas" onClick={() => setVerFuente((v) => !v)}>
            {verFuente ? "Ocultar" : "Ver"} de dónde sale este dato
          </button>
          {verFuente && (
            <span>
              {t.alias && <><br />También escrito como: {t.alias}</>}
              {t.fuente && <><br />Excel CALENDARIO 2026: {t.fuente}</>}
            </span>
          )}
        </p>
      )}
    </div>
  );
}
