"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { asignarInvitado, getInformesInvitados } from "../lib/api";
import { ESTADO_INFORME, abrirParte, textoParte } from "../lib/informes";
import { fmtLarga } from "../lib/torneos";

// Informes de invitados (01/12/2026). Dirección decide, cuando quiere, que se
// evalúe a un invitado: elige el entrenador que hace el tenis (cualquiera) y el
// preparador que hace la física. El informe lleva las dos partes y lo validan
// dirección y el head coach de ese entrenador.

const FILTROS = [["marcha", "En evaluación"], ["dias", "Estos días"], ["todos", "Todos"]];

function enDias(iso, dias) {
  if (!iso) return false;
  const d = (new Date(`${iso}T12:00:00`) - new Date()) / 86400000;
  return Math.abs(d) <= dias;
}

function pasa(j, filtro) {
  if (filtro === "marcha") return !!(j.evaluador || j.preparador || j.informe);
  if (filtro === "dias") return j.visitas.hoy || enDias(j.visitas.proxima, 14) || enDias(j.visitas.ultima, 7);
  return true;
}

/** Cuándo viene: hoy, la próxima visita o la última. */
function textoVisitas(v) {
  if (v.hoy) return ["Hoy está aquí", "ok"];
  if (v.proxima) return [`Viene el ${fmtLarga(v.proxima)}`, "pend"];
  if (v.ultima) return [`Última visita: ${fmtLarga(v.ultima)}`, "gris"];
  return ["Sin visitas", "gris"];
}

function Quien({ etiqueta, actual, opciones, onCambiar, guardando }) {
  const lista = actual && !opciones.some((u) => u.id === actual.id) ? [...opciones, actual] : opciones;
  return (
    <label className="inf-asignado">
      {etiqueta}:
      <select value={actual?.id || ""} disabled={guardando}
        onChange={(e) => onCambiar(e.target.value ? Number(e.target.value) : null)}>
        <option value="">Sin asignar</option>
        {lista.map((u) => <option key={u.id} value={u.id}>{u.nombre}</option>)}
      </select>
    </label>
  );
}

function Parte({ j, parte, titulo }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const inf = j.informe;
  const p = inf?.[parte === "tenis" ? "tenis" : "fisica"];
  const [texto, pill] = textoParte(p, inf?.devuelto_partes.includes(parte));
  const asignado = parte === "tenis" ? j.evaluador : j.preparador;
  return (
    <span className="inf-parte">
      <span className="inf-parte-nombre">{titulo}</span>
      <span className={`pill ${pill}`}>{texto}</span>
      {(p || asignado) && (
        <button type="button" className="btn ghost sm"
          onClick={() => abrirParte(router, j.id, parte, p?.id).catch((e) => setError(e.message))}>
          {p ? "Abrir" : "Evaluar"}
        </button>
      )}
      {error && <span className="err">{error}</span>}
    </span>
  );
}

function Fila({ j, datos, asignar, guardando }) {
  const [visita, pillVisita] = textoVisitas(j.visitas);
  const est = j.informe && ESTADO_INFORME[j.informe.estado];
  return (
    <li className="card inf-fila">
      <div className="inf-fila-cab">
        <span className="eval-lista-nombre">{j.nombre}</span>
        {j.edad != null && <span className="eval-lista-meta">{j.edad} años</span>}
        {!j.foto && (j.evaluador || j.informe) && <span className="pill gris" title="Sin foto para el informe">sin foto</span>}
        <span className={`pill ${pillVisita}`}>{visita}</span>
      </div>
      <div className="inf-fila-partes">
        <Quien etiqueta="Entrenador (tenis)" actual={j.evaluador} opciones={datos.entrenadores} guardando={guardando}
          onCambiar={(id) => asignar(j.id, { entrenador: id })} />
        <Quien etiqueta="Preparador (física)" actual={j.preparador} opciones={datos.preparadores} guardando={guardando}
          onCambiar={(id) => asignar(j.id, { preparador: id })} />
      </div>
      {(j.evaluador || j.preparador || j.informe) && (
        <div className="inf-fila-partes">
          <Parte j={j} parte="tenis" titulo="Tenis" />
          <Parte j={j} parte="fisico" titulo="Físico" />
        </div>
      )}
      <div className="inf-fila-pie">
        {j.informe ? (
          <>
            <span className={`pill ${est[1]}`}>{est[0]}</span>
            <Link href={`/informes/${j.informe.id}`} className="btn sm">Ver informe</Link>
          </>
        ) : <span className="eval-nota">{j.evaluador || j.preparador ? "Aún sin empezar." : "Sin evaluación."}</span>}
        {j.ultimo && (
          <Link href={`/informes/${j.ultimo.id}`} className="inf-ultimo">
            Último validado: {fmtLarga(j.ultimo.fecha)}
          </Link>
        )}
      </div>
    </li>
  );
}

