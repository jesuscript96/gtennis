"use client";

// Contactos y envíos (18/12/2026): los correos y teléfonos de los padres y del
// jugador, y a quién van sus informes y sus calendarios. Cada uno ve a los
// jugadores de los que puede elegir. El entrenador no ve los correos ni los
// teléfonos, solo si están puestos; quien lleva la ficha, además, los cambia.

import { useEffect, useState } from "react";
import { getEnvios, guardarEnviosJugador } from "../../../lib/api";
import { A_QUIEN } from "../../../lib/envios";
import useFiltro from "../../../lib/useFiltro";

const CIRCUITO = { alto_rendimiento: "Alto rendimiento", tardes: "Competición de tardes", invitado: "Invitados" };
const QUE = [["informes_a", "Informes"], ["calendarios_a", "Calendarios de torneos"]];
const DE = [
  ["padres", "Padres", [["email", "Correo", "email"], ["email_2", "Segundo correo", "email"], ["telefono", "Teléfono", "tel"], ["telefono_2", "Segundo teléfono", "tel"]]],
  ["jugador", "Jugador", [["email_jugador", "Correo", "email"], ["telefono_jugador", "Teléfono", "tel"]]],
];

// Lo elegido y sin correo: no sale, y no se manda a otro en su lugar.
const leFalta = (j) => ["padres", "jugador"].filter((k) => !j.hay[k].correo
  && QUE.some(([campo]) => j[campo] === "AMBOS" || j[campo] === k.toUpperCase()));
const FILTROS = [
  { v: "", label: "Todos", si: () => true },
  { v: "falta", label: "Falta un correo", si: (j) => leFalta(j).length > 0 },
  { v: "jugador", label: "Algo va al jugador", si: (j) => QUE.some(([campo]) => j[campo] !== "PADRES") },
];
const llano = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

function puestos(j, [k, , campos]) {
  if (j.contactos) return campos.map(([c]) => j.contactos[c]).filter(Boolean).join(" · ") || "sin poner";
  const { correo, telefono } = j.hay[k];
  return correo && telefono ? "con correo y teléfono" : correo ? "con correo, sin teléfono" : telefono ? "con teléfono, sin correo" : "sin poner";
}

function Contactos({ j, guardar, ocupado, onCerrar }) {
  const [f, setF] = useState(j.contactos);
  const cambios = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v.trim()]).filter(([k, v]) => v !== j.contactos[k]));
  return (
    <form className="envios-contactos" noValidate
      onSubmit={async (e) => { e.preventDefault(); if (!Object.keys(cambios).length || await guardar(cambios)) onCerrar(); }}>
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
      <div className="env-botones">
        <button type="submit" className="btn sm" disabled={ocupado}>{ocupado ? "Guardando…" : "Guardar"}</button>
        <button type="button" className="btn ghost sm" onClick={onCerrar}>Cancelar</button>
      </div>
    </form>
  );
}

