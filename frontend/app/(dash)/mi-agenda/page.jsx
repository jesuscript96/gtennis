"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import CalendarioAusencias, { MOTIVOS_ENTRENADOR } from "../../../components/CalendarioAusencias";
import CourtCard from "../../../components/CourtCard";
import { isCentral, modeForSurface, surfaceOf } from "../../../lib/clublayout";
import {
  getMiAgenda, getMiDia, getMisSesiones, saveMiSemana,
  getMisAusencias, addMiAusencia, delMiAusencia,
  getEntrenadoresAgenda, getUser,
} from "../../../lib/api";
import { useAlDia } from "../../../lib/useAlDia";

// En el Resort, las pistas de tierra se pintan con la foto y las azules con el
// esquema; en los satélites, siempre el esquema. Igual que el cuadrante.
function modoDePista(p) {
  if (p.es_satelite || !isCentral(p.sede)) return "cancha";
  return modeForSurface(surfaceOf(p.pista));
}
const DIAS_CORTOS = ["Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"];
const fechaLarga = (iso) => {
  const d = new Date(iso);
  return `${DIAS_CORTOS[d.getDay()]} ${d.getDate()}`;
};
const fechaCorta = (iso) => {
  const d = new Date(iso);
  return `${d.getDate()}/${d.getMonth() + 1}`;
};
const MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
  "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"];
const iso = (d) => d.toISOString().slice(0, 10);

