"use client";
import { useEffect, useState } from "react";
import ResourceCrud from "../../../components/ResourceCrud";
import { guardarReglaJugador, resource } from "../../../lib/api";
import { RESOURCES } from "../../../lib/resources";

/**
 * Quién no va a Satélites (14/12/2026: Vicent y Natalia). Es el mismo dato
 * que la casilla de la ficha y que la regla de su apartado Reglas; aquí se ven
 * todos juntos. Lo cambian dirección y el head coach de su grupo.
 */
function NoVanASatelites() {
  const [jugadores, setJugadores] = useState(null);
  const [elegido, setElegido] = useState("");
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);

  const cargar = () =>
    resource("jugadores").list("?sin_invitados=1").then(setJugadores).catch((e) => setError(e.message));
  useEffect(() => { cargar(); }, []);

  async function cambiar(id, metodo) {
    setError("");
    setGuardando(true);
    try {
      await guardarReglaJugador(id, { tipo: "satelites" }, metodo);
      setElegido("");
      await cargar();
    } catch (e) {
      setError(e.message);
    } finally {
      setGuardando(false);
    }
  }

  if (!jugadores) return error ? <p className="error">{error}</p> : null;
  const marcados = jugadores.filter((j) => j.solo_resort);
  const resto = jugadores.filter((j) => !j.solo_resort);

  return (
    <section className="card no-satelites">
      <h2>No van a Satélites</h2>
      <p className="hint">
        Solo entrenan en el Resort: el motor nunca les manda a Satélites y, si se abren,
        tienen preferencia para quedarse con pista en el Resort. A mano sí se les puede poner.
      </p>
      {error && <p className="error">{error}</p>}
      <ul className="lista-reglas">
        {marcados.map((j) => (
          <li key={j.id}>
            {j.nombre}
            <button type="button" className="btn ghost sm" disabled={guardando}
              onClick={() => cambiar(j.id, "DELETE")}>Quitar</button>
          </li>
        ))}
        {!marcados.length && <li className="hint">Nadie: todos pueden ir.</li>}
      </ul>
      <form className="fila-form" onSubmit={(e) => { e.preventDefault(); if (elegido) cambiar(elegido, "POST"); }}>
        <label>Añadir
          <select required value={elegido} onChange={(e) => setElegido(e.target.value)}>
            <option value="">— elige jugador —</option>
            {resto.map((j) => <option key={j.id} value={j.id}>{j.nombre}</option>)}
          </select>
        </label>
        <button className="btn sm" type="submit" disabled={guardando || !elegido}>Añadir</button>
      </form>
    </section>
  );
}

export default function Page() {
  return (
    <>
      <ResourceCrud config={RESOURCES.rencillas} />
      <NoVanASatelites />
    </>
  );
}
