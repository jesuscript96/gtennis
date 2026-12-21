"use client";

// Mandar el calendario de torneos a la familia de un solo jugador, entrene
// ahora o esté de baja (16/12/2026, Iván). Va en su página de Torneos y solo lo
// ven quienes pueden: su head coach y dirección. Debajo, cuándo se le mandó por
// última vez y quién, para no mandarlo dos veces.

import { useEffect, useState } from "react";
import { descargarPdfTorneosJugador, getCalendarioJugador, mandarCalendarioJugador } from "../lib/api";
import { PERIODO_INICIAL } from "./PeriodoPdf";
import EstadoWhatsApp from "./EstadoWhatsApp";
import { correoDe, filasVacias, otraFila } from "../lib/envios";
import { MESES } from "../lib/torneos";

const hora = (iso) => new Date(iso).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function Vista({ id, onCerrar, onMandado }) {
  const [c, setC] = useState(null);
  const [para, setPara] = useState([]);
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    getCalendarioJugador(id).then((x) => {
      setC(x);
      setPara(x.destinatarios.length ? x.destinatarios : filasVacias(x.calendarios_a));
    }).catch((e) => setError(e.message));
  }, [id]);

  const correos = para.map((d) => d.email.trim()).filter(Boolean);
  // Alto rendimiento (21/12/2026): con WhatsApp va por ahí y el correo solo si no le llega.
  const porWa = c?.canal === "WHATSAPP";

  async function mandar() {
    setOcupado(true); setError("");
    try { await mandarCalendarioJugador(id, para); onMandado(porWa ? "por WhatsApp" : `a ${correos.join(" y ")}`); }
    catch (e) { setError(e.message); setOcupado(false); }
  }
  async function pdf() {
    try {
      const f = await descargarPdfTorneosJugador(id, c.idioma, PERIODO_INICIAL);
      const url = URL.createObjectURL(f.blob);
      Object.assign(document.createElement("a"), { href: url, download: f.nombre }).click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e.message); }
  }

  return (
    <div className="overlay" onClick={onCerrar}>
      <div className="modal modal-correo" role="dialog" aria-modal="true" aria-label="Mandar el calendario" onClick={(e) => e.stopPropagation()}>
        {!c ? (
          <>
            <p className={error ? "err" : "msg"}>{error || "Cargando…"}</p>
            <div className="actions"><button className="btn ghost" onClick={onCerrar}>Cerrar</button></div>
          </>
        ) : (
          <>
            <h2>{c.asunto}</h2>
            <div className="correo-meta">
              <div><span className="muted">Para</span>
                <div className="correo-para">
                  {para.map((d, i) => (
                    <input key={i} type="email" placeholder={d.quien === "Jugador" ? "correo del jugador" : "correo de la familia"} value={d.email} aria-label={d.quien === "Jugador" ? "Correo del jugador" : "Correo de la familia"}
                      onChange={(e) => setPara(para.map((x, k) => (k === i ? { ...x, email: e.target.value } : x)))} />
                  ))}
                  {otraFila(c.calendarios_a, para) && (
                    <button type="button" className="link-mas" onClick={() => setPara([...para, otraFila(c.calendarios_a, para)])}>+ otro correo</button>
                  )}
                </div>
              </div>
              <div><span className="muted">Respuestas a</span> {c.responder_a.join(", ") || "—"}</div>
              <div><span className="muted">Idioma</span> {c.idioma === "EN" ? "inglés" : "español"} · <span className="mc-adj">Adjunto</span>{" "}
                <button type="button" className="link-mas" onClick={pdf}>PDF con el calendario</button></div>
            </div>
            {porWa && (
              <p className="eval-nota">Va por WhatsApp con este mismo calendario en PDF. El correo de arriba solo sale si el WhatsApp no le llega.</p>
            )}
            {!porWa && !c.destinatarios.length && (
              <p className="aviso-correo">{c.nombre} no tiene puesto el {correoDe(c.calendarios_a)}. El que escribas se queda guardado en su ficha.</p>
            )}
            {c.por_confirmar > 0 && (
              <p className="aviso-correo">
                Lleva {c.por_confirmar === 1 ? "1 torneo" : `${c.por_confirmar} torneos`} sin el visto bueno final (jugador sin confirmar o torneo
                por validar): saldrá{c.por_confirmar === 1 ? "" : "n"} como «Por confirmar». Si ya está decidido, confírmalo o valídalo antes en el calendario.
              </p>
            )}
            {c.mes_por_validar && (
              <p className="aviso-correo">
                Su correo de {MESES[Number(c.mes_por_validar.slice(5, 7)) - 1]} sigue por validar en «Correos a familias». Si mandas este,
                allí dale a «No enviar» para que no le lleguen los dos.
              </p>
            )}
            {!c.correo_activo && <p className="aviso-correo">El envío por correo no está configurado en este servidor: no saldrá.</p>}
            <EstadoWhatsApp w={c.whatsapp} canal={c.canal} />
            <iframe className="correo-html" title="Vista previa del correo" srcDoc={c.html} sandbox="" />
            {error && <p className="err">{error}</p>}
            <div className="actions">
              <button className="btn ghost" onClick={onCerrar}>Cancelar</button>
              <button className="btn" disabled={ocupado || (!correos.length && !porWa) || !c.n_torneos} onClick={mandar}>
                {ocupado ? "Mandando…" : "Mandar ahora"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/** `info`: lo que trae la página del jugador en `calendario`; null = no puede mandarlo. */
export default function MandarCalendario({ id, info, onCambio }) {
  const [abierto, setAbierto] = useState(false);
  const [aviso, setAviso] = useState("");
  if (!info) return null;
  const u = info.ultimo;
  return (
    <div className="mc">
      <button className="btn" disabled={!info.n_torneos} onClick={() => { setAviso(""); setAbierto(true); }}
        title={`Solo a su familia o a él, según lo elegido en su ficha: sus torneos de ${info.meses}, con el PDF y las normas`}>
        Mandar el calendario…
      </button>
      <p className="mc-nota" aria-live="polite">
        {aviso ? <span className="ok-msg">{aviso}</span>
          : !info.n_torneos ? `Sin torneos en ${info.meses}: apúntale antes a alguno.`
          : !u ? "Todavía no se le ha mandado ninguno."
          : u.envio_error ? <span className="err">El último no salió: {u.envio_error}</span>
          : u.estado === "ENVIADO" ? `Último: ${hora(u.cuando)}${u.por ? `, ${u.por}` : ""}`
          : `Saliendo: lo ha mandado ${u.por || "alguien"}`}
      </p>
      {abierto && (
        <Vista id={id} onCerrar={() => setAbierto(false)}
          onMandado={(adonde) => {
            setAbierto(false);
            setAviso(`Sale en el próximo minuto ${adonde}.`);
            onCambio?.();
          }} />
      )}
    </div>
  );
}