export default function MiAgenda() {
  const [semana, setSemana] = useState([]);
  // El horario habitual lo fija dirección: el entrenador y su head coach lo ven.
  const [puedeEditar, setPuedeEditar] = useState(false);
  const [hoy, setHoy] = useState(null);
  const [ausencias, setAusencias] = useState([]);
  const [nombre, setNombre] = useState("");
  const [aviso, setAviso] = useState("");
  const [error, setError] = useState("");
  const [anio, setAnio] = useState(new Date().getFullYear());
  // Dirección mira (y rellena) la agenda de cualquiera; el coach, la de los
  // entrenadores de su bloque. Sin elegir a nadie se abre la que toque por
  // defecto: la propia si la hay, y si no la del primero de la lista.
  const usuario = getUser();
  const eligeOtros = !!(usuario?.is_superadmin || usuario?.is_coach);
  const [equipo, setEquipo] = useState([]);
  const [quien, setQuien] = useState("");
  // Sus pistas: es lo primero que quiere ver al entrar. Empieza en hoy, pero
  // puede adelantarse — «¿qué tengo mañana?» es la otra pregunta obvia.
  const [sesiones, setSesiones] = useState(null);
  const [diaPista, setDiaPista] = useState(null);

  async function cargar(de = quien) {
    try {
      setError("");
      const [a, d, v] = await Promise.all([
        getMiAgenda(de), getMiDia(de), getMisAusencias(de),
      ]);
      setSemana(a.semana); setNombre(a.entrenador); setPuedeEditar(!!a.puede_editar_semana);
      setHoy(d); setAusencias(v);
    } catch (e) { setError(e.message); }
  }
  useEffect(() => {
    if (eligeOtros) getEntrenadoresAgenda().then(setEquipo).catch(() => {});
  }, [eligeOtros]);
  useEffect(() => { cargar(quien); }, [quien]);
  // Sus pistas, del día que se mire; sin día elegido, las de hoy. Si mientras
  // llegan se cambia de día o de entrenador, no se pintan las de antes.
  const mirando = useRef("");
  async function cargarPistas() {
    const clave = `${quien}|${diaPista || ""}`;
    mirando.current = clave;
    const ses = await getMisSesiones(quien, diaPista);
    if (mirando.current === clave) setSesiones(ses);
  }
  useEffect(() => {
    cargarPistas().catch((e) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [diaPista, quien]);
  // El cuadrante cambia durante el día (28/12/2026): se ve sin recargar.
  useAlDia(async () => {
    const de = quien;
    const [d] = await Promise.all([getMiDia(de), cargarPistas()]);
    if (mirando.current.startsWith(`${de}|`)) setHoy(d);
  });

  function moverDia(pasos) {
    const base = new Date(diaPista || (sesiones && sesiones.fecha) || Date.now());
    base.setDate(base.getDate() + pasos);
    setDiaPista(base.toISOString().slice(0, 10));
  }

  // Los días marcados como ausencia, para pintarlos en el calendario del año.
  const diasFuera = useMemo(() => {
    const m = new Map();
    for (const a of ausencias) {
      for (let d = new Date(a.fecha_inicio); iso(d) <= a.fecha_fin; d.setDate(d.getDate() + 1)) {
        const parte = a.ambito && a.ambito !== "DIA" ? ` (${a.ambito})` : "";
        m.set(iso(d), `${a.motivo || "Ausencia"}${parte}`);
      }
    }
    return m;
  }, [ausencias]);

  async function alternar(dia, bloque) {
    if (!puedeEditar) return;
    const next = semana.map((f) => (f.dia === dia ? { ...f, [bloque]: !f[bloque] } : f));
    setSemana(next);
    try {
      const r = await saveMiSemana(next.map(({ dia, manana, tarde }) => ({ dia, manana, tarde })), quien);
      setSemana(r.semana);
      setAviso("Jornada guardada");
      setTimeout(() => setAviso(""), 2000);
      setHoy(await getMiDia(quien));
    } catch (e) { setError(e.message); cargar(); }
  }

  async function refrescarAusencias() {
    setAusencias(await getMisAusencias(quien));
    setHoy(await getMiDia(quien));
    // La falta le quita de las pistas que ya tuviera.
    await cargarPistas();
  }

  return (
    <div className="page">
      <h1>{eligeOtros ? "Agenda" : "Mi día"}{nombre ? ` · ${nombre}` : ""}</h1>

      {eligeOtros && (
        <div className="selector-entrenador">
          <label>Entrenador
            <select value={quien} onChange={(e) => setQuien(e.target.value)}>
              <option value="">{nombre || "el primero de la lista"}</option>
              {equipo.map((e) => (
                <option key={e.id} value={e.id}>{e.nombre}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      {aviso && <p className="ok-msg">{aviso}</p>}

      {/* ---- SUS PISTAS DE HOY ---- */}
      {sesiones && (
        <section className="pistas-hoy">
          <div className="cab-pistas">
            <h2>{diaPista ? "En pista" : "Hoy en pista"}</h2>
            <div className="nav-dia">
              <button type="button" onClick={() => moverDia(-1)} aria-label="Día anterior">‹</button>
              <span>{fechaLarga(sesiones.fecha)}</span>
              <button type="button" onClick={() => moverDia(1)} aria-label="Día siguiente">›</button>
              {diaPista && (
                <button type="button" className="link-menor" onClick={() => setDiaPista(null)}>hoy</button>
              )}
            </div>
          </div>
          {!sesiones.hay_semana ? (
            <p className="hint">
              La semana del {fechaCorta(sesiones.fecha)} todavía no está montada.
            </p>
          ) : sesiones.pistas.length === 0 ? (
            <p className="hint">Ese día no tienes ninguna pista asignada.</p>
          ) : (
            <div className="court-grid mis-pistas">
              {sesiones.pistas.map((p) => (
                <CourtCard
                  key={`${p.turno}-${p.pista}`}
                  pista={{
                    label: `Pista ${p.pista}`,
                    superficie: p.superficie,
                    // Cada pista se lee suelta: si no lleva su turno encima,
                    // dos pistas seguidas parecen dos horas distintas.
                    meta: `${p.turno} · ${p.hora_inicio}–${p.hora_fin} · ${p.sede}`,
                  }}
                  players={p.jugadores}
                  coach={sesiones.entrenador}
                  mode={modoDePista(p)}
                />
              ))}
            </div>
          )}
        </section>
      )}

      {/* ---- HOY ---- */}
      {hoy && (
        <section className="card hoy">
          <h2>Hoy · {hoy.dia} {new Date(hoy.fecha).getDate()} de {MESES[new Date(hoy.fecha).getMonth()]}</h2>
          {hoy.ausente ? (
            <p className="hoy-fuera">{eligeOtros && nombre ? `${nombre} no está` : "No estás"}{hoy.motivo ? `: ${hoy.motivo}` : ""}</p>
          ) : (
            <div className="hoy-bloques">
              <span className={hoy.manana ? "bloque on" : "bloque off"}>
                Mañana {hoy.manana ? "· entrenas" : "· libre"}
              </span>
              <span className={hoy.tarde ? "bloque on" : "bloque off"}>
                Tarde {hoy.tarde ? "· entrenas" : "· libre"}
              </span>
            </div>
          )}
        </section>
      )}

      {/* ---- SEMANA ---- */}
      <section className="card">
        <h2>Horario habitual</h2>
        <p className="hint">
          {puedeEditar
            ? "Marca en qué bloques trabaja. Por defecto, mañana y tarde."
            : eligeOtros
              ? "El horario habitual lo fija dirección."
              : "Tu horario habitual lo fija dirección. Si cambia, habla con dirección; para un día suelto, márcalo en el calendario de abajo."}
        </p>
        <table className="semana-tabla">
          <thead>
            <tr><th>Día</th><th>Mañana</th><th>Tarde</th></tr>
          </thead>
          <tbody>
            {semana.filter((f) => f.dia <= 5).map((f) => (
              <tr key={f.dia} className={hoy && f.nombre === hoy.dia ? "es-hoy" : ""}>
                <td>{f.nombre}</td>
                {["manana", "tarde"].map((b) => (
                  <td key={b}>
                    {puedeEditar ? (
                      <button
                        type="button"
                        className={f[b] ? "toggle on" : "toggle off"}
                        aria-pressed={f[b]}
                        onClick={() => alternar(f.dia, b)}
                      >
                        {f[b] ? "Sí" : "No"}
                      </button>
                    ) : (
                      <span className={f[b] ? "toggle on fijo" : "toggle off fijo"}>
                        {f[b] ? "Sí" : "No"}
                      </span>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* ---- CALENDARIO ANUAL ---- */}
      <section className="card">
        <h2>Calendario del año</h2>
        <p className="hint">
          Marca los días que faltas —el día entero, un bloque o solo una
          franja— y el motor no te pondrá en pista en lo que marques. Si el
          cuadrante ya estaba hecho, se te quita de tus pistas al momento y se
          avisa a dirección para que ponga a otro.
        </p>

        <CalendarioAusencias
          fuente={{
            clave: `entrenador-${quien || "yo"}`,
            cargar: () => getMisAusencias(quien),
            crear: ({ desde, hasta, ambito, motivo, nota, horaDesde, horaHasta }) => addMiAusencia({
              fecha_inicio: desde, fecha_fin: hasta, ambito,
              motivo: [motivo.label, nota].filter(Boolean).join(" · "),
              // Solo unas horas de un día (antes, en «Disp. entrenadores»).
              ...(horaDesde || horaHasta ? { hora_desde: horaDesde || null, hora_hasta: horaHasta || null } : {}),
            }, quien),
            borrar: (a) => delMiAusencia(a.id, quien),
            describir: (a) => a.motivo,
            colorDe: () => "#7b54e0",
          }}
          motivos={MOTIVOS_ENTRENADOR}
          onCambio={refrescarAusencias}
        />

        <div className="anio-nav">
          <button className="btn-sm" onClick={() => setAnio(anio - 1)}>←</button>
          <strong>{anio}</strong>
          <button className="btn-sm" onClick={() => setAnio(anio + 1)}>→</button>
        </div>
        <div className="anio">
          {MESES.map((m, mi) => (
            <div key={mi} className="mes">
              <div className="mes-nombre">{m}</div>
              <div className="mes-dias">
                {Array.from({ length: new Date(anio, mi + 1, 0).getDate() }, (_, i) => {
                  const f = `${anio}-${String(mi + 1).padStart(2, "0")}-${String(i + 1).padStart(2, "0")}`;
                  const fuera = diasFuera.get(f);
                  return (
                    <span key={f} className={fuera ? "dia fuera" : "dia"} title={fuera || f}>
                      {i + 1}
                    </span>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