export default function InvitadosInformes({ jugadorInicial }) {
  const [datos, setDatos] = useState(null);
  const [filtro, setFiltro] = useState(null);
  const [soloId, setSoloId] = useState(jugadorInicial ? Number(jugadorInicial) : null);
  const [busca, setBusca] = useState("");
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);

  useEffect(() => { getInformesInvitados().then(setDatos).catch((e) => setError(e.message)); }, []);

  async function asignar(jugador, partes) {
    setError(""); setGuardando(true);
    try { setDatos(await asignarInvitado(jugador, partes)); }
    catch (e) { setError(e.message); }
    finally { setGuardando(false); }
  }

  // Se abre en los que se están evaluando; si no hay, en los que vienen estos
  // días. Luego se queda en el que esté, aunque al asignar cambien las cuentas.
  useEffect(() => {
    if (!datos || filtro) return;
    const hay = (k) => datos.jugadores.some((j) => pasa(j, k));
    setFiltro(hay("marcha") ? "marcha" : hay("dias") ? "dias" : "todos");
  }, [datos, filtro]);

  if (!datos) return error ? <p className="err">{error}</p> : <p className="msg">Cargando…</p>;

  const cuenta = Object.fromEntries(FILTROS.map(([k]) => [k, datos.jugadores.filter((j) => pasa(j, k)).length]));
  const actual = filtro || "todos";
  const q = busca.trim().toLowerCase();
  const solo = soloId && datos.jugadores.find((j) => j.id === soloId);
  const lista = solo ? [solo]
    : datos.jugadores.filter((j) => pasa(j, actual) && (!q || j.nombre.toLowerCase().includes(q)));

  return (
    <>
      <p className="help">
        Elige a qué invitados se evalúa y quién: el <b>entrenador</b> hace el tenis (puede ser cualquiera) y
        el <b>preparador</b>, la física. Les llega un aviso y lo tienen en sus Evaluaciones. Cuando las dos
        partes están terminadas, el informe pasa a validar: lo validan <b>dirección</b> y el <b>head coach</b> de
        ese entrenador, que también puede enviarlo a la familia. No hay ciclo de 90 días: si más adelante
        se le vuelve a evaluar, se abre un informe nuevo.
      </p>
      {solo ? (
        <div className="inf-filtros">
          <button type="button" className="btn ghost sm" onClick={() => setSoloId(null)}>Ver todos los invitados</button>
        </div>
      ) : (
        <div className="inf-filtros">
          <input className="eval-busca" type="search" placeholder="Buscar invitado"
            value={busca} onChange={(e) => setBusca(e.target.value)} />
          <div className="tabs-inv">
            {FILTROS.map(([k, t]) => (
              <button key={k} type="button" className={`chip${actual === k ? " on" : ""}`} onClick={() => setFiltro(k)}>
                {t} · {cuenta[k]}
              </button>
            ))}
          </div>
        </div>
      )}
      {error && <p className="err" role="alert">{error}</p>}
      {lista.length === 0 ? <p className="msg">{datos.jugadores.length ? "Nadie con ese filtro." : "No hay invitados."}</p> : (
        <ul className="inf-lista">
          {lista.map((j) => <Fila key={j.id} j={j} datos={datos} asignar={asignar} guardando={guardando} />)}
        </ul>
      )}
    </>
  );
}
