"use client";

// Cambio de horario por fechas (22/12/2026): del día X al día Y el alumno
// entrena con otro horario y al acabar vuelve solo al habitual. Lo ponen
// dirección y los head coaches; el entrenador lo ve.

import { useCallback, useEffect, useState } from "react";
import { borrarCambioHorario, getCambiosHorario, guardarCambioHorario } from "../lib/api";
import { confirmar } from "../lib/preguntar";
import { fechaTxt } from "./NoDisponibles";
import { bloqueHabitual } from "./PanelTurnos";

const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"];
const NO = "NO";
const BLOQUES = ["manana", "tarde"];
const cerrado = (dia, bloque) => bloque === "tarde" && (dia === 2 || dia === 5);

const iso = (f) =>
  `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}-${String(f.getDate()).padStart(2, "0")}`;
const deIso = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const mas = (s, n) => { const f = deIso(s); f.setDate(f.getDate() + n); return iso(f); };

/** {día de la semana: [fechas]} de un rango, sin los domingos. */
function fechasPorDia(desde, hasta) {
  const out = new Map();
  if (!desde || !hasta || hasta < desde) return out;
  for (let f = desde, i = 0; f <= hasta && i < 366; f = mas(f, 1), i++) {
    const dia = (deIso(f).getDay() + 6) % 7;
    if (dia < 6) out.set(dia, [...(out.get(dia) || []), f]);
  }
  return out;
}

function valorHabitual(jugador, turnos, dia, bloque) {
  const b = bloqueHabitual(jugador, turnos, dia, bloque);
  if (b.tipo === "no") return NO;
  return b.tipo === "franja" ? String(b.turno.id) : "";
}

const valorFila = (f, bloque) =>
  f[`entrena_${bloque}`] === false ? NO : String(f[`turno_${bloque}`] || "");

