"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getJugadoresTestsFisicos } from "../../../../lib/api";
import { dm, num, tonoNota } from "../../../../lib/fisico";

/** Físico › Tests y movilidad (17/12/2026): los de Alto rendimiento con lo
 * último de cada uno. El nombre abre su ficha física, donde se meten los
 * tests (cada 3 meses) y las valoraciones de movilidad. */
export default function JugadoresFisicoPage() {
  const [lista, setLista] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => { getJugadoresTestsFisicos().then(setLista).catch((e) => setError(e.message)); }, []);

  if (error) return <p className="err">{error}</p>;
  const busca = q.trim().toLowerCase();
  const filas = (lista || []).filter((j) => !busca || j.nombre.toLowerCase().includes(busca));

  return (
    <div className="fis">
      <div className="page-head">
        <h1>Tests y movilidad</h1>
        <input className="eval-busca" type="search" placeholder="Buscar jugador" value={q}
          onChange={(e) => setQ(e.target.value)} />
      </div>
      <p className="help">
        Jugadores de Alto rendimiento. Entra en uno para meter sus tests físicos y su valoración de movilidad y ver
        cómo evolucionan, junto con sus lesiones. De momento es un informe interno: no va a las familias.
      </p>
      <div className="card fis-scroll">
        <table className="data fis-tabla">
          <thead>
            <tr><th>Jugador</th><th>Últimos tests</th><th>Movilidad</th><th>Ahora</th><th>Lesiones</th><th>Días sin entr.</th></tr>
          </thead>
          <tbody>
            {!lista && <tr><td className="msg" colSpan={6}>Cargando…</td></tr>}
            {filas.map((j) => (
              <tr key={j.id}>
                <td data-label="Jugador"><Link href={`/fisico/jugadores/${j.id}`}>{j.nombre}</Link></td>
                <td data-label="Últimos tests">{j.ultimos_tests ? dm(j.ultimos_tests) : <span className="res-nada">—</span>}</td>
                <td data-label="Movilidad">
                  {j.ultima_movilidad
                    ? <><span className={`res-chip ${tonoNota(j.nota_movilidad)}`}>{num(j.nota_movilidad)}</span> {dm(j.ultima_movilidad)}</>
                    : <span className="res-nada">—</span>}
                </td>
                <td data-label="Ahora">
                  {j.lesion_abierta
                    ? <Link href={`/fisico/lesiones/${j.lesion_abierta.id}`} className="res-chip bad">{j.lesion_abierta.descripcion}</Link>
                    : <span className="res-nada">Entrena</span>}
                </td>
                <td data-label="Lesiones">{j.lesiones || <span className="res-nada">0</span>}</td>
                <td data-label="Días sin entrenar">{j.dias_sin_entrenar || <span className="res-nada">0</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
