"use client";

// Pistas no disponibles (21/12/2026): una pista que un día, en una franja o
// el día entero, no se puede usar (las rápidas del Resort, ocupadas por el
// club algunos lunes; o una pista que no se usa porque llueve). El motor no
// pone a nadie y el cuadrante la pinta en gris. Las marcan dirección,
// Administración y los head coaches.

import { useState } from "react";
import { crearNoDisponibles, recolocarNoDisponibles } from "../lib/api";
import { preguntar } from "../lib/preguntar";

export const MOTIVOS = [
  ["OCUPADA", "Ocupada por el club"],
  ["LLUVIA", "Lluvia"],
  ["MANTENIMIENTO", "Mantenimiento"],
  ["OTRO", "Otro"],
];

const DIAS_SEM = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"];
export function fechaTxt(iso) {
  const [y, m, d] = String(iso).split("-").map(Number);
  const f = new Date(y, m - 1, d);
  return `${DIAS_SEM[(f.getDay() + 6) % 7]} ${d}/${m}`;
}

/** {`${pista}_${turno}`: cierre} para un día; el de día entero, en todas sus franjas. */
export function mapaNoDisponibles(lista, turnos) {
  const out = {};
  for (const c of lista || []) {
    for (const t of turnos || []) {
      if (c.turno == null || c.turno === t.id) out[`${c.pista}_${t.id}`] ||= c;
    }
  }
  return out;
}

export function tituloNoDisponible(c) {
  if (!c) return "";
  const cuando = c.turno_codigo ? `en ${c.turno_codigo}` : "todo el día";
  return [`No disponible ${cuando}: ${c.motivo_txt.toLowerCase()}`, c.nota,
    c.creada_por_nombre ? `Lo marcó ${c.creada_por_nombre}` : ""].filter(Boolean).join(" · ");
}

/** Lo que se pinta dentro de una pista cerrada. Con `onAbrir`, se puede quitar. */
export function EtiquetaNoDisponible({ c, onAbrir }) {
  if (!c) return null;
  return (
    <div className="nd-tag" title={tituloNoDisponible(c)}>
      <span>🚫 {c.motivo_txt}{c.nota ? ` · ${c.nota}` : ""}</span>
      {onAbrir && (
        <button type="button" className="nd-abrir" aria-label="Volver a abrir la pista"
          title={c.turno_codigo ? "Volver a abrirla en esta franja" : "Volver a abrirla (todo el día)"}
          onClick={(e) => { e.stopPropagation(); onAbrir(c); }}
          onPointerDown={(e) => e.stopPropagation()} draggable={false}>Abrir</button>
      )}
    </div>
  );
}

/** Tras cerrar pistas con gente puesta: se pregunta si se recolocan y se
 *  dice cómo ha quedado. Devuelve la respuesta del servidor o null. */
export async function preguntarRecolocar(afectados, ids) {
  if (!afectados?.length) return null;
  const lista = afectados.map((a) => `${fechaTxt(a.fecha)} ${a.turno_codigo} · pista ${a.pista_numero} (${a.sede}): `
    + `${a.jugadores.join(", ")}${a.entrenador ? `, con ${a.entrenador}` : ""}`);
  const si = await preguntar({
    titulo: "En esa pista ya hay gente puesta",
    texto: "Si los recolocas, cada pista se muda entera, con su entrenador, a otra libre de la misma franja "
      + "(primero en el mismo sitio). El resto del cuadrante no se toca y se puede deshacer.",
    lista,
    opciones: [
      { valor: true, texto: "Recolocarlos" },
      { valor: false, texto: "Dejarlos como están", tipo: "ghost" },
    ],
  });
  if (si !== true) return null;
  const r = await recolocarNoDisponibles(ids);
  const lineas = [
    ...r.movidas.map((m) => `${fechaTxt(m.fecha)} ${m.turno_codigo}: de la pista ${m.pista_numero} a la ${m.a_pista_numero} (${m.a_sede})`),
    ...r.sin_sitio.map((m) => `${fechaTxt(m.fecha)} ${m.turno_codigo}, pista ${m.pista_numero}: no se han movido, ${m.motivo}.`),
  ];
  await preguntar({
    titulo: r.sin_sitio.length ? "No se ha podido recolocar a todos" : "Recolocados",
    texto: r.sin_sitio.length ? "Los que no se han movido siguen en la pista cerrada: muévelos a mano." : "",
    lista: lineas,
    opciones: [{ valor: true, texto: "Aceptar" }],
  });
  return r;
}

/** Formulario para cerrar pistas: varias pistas, varios días y las franjas
 *  (ninguna marcada = el día entero). */