function Formulario({ jugador, turnos, cambio, onListo, onCerrar }) {
  const hoy = iso(new Date());
  const [desde, setDesde] = useState(cambio?.fecha_inicio || mas(hoy, 1));
  const [hasta, setHasta] = useState(cambio?.fecha_fin || mas(hoy, 7));
  const [nota, setNota] = useState(cambio?.nota || "");
  // Solo lo que se ha tocado; lo demás se lee de su horario habitual.
  const [puesto, setPuesto] = useState(() => Object.fromEntries(
    (cambio?.dias || []).flatMap((f) => BLOQUES.map((b) => [`${f.dia}-${b}`, valorFila(f, b)]))));
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");

  const porDia = fechasPorDia(desde, hasta);
  const dias = [...porDia.keys()].sort((a, b) => a - b);
  const opciones = {
    manana: turnos.filter((t) => ["M1", "M2"].includes(t.codigo)),
    tarde: turnos.filter((t) => ["T1", "T2"].includes(t.codigo)),
  };
  const valor = (dia, b) => puesto[`${dia}-${b}`] ?? valorHabitual(jugador, turnos, dia, b);
  const distinto = (dia) => BLOQUES.some((b) =>
    !cerrado(dia, b) && valor(dia, b) !== valorHabitual(jugador, turnos, dia, b));
  // Lo que tienen en común todos los días, para el desplegable de arriba.
  const comun = (b) => {
    const v = new Set(dias.filter((d) => !cerrado(d, b)).map((d) => valor(d, b)));
    return v.size === 1 ? [...v][0] : "VARIOS";
  };
  const poner = (ds, b, v) => setPuesto((p) => ({
    ...p, ...Object.fromEntries(ds.filter((d) => !cerrado(d, b)).map((d) => [`${d}-${b}`, v])),
  }));

  async function guardar() {
    setError("");
    if (!dias.length) { setError("Elige unas fechas con algún día de entrenamiento."); return; }
    if (!dias.some(distinto)) { setError("Ese es su horario habitual: cambia algún día."); return; }
    setOcupado(true);
    try {
      const r = await guardarCambioHorario({
        jugador: jugador.id, fecha_inicio: desde, fecha_fin: hasta, nota: nota.trim(),
        dias: dias.map((dia) => {
          const fila = { dia };
          for (const b of BLOQUES) {
            const v = valor(dia, b);
            fila[`entrena_${b}`] = v !== NO;
            fila[`turno_${b}`] = v && v !== NO ? Number(v) : null;
          }
          return fila;
        }),
      }, cambio?.id);
      onListo(r);
    } catch (e) { setError(e.message); setOcupado(false); }
  }

  const selector = (v, b, cambiar, etiqueta, varios = false) => (
    <select value={v} aria-label={etiqueta} disabled={ocupado}
      className={v === NO ? "no-entrena" : ""} onChange={(e) => cambiar(e.target.value)}>
      {varios && v === "VARIOS" && <option value="VARIOS" disabled>según el día</option>}
      <option value="">la que salga</option>
      {opciones[b].map((t) => <option key={t.id} value={t.id}>{t.codigo}</option>)}
      <option value={NO}>no entrena</option>
    </select>
  );

  return (
    <div className="form-cambio-horario">
      <div className="fila-form">
        <label>Desde
          <input type="date" value={desde} min={cambio && cambio.fecha_inicio < hoy ? undefined : hoy}
            onChange={(e) => { setDesde(e.target.value); if (hasta < e.target.value) setHasta(e.target.value); }} />
        </label>
        <label>Hasta (incluido)
          <input type="date" value={hasta} min={desde || hoy} onChange={(e) => setHasta(e.target.value)} />
        </label>
      </div>

      {dias.length > 0 && (
        <table className="tabla-dias">
          <thead><tr><th>Día</th><th>Mañana</th><th>Tarde</th><th /></tr></thead>
          <tbody>
            {dias.length > 1 && (
              <tr className="todos">
                <td>Todos</td>
                {BLOQUES.map((b) => (
                  <td key={b}>
                    {dias.some((d) => !cerrado(d, b))
                      && selector(comun(b), b, (v) => poner(dias, b, v),
                        `Todos los días, ${b === "manana" ? "mañana" : "tarde"}`, true)}
                  </td>
                ))}
                <td />
              </tr>
            )}
            {dias.map((d) => {
              const fechas = porDia.get(d);
              return (
                <tr key={d} className={distinto(d) ? "excepcion" : ""}>
                  <td>
                    <span className="largo">{DIAS[d]}</span>
                    <span className="corto">{DIAS[d].slice(0, 3)}</span>
                    <small className="ch-fechas">
                      {fechas.slice(0, 3).map((f) => fechaTxt(f).split(" ")[1]).join(", ")}
                      {fechas.length > 3 ? "…" : ""}
                    </small>
                  </td>
                  {BLOQUES.map((b) => (
                    <td key={b}>
                      {cerrado(d, b) ? <span className="cerrado">cerrado</span>
                        : selector(valor(d, b), b, (v) => poner([d], b, v),
                          `${DIAS[d]}, ${b === "manana" ? "mañana" : "tarde"}`)}
                    </td>
                  ))}
                  <td>{distinto(d) && <span className="tag-distinto">cambia</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <label className="ch-nota">Nota (opcional)
        <input value={nota} maxLength={200} onChange={(e) => setNota(e.target.value)}
          placeholder="Vacaciones del colegio…" />
      </label>
      {error && <p className="error">{error}</p>}
      <div className="acciones-horario">
        <button type="button" className="btn sm" disabled={ocupado} onClick={guardar}>
          {ocupado ? "Guardando…" : "Guardar cambio de horario"}
        </button>
        <button type="button" className="btn ghost sm" disabled={ocupado} onClick={onCerrar}>Cancelar</button>
      </div>
    </div>
  );
}

export default function CambiosHorario({ jugador, turnos, puedeCambiar, onCambio }) {
  const [lista, setLista] = useState(null);
  const [abierto, setAbierto] = useState(null); // "nuevo" o el id que se edita
  const [aviso, setAviso] = useState("");
  const [error, setError] = useState("");

  const cargar = useCallback(async () => {
    try { setLista(await getCambiosHorario(jugador.id)); } catch (e) { setError(e.message); }
  }, [jugador.id]);
  useEffect(() => { setAbierto(null); setAviso(""); cargar(); }, [cargar]);

  async function listo(c) {
    setAbierto(null); setError("");
    setAviso(c.dias_cerrados.length
      ? `Guardado. El cuadrante del ${c.dias_cerrados.map(fechaTxt).join(" y del ")} ya está cerrado: ese día cámbialo a mano.`
      : "Guardado. Cada día entra en el cuadrante cuando se genera, a las 19:00 del día anterior (el sábado, el viernes a las 16:30).");
    await cargar();
    onCambio?.();
  }

  async function quitar(c) {
    if (!await confirmar(
      `¿Quitar el cambio de horario del ${fechaTxt(c.fecha_inicio)} al ${fechaTxt(c.fecha_fin)}? Vuelve a su horario habitual.`,
      { si: "Quitar" })) return;
    setError(""); setAviso("");
    try { await borrarCambioHorario(c.id); await cargar(); onCambio?.(); } catch (e) { setError(e.message); }
  }

  const texto = (f, b) => {
    const v = valorFila(f, b);
    if (v === NO) return "no entrena";
    return turnos.find((t) => String(t.id) === v)?.codigo || "la que salga";
  };
  const hoy = iso(new Date());

  return (
    <div className="cambios-horario">
      {aviso && <p className="ok-msg">{aviso}</p>}
      {error && <p className="error">{error}</p>}
      {(lista || []).map((c) => (abierto === c.id ? (
        <Formulario key={c.id} jugador={jugador} turnos={turnos} cambio={c}
          onListo={listo} onCerrar={() => setAbierto(null)} />
      ) : (
        <div key={c.id} className="cambio-horario">
          <div className="ch-cab">
            <b>Del {fechaTxt(c.fecha_inicio)} al {fechaTxt(c.fecha_fin)}</b>
            {c.fecha_inicio <= hoy && <span className="tag-distinto">ahora</span>}
            {puedeCambiar && (
              <span className="ch-botones">
                <button type="button" className="btn ghost sm"
                  onClick={() => { setAviso(""); setAbierto(c.id); }}>Editar</button>
                <button type="button" className="btn ghost sm" onClick={() => quitar(c)}>Quitar</button>
              </span>
            )}
          </div>
          <ul>
            {c.dias.map((f) => (
              <li key={f.dia}>
                <span>{DIAS[f.dia].slice(0, 3)}</span> mañana: {texto(f, "manana")}
                {!cerrado(f.dia, "tarde") && ` · tarde: ${texto(f, "tarde")}`}
              </li>
            ))}
          </ul>
          {(c.nota || c.creado_por_nombre) && (
            <p className="hint">{[c.nota, c.creado_por_nombre && `Lo puso ${c.creado_por_nombre}`].filter(Boolean).join(" · ")}</p>
          )}
        </div>
      )))}
      {abierto === "nuevo" ? (
        <Formulario jugador={jugador} turnos={turnos} onListo={listo} onCerrar={() => setAbierto(null)} />
      ) : (<>
        {lista && !lista.length && !puedeCambiar && <p className="hint">Ninguno.</p>}
        {puedeCambiar && !abierto && (
          <button type="button" className="btn ghost sm" disabled={!lista || !turnos.length}
            onClick={() => { setAviso(""); setAbierto("nuevo"); }}>+ Cambio de horario</button>
        )}
      </>)}
    </div>
  );
}
