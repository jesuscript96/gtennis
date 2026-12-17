"use client";

import { useState } from "react";
import { reunionInforme } from "../lib/api";
import { fmtLarga } from "../lib/torneos";
import { confirmar } from "../lib/preguntar";

/** «sáb 12 dic a las 18:00» a partir de la hora local que manda el servidor. */
export function cuandoReunion(iso) {
  return iso ? `${fmtLarga(iso.slice(0, 10))} a las ${iso.slice(11, 16)}` : "";
}

/** Cómo va la reunión, en una etiqueta: [texto, clase de la píldora]. */
export function estadoReunion(r) {
  if (!r) return null;
  if (r.hecha_en) return ["Reunión hecha", "ok"];
  if (r.prevista) return [`Reunión: ${cuandoReunion(r.prevista)}`, "pend"];
  return ["Falta fijar la reunión", "pend"];
}

/** La reunión del entrenador con el jugador para comentarle su informe
 * validado (02/12/2026): el entrenador pone el día y la hora y, cuando la ha
 * hecho, lo confirma; hasta entonces no se envía a la familia (salvo que lo
 * envíe dirección o el head coach). `onCambio` recibe el informe actualizado. */
export default function ReunionInforme({ informeId, reunion, onCambio, titulo = true }) {
  const [fecha, setFecha] = useState(reunion.prevista ? reunion.prevista.slice(0, 16) : "");
  const [editando, setEditando] = useState(!reunion.prevista);
  const [confirmando, setConfirmando] = useState(false);
  const [nota, setNota] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");

  async function hacer(datos) {
    setOcupado(true); setError("");
    try {
      const inf = await reunionInforme(informeId, datos);
      onCambio(inf);
      const r = inf.reunion || {};
      setFecha(r.prevista ? r.prevista.slice(0, 16) : "");
      setEditando(!r.prevista);
      setConfirmando(false); setNota("");
    } catch (e) { setError(e.message); }
    setOcupado(false);
  }

  const de = reunion.entrenador ? ` (${reunion.es_mia ? "tú" : reunion.entrenador})` : "";
  return (
    <div className="reunion">
      {titulo && <h3 className="reunion-titulo">Reunión con el jugador{de}</h3>}
      {reunion.hecha_en ? (
        <>
          <p className="eval-nota">
            <b>Hecha.</b> Confirmada el {fmtLarga(reunion.hecha_en.slice(0, 10))}
            {reunion.hecha_por ? ` por ${reunion.hecha_por}` : ""}.
            {reunion.nota && <> «{reunion.nota}»</>}
          </p>
          {reunion.puede && (
            <div className="eval-acciones">
              <button type="button" className="btn ghost sm" disabled={ocupado}
                onClick={async () => (await confirmar("¿Marcar la reunión como no hecha?")) && hacer({ hecha: false })}>
                No se hizo: deshacer
              </button>
            </div>
          )}
        </>
      ) : (
        <>
          <p className="eval-nota">
            {reunion.prevista
              ? <>Prevista para el <b>{cuandoReunion(reunion.prevista)}</b>.</>
              : "Todavía no tiene fecha."}
            {" "}Cuando esté hecha y confirmada, el informe se puede enviar a la familia.
          </p>
          {reunion.puede && (
            <>
              {editando ? (
                <div className="reunion-fila">
                  <input type="datetime-local" value={fecha} aria-label="Día y hora de la reunión"
                    onChange={(e) => setFecha(e.target.value)} />
                  <button type="button" className="btn sm" disabled={ocupado || !fecha}
                    onClick={() => hacer({ cuando: fecha })}>
                    Guardar fecha
                  </button>
                  {reunion.prevista && (
                    <button type="button" className="btn ghost sm" disabled={ocupado}
                      onClick={() => { setEditando(false); setFecha(reunion.prevista.slice(0, 16)); }}>
                      Cancelar
                    </button>
                  )}
                </div>
              ) : !confirmando && (
                <div className="eval-acciones">
                  <button type="button" className="btn sm" disabled={ocupado} onClick={() => setConfirmando(true)}>
                    Reunión hecha
                  </button>
                  <button type="button" className="btn ghost sm" disabled={ocupado} onClick={() => setEditando(true)}>
                    Cambiar fecha
                  </button>
                  <button type="button" className="btn ghost sm" disabled={ocupado} onClick={() => hacer({ cuando: null })}>
                    Quitar fecha
                  </button>
                </div>
              )}
              {editando && !confirmando && (
                <button type="button" className="btn ghost sm reunion-sin-fecha" disabled={ocupado}
                  onClick={() => setConfirmando(true)}>
                  Ya la he hecho
                </button>
              )}
              {confirmando && (
                <div className="reunion-confirmar">
                  <label>
                    Nota (opcional)
                    <input type="text" maxLength={300} value={nota} placeholder="Por ejemplo: vino con su madre"
                      onChange={(e) => setNota(e.target.value)} />
                  </label>
                  <div className="reunion-fila">
                    <button type="button" className="btn sm" disabled={ocupado}
                      onClick={() => hacer({ hecha: true, nota })}>
                      {ocupado ? "Guardando…" : "Confirmar que está hecha"}
                    </button>
                    <button type="button" className="btn ghost sm" disabled={ocupado} onClick={() => setConfirmando(false)}>
                      Cancelar
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </>
      )}
      {error && <p className="err">{error}</p>}
    </div>
  );
}