export function FormNoDisponible({ sedes, turnos, fechas: fechasIni = [], pistas: pistasIni = [],
  fijarFechas = false, onHecho, onCancelar }) {
  const [pistas, setPistas] = useState(pistasIni);
  const [fechas, setFechas] = useState(fechasIni);
  const [nueva, setNueva] = useState("");
  const [franjas, setFranjas] = useState([]);
  const [motivo, setMotivo] = useState("OCUPADA");
  const [nota, setNota] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const alternar = (lista, set, v) => set(lista.includes(v) ? lista.filter((x) => x !== v) : [...lista, v]);
  function anadirFecha() {
    if (nueva && !fechas.includes(nueva)) setFechas([...fechas, nueva].sort());
    setNueva("");
  }

  async function guardar(e) {
    e.preventDefault();
    setError(null);
    const todas = nueva && !fechas.includes(nueva) ? [...fechas, nueva] : fechas;
    if (!pistas.length) return setError("Elige al menos una pista.");
    if (!todas.length) return setError("Elige al menos un día.");
    setBusy(true);
    try {
      const r = await crearNoDisponibles({ pistas, fechas: todas, turnos: franjas, motivo, nota });
      await preguntarRecolocar(r.afectados, r.creados.map((c) => c.id));
      onHecho?.(r);
      if (!fijarFechas) { setFechas([]); setNueva(""); }
      setNota("");
    } catch (err) {
      setError(String(err.message || err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="form-nd" onSubmit={guardar}>
      <div className="bloque-ambitos">
        <span className="etiqueta">Pistas</span>
        {(sedes || []).filter((s) => s.pistas?.length).map((s) => (
          <div key={s.id} className="chips-ambito" aria-label={s.nombre}>
            <span className="nd-sede">{s.nombre}</span>
            {s.pistas.map((p) => (
              <label key={p.id} className={`chip-ambito${pistas.includes(p.id) ? " activo" : ""}`}>
                <input type="checkbox" checked={pistas.includes(p.id)}
                  onChange={() => alternar(pistas, setPistas, p.id)} />
                P{p.numero}{p.superficie === "RESINA" ? " · resina" : ""}
              </label>
            ))}
          </div>
        ))}
      </div>

      <div className="bloque-ambitos">
        <span className="etiqueta">Días</span>
        <div className="chips-ambito">
          {fechas.map((f) => (
            <span key={f} className="chip-ambito activo">
              {fechaTxt(f)}
              {!fijarFechas && (
                <button type="button" className="nd-quitar" aria-label={`Quitar ${fechaTxt(f)}`}
                  onClick={() => setFechas(fechas.filter((x) => x !== f))}>×</button>
              )}
            </span>
          ))}
          {!fijarFechas && (
            <span className="nd-nueva">
              <input type="date" value={nueva} onChange={(e) => setNueva(e.target.value)}
                aria-label="Día" />
              <button type="button" className="btn ghost sm" disabled={!nueva} onClick={anadirFecha}>
                Añadir día
              </button>
            </span>
          )}
        </div>
      </div>

      <div className="bloque-ambitos">
        <span className="etiqueta">Franjas</span>
        <div className="chips-ambito">
          <label className={`chip-ambito${franjas.length === 0 ? " activo" : ""}`}>
            <input type="checkbox" checked={franjas.length === 0} onChange={() => setFranjas([])} />
            Todo el día
          </label>
          {(turnos || []).map((t) => (
            <label key={t.id} className={`chip-ambito${franjas.includes(t.id) ? " activo" : ""}`}>
              <input type="checkbox" checked={franjas.includes(t.id)}
                onChange={() => alternar(franjas, setFranjas, t.id)} />
              {t.codigo} {String(t.hora_inicio).slice(0, 5)}-{String(t.hora_fin).slice(0, 5)}
            </label>
          ))}
        </div>
      </div>

      <div className="fila-form">
        <label>
          Motivo
          <select value={motivo} onChange={(e) => setMotivo(e.target.value)}>
            {MOTIVOS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
          </select>
        </label>
        <label className="crece">
          Nota (opcional)
          <input type="text" value={nota} maxLength={200} onChange={(e) => setNota(e.target.value)}
            placeholder="Por ejemplo: clase del club" />
        </label>
      </div>

      {error && <p className="err">{error}</p>}
      <div className="pregunta-botones">
        {onCancelar && <button type="button" className="btn ghost" onClick={onCancelar}>Cancelar</button>}
        <button type="submit" className="btn" disabled={busy}>
          {busy ? "Guardando…" : "Marcar como no disponible"}
        </button>
      </div>
    </form>
  );
}

/** La misma ventana que las preguntas de la app, con el formulario dentro. */
export function VentanaNoDisponible({ titulo, onCerrar, ...props }) {
  return (
    <div className="pregunta-fondo" onClick={(e) => { if (e.target === e.currentTarget) onCerrar(); }}>
      <div className="pregunta-caja nd-caja" role="dialog" aria-modal="true" aria-label={titulo}>
        <h3>{titulo}</h3>
        <FormNoDisponible {...props} onCancelar={onCerrar} />
      </div>
    </div>
  );
}
