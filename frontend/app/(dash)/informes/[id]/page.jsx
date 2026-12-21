"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  aprobarInforme, cambiarCorreoInforme, cancelarEnvioInforme, descargarPdfInforme, devolverInforme, enviarInforme,
  enviarInformeWhatsApp, getInforme, getUser, guardarInformeEnDrive, reabrirInforme,
} from "../../../../lib/api";
import FotoJugador from "../../../../components/FotoJugador";
import EstadoWhatsApp from "../../../../components/EstadoWhatsApp";
import ReunionInforme from "../../../../components/ReunionInforme";
import { correoDe, filasVacias } from "../../../../lib/envios";
import { ESTADO_INFORME, abrirParte, textoParte } from "../../../../lib/informes";
import { fmtLarga } from "../../../../lib/torneos";
import { confirmar } from "../../../../lib/preguntar";

const fecha = (iso) => (iso ? fmtLarga(iso.slice(0, 10)) : "");

/** Adónde llegan las respuestas de la familia (19/11/2026): gestion@ y su head coach. */
function Respuestas({ inf }) {
  if (!inf.correo_activo) return null;
  return (
    <p className="eval-nota">
      Si la familia responde, le llega a {inf.responder_a.join(" y ")}.
      {inf.sin_correo_head_coach.length > 0 && (
        <> {inf.sin_correo_head_coach.join(" y ")} no {inf.sin_correo_head_coach.length > 1 ? "tienen" : "tiene"} correo
          en Club › Personas y funciones: no le llegará.</>
      )}
    </p>
  );
}

function Partes({ inf, user }) {
  const router = useRouter();
  const [error, setError] = useState("");
  // Manda el tenis y la física es opcional: Alto rendimiento (17/11/2026) y
  // Competición de tardes (03/12/2026).
  const opcional = inf.fisica_opcional;
  const filas = [
    ["tenis", "Tenis", inf.tenis, user?.evalua_tenis_informes],
    ["fisico", opcional ? "Preparación física (opcional)" : "Preparación física", inf.fisica, user?.evalua_fisico],
  ];
  return (
    <div className="inf-partes">
      {filas.map(([clave, titulo, p, puede]) => {
        // Hace la física por su cuenta (18/12/2026): no se espera a nadie.
        const externo = clave === "fisico" && inf.fisico_externo && !p;
        const [texto, pill] = externo ? ["Externo", "gris"] : textoParte(p, inf.devuelto_partes.includes(clave));
        return (
          <div key={clave} className="card inf-parte-card">
            <h2>{titulo}</h2>
            <span className={`pill ${pill}`}>{texto}</span>
            {p ? (
              <p className="eval-nota">
                {p.evaluador || "—"} · {p.formato === "TEXTO" ? "informe de texto" : `${p.puntuados}/${p.total} notas`}
                {p.terminada_en && ` · terminada el ${fecha(p.terminada_en)}`}
              </p>
            ) : <p className="eval-nota">{externo ? "La hace por su cuenta: el informe va solo con tenis."
              : opcional && clave === "fisico"
              ? "Nadie la ha empezado: el informe va solo con tenis."
              : "Nadie la ha empezado todavía."}</p>}
            {/* La física solo se abre quien la evalúa (el head coach ve que existe, nada más). */}
            {!externo && (clave === "fisico" ? puede : (p || puede)) && (
              <button type="button" className="btn ghost sm"
                onClick={() => abrirParte(router, inf.jugador, clave, p?.id).catch((e) => setError(e.message))}>
                {p ? "Abrir evaluación" : "Evaluar"}
              </button>
            )}
          </div>
        );
      })}
      {error && <p className="err">{error}</p>}
    </div>
  );
}

