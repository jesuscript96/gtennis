"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { abrirLesion, getJugadoresTestsFisicos, getLesiones, getUser } from "../../../lib/api";
import { dm, hoyIso } from "../../../lib/fisico";

/** Físico › Lesiones (17/12/2026). Cada lesión de Alto rendimiento: las abre
 * una falta por lesión (o el equipo físico a mano), el fisio las especifica y
 * acaban el día que el jugador vuelve a entrenar. Head coaches y entrenadores
 * ven las de sus jugadores. */

const FILTROS = [
  ["abiertas", "Siguen lesionados"],
  ["por_especificar", "Por especificar"],
  ["", "Todas"],
];

function Abrir({ onCerrar }) {
  const router = useRouter();
  const [jugadores, setJugadores] = useState(null);
  const [datos, setDatos] = useState({ jugador: "", fecha_inicio: hoyIso(), nota: "" });
  const [error, setError] = useState("");
  useEffect(() => { getJugadoresTestsFisicos().then(setJugadores).catch((e) => setError(e.message)); }, []);
  const guardar = async (e) => {
    e.preventDefault();
    try {
      const l = await abrirLesion({ ...datos, jugador: Number(datos.jugador) });
      router.push(`/fisico/lesiones/${l.id}`);
    } catch (err) { setError(err.message); }
  };
  return (
    <div className="overlay" onClick={onCerrar}>
      <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={guardar}>
        <h2>Abrir una lesión</h2>
        <p className="help">Para lo que no ha llegado como falta: le duele pero sigue entrenando, o se lesionó fuera.
          No avisa a nadie.</p>
        <label className="field"><span>Jugador</span>
          <select required value={datos.jugador} onChange={(e) => setDatos({ ...datos, jugador: e.target.value })}>
            <option value="">{jugadores ? "Elige…" : "Cargando…"}</option>
            {(jugadores || []).map((j) => <option key={j.id} value={j.id}>{j.nombre}</option>)}
          </select>
        </label>
        <label className="field"><span>Desde</span>
          <input type="date" required value={datos.fecha_inicio}
            onChange={(e) => setDatos({ ...datos, fecha_inicio: e.target.value })} />
        </label>
        <label className="field"><span>Nota (opcional)</span>
          <textarea rows={2} value={datos.nota} onChange={(e) => setDatos({ ...datos, nota: e.target.value })} />
        </label>
        {error && <p className="err">{error}</p>}
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onCerrar}>Cancelar</button>
          <button className="btn" disabled={!datos.jugador}>Abrir y especificar</button>
        </div>
      </form>
    </div>
  );
}

export default function LesionesPage() {
  // El fisio entra a lo que tiene que especificar; los entrenadores, a quién sigue lesionado.
  const [filtro, setFiltro] = useState(() => (getUser()?.equipo_fisico ? "por_especificar" : "abiertas"));
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [abriendo, setAbriendo] = useState(false);

  useEffect(() => {
    setDatos(null);
    getLesiones({ estado: filtro }).then(setDatos).catch((e) => setError(e.message));
  }, [filtro]);

  if (error) return <p className="err">{error}</p>;
  const busca = q.trim().toLowerCase();
  const lista = (datos?.results || []).filter((l) => !busca || l.jugador.nombre.toLowerCase().includes(busca)
    || (l.descripcion || "").toLowerCase().includes(busca));

  return (
    <div className="fis">
      <div className="page-head">
        <h1>Lesiones</h1>
        {datos?.equipo_fisico && <button type="button" className="btn" onClick={() => setAbriendo(true)}>Abrir una lesión</button>}
      </div>
      <p className="help">
        Cuando un entrenador apunta una falta por <b>lesión</b> de un jugador de Alto rendimiento, aquí aparece una
        lesión por especificar y le llega un aviso al fisio. Las faltas siguientes del mismo jugador se suman a la
        misma lesión. Acaba cuando vuelve a entrenar: con «Ha vuelto» en su falta o con «Ya entrena» aquí.
      </p>
      <div className="res-cifras fis-cifras" role="group" aria-label="Filtrar lesiones">
        {FILTROS.map(([k, t]) => (
          <button key={k || "todas"} type="button" className={`res-cifra${k === "por_especificar" ? " bad" : ""}${filtro === k ? " on" : ""}`}
            aria-pressed={filtro === k} onClick={() => setFiltro(k)}>
            <b>{datos ? datos[k || "total"] : "…"}</b>
            <span>{t}</span>
          </button>
        ))}
        <input className="eval-busca" type="search" placeholder="Buscar jugador o lesión" value={q}
          onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card">
        <table className="data fis-tabla">
          <thead>
            <tr><th>Jugador</th><th>Lesión</th><th>Desde</th><th>Vuelve</th><th>Días sin entrenar</th><th>Apuntada por</th></tr>
          </thead>
          <tbody>
            {!datos && <tr><td className="msg" colSpan={6}>Cargando…</td></tr>}
            {datos && lista.length === 0 && <tr><td className="msg" colSpan={6}>Ninguna.</td></tr>}
            {lista.map((l) => (
              <tr key={l.id}>
                <td data-label="Jugador"><Link href={`/fisico/lesiones/${l.id}`}>{l.jugador.nombre}</Link></td>
                <td data-label="Lesión">
                  {l.estado === "POR_ESPECIFICAR"
                    ? <span className="res-chip bad">Por especificar</span>
                    : l.descripcion}
                </td>
                <td data-label="Desde">{dm(l.fecha_inicio)}</td>
                <td data-label="Vuelve">{l.fecha_alta ? dm(l.fecha_alta) : <span className="res-chip pend">Sigue</span>}</td>
                <td data-label="Días sin entrenar">{l.dias_sin_entrenar}</td>
                <td data-label="Apuntada por">{l.creada_por || (l.origen === "HISTORICO" ? "Faltas anteriores" : "—")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {abriendo && <Abrir onCerrar={() => setAbriendo(false)} />}
    </div>
  );
}