function Fila({ j, onGuardado }) {
  const [abierto, setAbierto] = useState(false);
  const [error, setError] = useState("");
  const [guardado, setGuardado] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  async function guardar(datos) {
    setOcupado(true); setError(""); setGuardado(false);
    try { onGuardado(await guardarEnviosJugador(j.jugador, datos)); setGuardado(true); return true; }
    catch (e) { setError(e.message); return false; }
    finally { setOcupado(false); }
  }
  return (
    <li className="env-fila">
      <div className="wa-quien">
        <b>{j.nombre}</b>
        {j.entrenador && <div className="muted">{j.entrenador}</div>}
      </div>
      {QUE.map(([campo, titulo]) => (
        <label key={campo} className="env-que">{titulo}
          <select value={j[campo]} disabled={ocupado} aria-label={`${titulo} de ${j.nombre}`}
            onChange={(e) => guardar({ [campo]: e.target.value })}>
            {A_QUIEN.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
      ))}
      <div className="env-contactos">
        {DE.map((x) => <div key={x[0]}><span className="muted">{x[1]}:</span> {puestos(j, x)}</div>)}
        {leFalta(j).map((k) => (
          <span key={k} className="pill no" title="Mientras no esté, ahí no llega nada">
            Falta el correo {k === "padres" ? "de los padres" : "del jugador"}
          </span>
        ))}
        {j.contactos && !abierto && (
          <button type="button" className="link-mas" onClick={() => { setAbierto(true); setGuardado(false); }}
            aria-label={`Cambiar los contactos de ${j.nombre}`}>Cambiar</button>
        )}
        {guardado && <span className="ok-msg" role="status">Guardado.</span>}
      </div>
      {abierto && <div className="env-ancho"><Contactos j={j} guardar={guardar} ocupado={ocupado} onCerrar={() => { setAbierto(false); setError(""); }} /></div>}
      {error && <p className="err env-ancho" role="alert">{error}</p>}
    </li>
  );
}

export default function ContactosPage() {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [circuito, setCircuito] = useFiltro("contactos_circuito", "", (v) => v === "" || v in CIRCUITO);
  const [filtro, setFiltro] = useFiltro("contactos_que", "", (v) => FILTROS.some((x) => x.v === v));
  const [q, setQ] = useState("");
  useEffect(() => { getEnvios().then(setD).catch((e) => setError(e.message)); }, []);
  // Al guardar, la fila se queda donde está aunque ya no encaje en el filtro.
  const [vistas, setVistas] = useState(null);
  const circuitos = Object.keys(CIRCUITO).filter((c) => d?.some((j) => j.circuito === c));
  const elCircuito = circuitos.includes(circuito) ? circuito : "";
  useEffect(() => {
    if (!d) return;
    const { si } = FILTROS.find((x) => x.v === filtro);
    setVistas(new Set(d.filter((j) => (!elCircuito || j.circuito === elCircuito) && si(j)
      && llano(j.nombre).includes(llano(q))).map((j) => j.jugador)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [d === null, elCircuito, filtro, q]);

  const delCircuito = (d || []).filter((j) => !elCircuito || j.circuito === elCircuito);
  const filas = d && vistas ? d.filter((j) => vistas.has(j.jugador)) : null;
  const cambia = d?.some((j) => j.contactos);
  return (
    <>
      <div className="page-head"><h1>Contactos y envíos</h1></div>
      <p className="help">
        Elige a quién van los informes y los calendarios de torneos de cada jugador, por correo y por WhatsApp. Se guarda al elegir.
        Si a quien se le envía le falta el correo, no se manda a otro.
        {d?.length > 0 && !cambia && " Los correos y teléfonos los ponen su head coach, dirección y Administración."}
      </p>
      {error && <p className="err">{error}</p>}
      {!filas ? !error && <p className="msg">Cargando…</p> : d.length === 0 ? (
        <p className="msg">No gestionas a ningún jugador que reciba informes o calendarios.</p>
      ) : (
        <>
          <div className="toolbar correos-toolbar">
            {circuitos.length > 1 && (
              <select value={elCircuito} onChange={(e) => setCircuito(e.target.value)} aria-label="Circuito">
                <option value="">Todos los jugadores ({d.length})</option>
                {circuitos.map((c) => <option key={c} value={c}>{CIRCUITO[c]} ({d.filter((j) => j.circuito === c).length})</option>)}
              </select>
            )}
            <select value={filtro} onChange={(e) => setFiltro(e.target.value)} aria-label="Cuáles">
              {FILTROS.map((x) => <option key={x.v} value={x.v}>{x.label} ({delCircuito.filter(x.si).length})</option>)}
            </select>
            <input className="search" placeholder="Buscar jugador…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          {filas.length ? (
            <ul className="card env-lista">
              {filas.map((j) => (
                <Fila key={j.jugador} j={j}
                  onGuardado={(n) => setD((v) => v.map((x) => (x.jugador === n.jugador ? { ...x, ...n } : x)))} />
              ))}
            </ul>
          ) : <p className="msg">Nadie con ese filtro.</p>}
        </>
      )}
    </>
  );
}