function Validar({ inf, onCambio }) {
  const [modo, setModo] = useState(null); // null | "aprobar" | "devolver"
  const [dest, setDest] = useState(() =>
    inf.destinatarios.length ? inf.destinatarios
      : inf.destinatarios_propuestos.length ? inf.destinatarios_propuestos : filasVacias(inf.informes_a));
  const [partes, setPartes] = useState([]);
  const [nota, setNota] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState("");

  const cambia = (i, k, v) => setDest((d) => d.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  // Con la reunión con el jugador por hacer (02/12/2026), aprobar no envía:
  // primero se reúne el entrenador y después sale hacia la familia.
  const conReunion = !!inf.reunion && !inf.reunion.hecha_en;
  const yaEnvia = inf.puede_enviar && inf.correo_activo && !conReunion;
  const marca = (p) => setPartes((ps) => (ps.includes(p) ? ps.filter((x) => x !== p) : [...ps, p]));

  async function hacer(fn) {
    setEnviando(true); setError("");
    try { const { aviso, ...nuevo } = await fn(); onCambio(nuevo, aviso); setModo(null); }
    catch (e) { setError(e.message); }
    setEnviando(false);
  }

  return (
    <section className="card inf-validar">
      <h2>Validación</h2>
      <p className="eval-nota">
        Revisa el PDF. Si hay que cambiar algo pequeño, puedes corregirlo tú: abre la evaluación
        {inf.circuito === "alto_rendimiento" ? " de tenis" : " (las dos partes)"}. Si no, devuélvelo a quien la hizo con una nota.
        {inf.fisica_opcional && (inf.fisica
          ? (inf.fisica.estado === "TERMINADA"
            ? " Lleva también la preparación física."
            : " La preparación física está a medias: hay que terminarla antes de aprobar.")
          : " No lleva preparación física.")}
      </p>
      {!modo && (
        <div className="eval-acciones">
          <button type="button" className="btn" onClick={() => setModo("aprobar")}>Aprobar</button>
          <button type="button" className="btn ghost" onClick={() => setModo("devolver")}>Devolver</button>
        </div>
      )}
      {modo === "aprobar" && (
        <div className="inf-form">
          <label>A quién se enviará</label>
          {dest.map((d, i) => (
            <div key={i} className="inf-dest">
              <input type="email" placeholder="correo@ejemplo.com" value={d.email}
                onChange={(e) => cambia(i, "email", e.target.value)} />
              <input type="text" placeholder="Quién (madre, padre, jugador…)" value={d.quien}
                onChange={(e) => cambia(i, "quien", e.target.value)} />
              <button type="button" className="btn ghost sm" aria-label="Quitar"
                onClick={() => setDest((x) => x.filter((_, j) => j !== i))}>Quitar</button>
            </div>
          ))}
          <button type="button" className="btn ghost sm" onClick={() => setDest((x) => [...x, { email: "", quien: "" }])}>
            Añadir destinatario
          </button>
          <p className="eval-nota">
            {conReunion
              ? `Al aprobarlo, le llega un aviso a ${inf.reunion.entrenador || "quien hizo el tenis"} para que fije la reunión con el jugador y se lo comente; cuando confirme que la ha hecho, se envía a la familia por correo, con el PDF en su idioma.`
              : !inf.correo_activo
              ? "El correo aún no está configurado en el servidor: al aprobar no se envía; se podrá enviar después."
              : inf.puede_enviar
                ? "Le llega a la familia por correo, con el PDF en su idioma: mañana a las 8:30 o ahora mismo."
                : "Al aprobarlo, les llega un aviso a dirección y Administración, que lo envían a la familia por correo, con el PDF en su idioma."}
            {" "}Al aprobar, el PDF pasa a la carpeta de validados en Drive y el correo que escribas, si la ficha
            no lo tenía, se queda en la ficha del jugador para el siguiente informe.
          </p>
          <Respuestas inf={inf} />
          <div className="eval-pie">
            <button type="button" className="btn ghost" onClick={() => setModo(null)}>Cancelar</button>
            <button type="button" className={yaEnvia ? "btn ghost" : "btn"} disabled={enviando}
              onClick={() => hacer(() => aprobarInforme(inf.id, dest.filter((d) => d.email.trim())))}>
              {enviando ? "Aprobando…" : yaEnvia ? "Solo aprobar" : "Aprobar"}
            </button>
            {yaEnvia && (
              <>
                <button type="button" className="btn ghost" disabled={enviando || !dest.some((d) => d.email.trim())}
                  onClick={() => hacer(() => aprobarInforme(inf.id, dest.filter((d) => d.email.trim()), "ahora"))}>
                  Aprobar y enviar ahora
                </button>
                <button type="button" className="btn" disabled={enviando || !dest.some((d) => d.email.trim())}
                  onClick={() => hacer(() => aprobarInforme(inf.id, dest.filter((d) => d.email.trim()), "manana"))}>
                  {enviando ? "Aprobando…" : "Aprobar y enviar mañana a las 8:30"}
                </button>
              </>
            )}
          </div>
        </div>
      )}
      {modo === "devolver" && (
        <div className="inf-form">
          <label>Qué parte hay que corregir</label>
          <div className="inf-checks">
            {[["tenis", "Tenis"], ["fisico", "Preparación física"]].filter(([k]) => k === "tenis" || inf.fisica).map(([k, t]) => (
              <label key={k}><input type="checkbox" checked={partes.includes(k)} onChange={() => marca(k)} /> {t}</label>
            ))}
          </div>
          <label htmlFor="inf-nota">Qué hay que cambiar</label>
          <textarea id="inf-nota" rows={4} value={nota} onChange={(e) => setNota(e.target.value)}
            placeholder="Le llega como aviso a quien hizo esa parte." />
          <div className="eval-pie">
            <button type="button" className="btn ghost" onClick={() => setModo(null)}>Cancelar</button>
            <button type="button" className="btn danger" disabled={enviando || !partes.length || !nota.trim()}
              onClick={() => hacer(() => devolverInforme(inf.id, partes, nota))}>
              {enviando ? "Devolviendo…" : "Devolver"}
            </button>
          </div>
        </div>
      )}
      {error && <p className="err">{error}</p>}
    </section>
  );
}

/** Pone o cambia el correo de la familia de un informe ya aprobado
 * (14/12/2026). Lo guarda también en la ficha del jugador. */
function CorreoFamilia({ inf, onCambio, onCerrar, cancelable }) {
  const [dest, setDest] = useState(() =>
    inf.para_familia.length ? inf.para_familia : filasVacias(inf.informes_a));
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  const cambia = (i, k, v) => setDest((d) => d.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  async function guardar(e) {
    e.preventDefault();
    setOcupado(true); setError("");
    try { onCambio(await cambiarCorreoInforme(inf.id, dest.filter((d) => d.email.trim()))); onCerrar(); }
    catch (err) { setError(err.message); }
    setOcupado(false);
  }
  return (
    <form className="inf-form" onSubmit={guardar}>
      <label>A quién se envía</label>
      {dest.map((d, i) => (
        <div key={i} className="inf-dest">
          <input type="email" placeholder="correo@ejemplo.com" value={d.email} autoFocus={i === 0}
            onChange={(e) => cambia(i, "email", e.target.value)} />
          <input type="text" placeholder="Quién (madre, padre, jugador…)" value={d.quien}
            onChange={(e) => cambia(i, "quien", e.target.value)} />
          <button type="button" className="btn ghost sm" aria-label="Quitar"
            onClick={() => setDest((x) => x.filter((_, j) => j !== i))}>Quitar</button>
        </div>
      ))}
      <button type="button" className="btn ghost sm" onClick={() => setDest((x) => [...x, { email: "", quien: "" }])}>
        Añadir otro correo
      </button>
      <p className="eval-nota">Se guarda también en la ficha del jugador, para los próximos informes.</p>
      <div className="eval-acciones">
        <button type="submit" className="btn" disabled={ocupado}>{ocupado ? "Guardando…" : "Guardar el correo"}</button>
        {cancelable && <button type="button" className="btn ghost" disabled={ocupado} onClick={onCerrar}>Cancelar</button>}
      </div>
      {error && <p className="err">{error}</p>}
    </form>
  );
}

/** Validado: si ya se envió a la familia, a quién y cuándo; si no, enviarlo.
 * Para corregirlo, primero se reabre (10/11/2026). */
function Enviado({ inf, onCambio }) {
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  const [editando, setEditando] = useState(false);
  async function hacer(fn) {
    setOcupado(true); setError("");
    try { onCambio(await fn()); } catch (e) { setError(e.message); }
    setOcupado(false);
  }
  // Los del informe o, si se aprobó sin correo, los de la ficha (14/12/2026).
  const para = inf.para_familia.map((d) => d.email).join(", ");
  const deFicha = !inf.destinatarios.length && !!para;
  // Reunión con el jugador (02/12/2026): sin ella, solo dirección y el head
  // coach pueden enviarlo, y se les pide confirmación.
  const espera = inf.falta_reunion && !inf.reunion?.puede_enviar_antes;
  const antes = inf.falta_reunion && inf.reunion?.puede_enviar_antes;
  const puede = inf.puede_enviar && inf.correo_activo && para && !espera;
  const seguro = async () => !antes || await confirmar(
    `Aún no consta la reunión de ${inf.reunion.entrenador || "el entrenador"} con el jugador. ¿Enviarlo igualmente a la familia?`);
  // Por WhatsApp (21/12/2026): desde el número de G Tennis, sin hacer falta el
  // correo. `no_sale`: «» si le llega a alguien; si no, por qué.
  const wa = inf.whatsapp;
  const puedeWa = inf.puede_enviar && wa?.no_sale === "" && !espera;
  const yaWa = !!wa?.mensajes.some((m) => !["SIMULADO", "ANULADO", "FALLIDO"].includes(m.estado));
  const porWa = inf.enviado_en && inf.enviado_canal === "WHATSAPP";
  const aQuienWa = (wa?.contactos || []).map((c) => `${c.quien}${c.telefono ? ` (${c.telefono})` : ""}`).join(" y ");
  const seguroWa = () => confirmar(
    (antes ? `Aún no consta la reunión de ${inf.reunion.entrenador || "el entrenador"} con el jugador.\n\n` : "")
    + `¿${yaWa ? "Volver a enviar" : "Enviar"} el informe por WhatsApp a ${aQuienWa || "la familia"}?\n\n`
    + "Sale desde el número de G Tennis con el PDF (de 22:00 a 8:00 espera a las 8:00)."
    + (inf.enviado_en || !para ? "" : " Por correo no se envía."));
  return (
    <>
      <p className="eval-nota">
        Validado por <b>{inf.validado_por_nombre}</b> el {fecha(inf.validado_en)}.
        {porWa
          ? <> Enviado por WhatsApp el {fecha(inf.enviado_en)} por {inf.enviado_por_nombre}.</>
          : inf.enviado_en
          ? <> Enviado a {para} el {fecha(inf.enviado_en)} por {inf.enviado_por_nombre}.</>
          : para ? <> Aún no se ha enviado a {para}{deFicha ? " (el correo de su ficha)" : ""}.</>
          : <> <b>Falta el {correoDe(inf.informes_a)}.</b>{inf.puede_enviar
            ? " Añádelo aquí o en su ficha (Jugadores): en cuanto lo tenga, se puede enviar."
            : " Se añade en su ficha (Jugadores)."}</>}
        {!inf.enviado_en && !para && puedeWa && <> Mientras, se puede enviar por WhatsApp.</>}
        {inf.enviado_en && inf.enviado_sin_reunion && <> Salió antes de la reunión con el jugador.</>}
        {!inf.enviado_en && inf.puede_enviar && espera && para && (
          <> Se podrá enviar cuando {inf.reunion?.entrenador || "el entrenador"} confirme la reunión con el jugador.</>
        )}
        {inf.envio_programado && (
          <> <b>Saldrá por correo el {fecha(inf.envio_programado)} a las 8:30</b>
            {inf.envio_programado_por_nombre ? ` (lo programó ${inf.envio_programado_por_nombre})` : ""}.</>
        )}
      </p>
      {inf.envio_error && !inf.enviado_en && <p className="err">Último intento de envío: {inf.envio_error}</p>}
      <EstadoWhatsApp w={inf.whatsapp} enviado={inf.enviado_en} tambien={!!para} />
      {inf.puede_enviar && wa?.no_sale && <p className="eval-nota muted">Por WhatsApp aún no: {wa.no_sale}</p>}
      {puede && <Respuestas inf={inf} />}
      {inf.puede_enviar && (editando || !para) && (
        <CorreoFamilia inf={inf} onCambio={onCambio} onCerrar={() => setEditando(false)} cancelable={!!para} />
      )}
      <div className="eval-acciones">
        {puede && inf.envio_programado && (
          <button type="button" className="btn ghost" disabled={ocupado} onClick={() => hacer(() => cancelarEnvioInforme(inf.id))}>
            Cancelar el envío de mañana
          </button>
        )}
        {puede && !inf.envio_programado && (
          <button type="button" className={antes ? "btn ghost" : "btn"} disabled={ocupado}
            onClick={async () => (await seguro()) && hacer(() => enviarInforme(inf.id, "manana"))}>
            {inf.enviado_en ? "Volver a enviar mañana a las 8:30"
              : antes ? "Enviar sin esperar la reunión (mañana 8:30)" : "Enviar mañana a las 8:30"}
          </button>
        )}
        {puede && (
          <button type="button" className="btn ghost" disabled={ocupado}
            onClick={async () => (await seguro()) && hacer(() => enviarInforme(inf.id, "ahora"))}>
            {inf.enviado_en ? "Volver a enviar ahora" : antes ? "Enviar sin esperar la reunión (ahora)" : "Enviar ahora"}
          </button>
        )}
        {puedeWa && (
          <button type="button" className={!para || porWa ? "btn" : "btn ghost"} disabled={ocupado}
            onClick={async () => (await seguroWa()) && hacer(() => enviarInformeWhatsApp(inf.id))}>
            {yaWa ? "Volver a enviar por WhatsApp" : antes ? "Enviar por WhatsApp sin esperar la reunión" : "Enviar por WhatsApp"}
          </button>
        )}
        {inf.puede_enviar && para && !editando && (
          <button type="button" className="btn ghost" disabled={ocupado} onClick={() => setEditando(true)}>
            Cambiar el correo
          </button>
        )}
        {inf.puede_validar && (
          <button type="button" className="btn ghost" disabled={ocupado}
            onClick={async () => (await confirmar("¿Reabrir el informe para corregirlo?\n\nDespués de corregir, vuelve a validar.")) && hacer(() => reabrirInforme(inf.id))}>
            Reabrir para corregir
          </button>
        )}
      </div>
      {error && <p className="err">{error}</p>}
    </>
  );
}

const IDIOMA_PDF = { ES: "español", EN: "inglés" };

export default function InformePage() {
  const { id } = useParams();
  const user = getUser();
  const [inf, setInf] = useState(null);
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [pdf, setPdf] = useState(null); // {url, nombre, idioma}
  const [cargandoPdf, setCargandoPdf] = useState(""); // el idioma que se está generando

  useEffect(() => { getInforme(id).then(setInf).catch((e) => setError(e.message)); }, [id]);
  useEffect(() => () => { if (pdf) URL.revokeObjectURL(pdf.url); }, [pdf]);

  async function verPdf(idioma = "ES") {
    setCargandoPdf(idioma); setError("");
    try {
      const f = await descargarPdfInforme(id, idioma);
      setPdf({ url: URL.createObjectURL(f.blob), nombre: f.nombre, idioma });
    } catch (e) { setError(e.message); }
    setCargandoPdf("");
  }

  async function reintentarDrive() {
    try { const { aviso: a, ...nuevo } = await guardarInformeEnDrive(id); setInf(nuevo); setAviso(a || ""); }
    catch (e) { setAviso(e.message); }
  }

  if (error && !inf) return <p className="err">{error}</p>;
  if (!inf) return <p className="msg">Cargando…</p>;
  const [estado, pill] = ESTADO_INFORME[inf.estado];

  return (
    <div>
      <div className="page-head">
        <h1>{inf.jugador_nombre}<span className="h1-sub"> · informe{inf.version > 1 ? ` v${inf.version}` : ""}</span></h1>
        <Link href={`/informes?circuito=${inf.circuito}`}
          className="btn ghost sm">Todos los informes</Link>
      </div>

      {inf.circuito === "invitado" && (
        <p className="help">Informe de <b>invitado</b>: el tenis lo hace el entrenador y la física el preparador
          que ha elegido dirección. Lo validan dirección y el head coach de ese entrenador.</p>
      )}
      <div className="inf-cabecera">
        <FotoJugador jugadorId={inf.jugador} nombre={inf.jugador_nombre} />
        <div className="inf-resumen">
          <p><span className={`pill ${pill}`}>{estado}</span>
            <span className="eval-nota">{inf.idioma === "EN"
              ? " · a la familia se le envía en inglés; aquí y en Drive lo tienes también en español"
              : " · a la familia se le envía en español"}</span>
          </p>
          {inf.estado === "EN_CURSO" && (
            <p className="eval-nota">{inf.fisica_opcional
              ? "Cuando la evaluación de tenis esté terminada, pasa a validar (la física se suma si está hecha)."
              : "Cuando tenis y preparación física estén terminadas, pasa a validar."}</p>
          )}
          {inf.estado === "DEVUELTO" && (
            <p className="informe-nota">
              <b>Devuelto por {inf.devuelto_por_nombre} el {fecha(inf.devuelto_en)}:</b> {inf.nota_devolucion}
            </p>
          )}
          {inf.estado === "VALIDADO" && (
            <Enviado inf={inf} onCambio={(nuevo, a) => { setInf(nuevo); setAviso(a || ""); }} />
          )}
          <div className="eval-acciones">
            {/* 14/12/2026: en los dos idiomas, vaya la familia en el que vaya. */}
            {inf.tenis && Object.entries(IDIOMA_PDF).map(([idioma, nombre]) => (
              <button key={idioma} type="button" className="btn ghost" disabled={!!cargandoPdf} onClick={() => verPdf(idioma)}>
                {cargandoPdf === idioma ? `Generando PDF en ${nombre}…` : `Ver PDF en ${nombre}`}
              </button>
            ))}
            {pdf && <a className="btn ghost" href={pdf.url} download={pdf.nombre}>Descargar PDF en {IDIOMA_PDF[pdf.idioma]}</a>}
            {inf.drive_url && <a className="btn ghost" href={inf.drive_url} target="_blank" rel="noreferrer">
              {inf.drive_url_es ? "Abrir en Drive (inglés)" : "Abrir en Drive"}</a>}
            {inf.drive_url_es && <a className="btn ghost" href={inf.drive_url_es} target="_blank" rel="noreferrer">Abrir en Drive (español)</a>}
            {inf.completo && !inf.drive_url && inf.puede_validar && (
              <button type="button" className="btn ghost" onClick={reintentarDrive}>Guardar en Drive</button>
            )}
          </div>
          {aviso && <p className="err" role="alert">{aviso}</p>}
          {error && <p className="err">{error}</p>}
        </div>
      </div>

      {inf.estado === "VALIDADO" && inf.reunion && (
        <section className="card inf-reunion">
          <ReunionInforme key={`${inf.reunion.prevista}-${inf.reunion.hecha_en}`} informeId={inf.id}
            reunion={inf.reunion} onCambio={(nuevo) => setInf(nuevo)} />
        </section>
      )}

      <Partes inf={inf} user={user} />

      {inf.puede_validar && inf.estado === "PENDIENTE" && (
        <Validar inf={inf} onCambio={(nuevo, a) => { setInf(nuevo); setAviso(a || ""); }} />
      )}

      {pdf && <iframe className="inf-pdf" src={pdf.url} title={`Informe de ${inf.jugador_nombre}`} />}
    </div>
  );
}
