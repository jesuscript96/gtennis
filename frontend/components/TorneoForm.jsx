"use client";

import { useEffect, useState } from "react";
import { getTorneosEntrenadores } from "../lib/api";
import { CATEGORIAS, SUPERFICIES } from "../lib/torneos";
import { nivelTorneos } from "../lib/perms";

const VACIO = {
  nombre: "", circuito: "", nivel: "", superficie: "", categorias: [], lugar: "", fecha_inicio: "", fecha_fin: "",
  cierre_inscripcion: "", fecha_borrado: "", qualy_inicio: "", qualy_fin: "", solo_fines_semana: false, estado: "POR_VALIDAR", acompanantes: [], acompanante_nota: "", notas: "",
};

// Alta y edición de un torneo. `inicial` = el torneo a editar (o nada para
// crear). `circuitos` = los que ya existen, para la lista desplegable.
export default function TorneoForm({ inicial, circuitos = [], onGuardar, onCancelar, guardando, error }) {
  // Lo que da de alta un head coach queda por validar; dirección lo puede dar
  // de alta validado. Al editar, cualquier head coach lo valida aquí
  // (14/12/2026).
  const direccion = nivelTorneos() === "direccion";
  const [f, setF] = useState(() => ({
    ...VACIO, ...(!inicial && direccion ? { estado: "VALIDADO" } : {}), ...(inicial || {}), cierre_inscripcion: inicial?.cierre_inscripcion || "",
    fecha_borrado: inicial?.fecha_borrado || "",
    qualy_inicio: inicial?.qualy_inicio || "", qualy_fin: inicial?.qualy_fin || "",
  }));
  const [entrenadores, setEntrenadores] = useState([]);
  useEffect(() => {
    // La misma lista que el desplegable «Acompaña» del calendario: todos los
    // entrenadores activos, no solo los del grupo de quien da el alta.
    getTorneosEntrenadores().then(setEntrenadores).catch(() => {});
  }, []);

  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  function toggleCategoria(c) {
    setF((s) => ({
      ...s,
      categorias: s.categorias.includes(c) ? s.categorias.filter((x) => x !== c) : [...s.categorias, c],
    }));
  }
  function toggleAcomp(id) {
    setF((s) => ({
      ...s,
      acompanantes: s.acompanantes.includes(id) ? s.acompanantes.filter((x) => x !== id) : [...s.acompanantes, id],
    }));
  }
  function submit(e) {
    e.preventDefault();
    const body = {
      ...f, cierre_inscripcion: f.cierre_inscripcion || null, fecha_borrado: f.fecha_borrado || null,
      qualy_inicio: f.qualy_inicio || null, qualy_fin: f.qualy_fin || null,
    };
    // Si no hay fecha fin, el torneo dura un día.
    if (!body.fecha_fin) body.fecha_fin = body.fecha_inicio;
    onGuardar(body);
  }

  return (
    <form className="card torneo-form" onSubmit={submit}>
      <div className="form-grid">
        <label className="field col-2"><span>Nombre del torneo</span>
          <input required value={f.nombre} onChange={set("nombre")} placeholder="Ej. ITF J60 La Nucía" />
        </label>
        <label className="field"><span>Circuito</span>
          <input list="circuitos" value={f.circuito} onChange={set("circuito")} placeholder="ITF Junior, MARCA, TTK Warriors…" />
          <datalist id="circuitos">{circuitos.map((c) => <option key={c} value={c} />)}</datalist>
        </label>
        <label className="field"><span>Nivel</span>
          <input value={f.nivel || ""} onChange={set("nivel")} placeholder="M15, M25, J30… (si el nombre lo dice, se pone solo)" />
        </label>
        <label className="field"><span>Superficie</span>
          <select value={f.superficie || ""} onChange={set("superficie")}>
            <option value="">— sin decir —</option>
            {SUPERFICIES.map((s) => <option key={s.codigo} value={s.codigo}>{s.nombre} ({s.ayuda})</option>)}
          </select>
        </label>
        <label className="field"><span>Lugar</span>
          <input value={f.lugar} onChange={set("lugar")} placeholder="Ciudad o club" />
        </label>
        <label className="field"><span>Estado</span>
          <select value={f.estado} onChange={set("estado")}>
            <option value="POR_VALIDAR">Por validar</option>
            {(inicial || direccion) && <option value="VALIDADO">Validado</option>}
            <option value="CANCELADO">Cancelado</option>
          </select>
        </label>
        <label className="field"><span>Empieza</span>
          <input type="date" required value={f.fecha_inicio} onChange={set("fecha_inicio")} />
        </label>
        <label className="field"><span>Termina</span>
          <input type="date" value={f.fecha_fin} min={f.fecha_inicio} onChange={set("fecha_fin")} />
        </label>
        <label className="field"><span>Cierre de inscripción</span>
          <input type="date" value={f.cierre_inscripcion} onChange={set("cierre_inscripcion")} />
        </label>
        <label className="field"><span>Fecha límite de borrado</span>
          <input type="date" value={f.fecha_borrado} max={f.fecha_fin || f.fecha_inicio || undefined}
            onChange={set("fecha_borrado")} />
          <small className="muted">Último día para borrar a un jugador inscrito.</small>
        </label>
        <label className="field"><span>Previa desde (si tiene clasificación)</span>
          <input type="date" value={f.qualy_inicio} max={f.fecha_inicio || undefined} onChange={set("qualy_inicio")} />
        </label>
        <label className="field"><span>Previa hasta</span>
          <input type="date" value={f.qualy_fin} min={f.qualy_inicio || undefined} max={f.fecha_inicio || undefined}
            onChange={set("qualy_fin")} />
        </label>
        <label className="field check-campo">
          <input type="checkbox" checked={!!f.solo_fines_semana}
            onChange={(e) => setF((s) => ({ ...s, solo_fines_semana: e.target.checked }))} />
          <span>Solo se juega en fin de semana</span>
        </label>
        <div className="field col-3"><span>Categorías (marca todas las que tenga; sin ninguna, no hay límite de edad)</span>
          <div className="chips-acomp">
            {CATEGORIAS.map((c) => (
              <button type="button" key={c.codigo}
                className={`chip-acomp${f.categorias.includes(c.codigo) ? " on" : ""}`}
                onClick={() => toggleCategoria(c.codigo)}>{c.nombre} <span className="muted">{c.sub}</span></button>
            ))}
          </div>
          <small className="muted">Se apuntan los de esas categorías y los más pequeños, según los años que cumplen en el año del torneo.</small>
        </div>
        <div className="field col-2"><span>Entrenadores que acompañan (puedes marcar varios)</span>
          <div className="chips-acomp">
            {entrenadores.map((e) => (
              <button type="button" key={e.id}
                className={`chip-acomp${f.acompanantes.includes(e.id) ? " on" : ""}`}
                onClick={() => toggleAcomp(e.id)}>{e.nombre}</button>
            ))}
          </div>
        </div>
        <label className="field col-2"><span>Nota sobre el acompañante (si no es un entrenador de la lista)</span>
          <input value={f.acompanante_nota} onChange={set("acompanante_nota")} placeholder="Ej. van solos · acompaña un padre · Ricardo" />
        </label>
        <label className="field col-3"><span>Notas (viaje, alojamiento, logística…)</span>
          <textarea rows={3} value={f.notas} onChange={set("notas")} />
        </label>
      </div>
      {error && <p className="err">{error}</p>}
      <div className="form-acciones">
        {onCancelar && <button type="button" className="btn ghost" onClick={onCancelar}>Cancelar</button>}
        <button className="btn" disabled={guardando}>{guardando ? "Guardando…" : inicial?.id ? "Guardar cambios" : "Crear torneo"}</button>
      </div>
    </form>
  );
}
