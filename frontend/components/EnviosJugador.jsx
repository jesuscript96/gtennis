"use client";

// Contactos y envíos de un jugador (18/12/2026): a quién van sus informes y sus
// calendarios. Lo elige también su entrenador, que no ve los correos ni los
// teléfonos: solo si están puestos. Quien lleva la ficha, además, los cambia.

import { useEffect, useState } from "react";
import { getEnviosJugador, guardarEnviosJugador } from "../lib/api";

const QUE = [["informes_a", "Informes de rendimiento"], ["calendarios_a", "Calendarios de torneos"]];
const DE = [
  ["padres", "Los padres", [["email", "Correo", "email"], ["email_2", "Segundo correo", "email"], ["telefono", "Teléfono", "tel"]]],
  ["jugador", "El jugador", [["email_jugador", "Correo", "email"], ["telefono_jugador", "Teléfono", "tel"]]],
];

function Contactos({ d, guardar, ocupado }) {
  const [f, setF] = useState(d.contactos);
  useEffect(() => setF(d.contactos), [d.contactos]);
  const cambios = Object.fromEntries(Object.entries(f).filter(([k, v]) => v.trim() !== d.contactos[k]).map(([k, v]) => [k, v.trim()]));
  return (
    <form className="envios-contactos" noValidate onSubmit={(e) => { e.preventDefault(); guardar(cambios); }}>
      {DE.map(([k, titulo, campos]) => (
        <fieldset key={k}>
          <legend>{titulo}</legend>
          {campos.map(([campo, label, tipo]) => (
            <label key={campo}>{label}
              <input type={tipo} value={f[campo]} onChange={(e) => setF({ ...f, [campo]: e.target.value })} />
            </label>
          ))}
        </fieldset>
      ))}
      {Object.keys(cambios).length > 0 && (
        <button type="submit" className="btn sm" disabled={ocupado}>{ocupado ? "Guardando…" : "Guardar los contactos"}</button>
      )}
    </form>
  );
}

/** Si quien mira no puede elegir (no es su jugador), no sale nada. */
export default function EnviosJugador({ id, abierto = false }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [ocupado, setOcupado] = useState(false);
  useEffect(() => { setD(null); getEnviosJugador(id).then(setD).catch(() => {}); }, [id]);
  if (!d) return null;

  async function guardar(datos) {
    setOcupado(true); setError(""); setMsg("");
    try { setD(await guardarEnviosJugador(id, datos)); setMsg("Guardado."); }
    catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }
  // Lo que se ha elegido y no tiene correo: no sale, y no se manda a otro.
  const falta = QUE.flatMap(([campo, que]) => ["padres", "jugador"]
    .filter((k) => (d[campo] === "AMBOS" || d[campo] === k.toUpperCase()) && !d.hay[k].correo)
    .map((k) => ({ que, k })));
  const sin = ["padres", "jugador"].filter((k) => falta.some((x) => x.k === k));

  return (
    <details className="ficha-deportiva envios" open={abierto}>
      <summary>Contactos y envíos{sin.length > 0 && <span className="marca-baja">Falta un correo</span>}</summary>
      <div className="fila-form">
        {QUE.map(([campo, titulo]) => (
          <label key={campo}>{titulo}
            <select value={d[campo]} disabled={ocupado} onChange={(e) => guardar({ [campo]: e.target.value })}>
              {d.opciones.map((o) => <option key={o.v} value={o.v}>{o.nombre}</option>)}
            </select>
          </label>
        ))}
      </div>
      {sin.map((k) => (
        <p key={k} className="hint">
          Falta el correo {k === "padres" ? "de los padres" : "del jugador"}: mientras no esté, ahí no llega nada
          {d.contactos ? "." : ". Lo ponen su head coach, dirección o Administración."}
        </p>
      ))}
      {d.contactos ? <Contactos d={d} guardar={guardar} ocupado={ocupado} /> : (
        <p className="hint">
          {DE.map(([k, titulo]) => `${titulo}: ${d.hay[k].correo ? "con correo" : "sin correo"} y ${d.hay[k].telefono ? "con teléfono" : "sin teléfono"}`).join(" · ")}
        </p>
      )}
      {error && <p className="error">{error}</p>}
      {msg && <p className="ok-msg" role="status">{msg}</p>}
    </details>
  );
}
