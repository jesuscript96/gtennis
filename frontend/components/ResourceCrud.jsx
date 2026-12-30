"use client";

import { useEffect, useMemo, useState } from "react";
import { resource } from "../lib/api";
import { canWrite } from "../lib/perms";
import { getUser } from "../lib/api";
import { avisar, confirmar } from "../lib/preguntar";

function emptyValue(fl) {
  if (fl.type === "bool") return false;
  if (fl.type === "mfk" || fl.type === "multiselect") return [];
  return "";
}

function defaults(fields) {
  const f = {};
  for (const fl of fields) f[fl.name] = fl.default ?? emptyValue(fl);
  return f;
}

// Campos que aplican en este momento: `soloCrear` desaparece al editar y
// `soloEditar` no sale al crear.
// `ve(usuario)`: el campo solo sale a quien puede cambiarlo (10/11/2026: lo
// que se ve, funciona).
function camposDe(fields, editando) {
  const u = getUser();
  return fields.filter((fl) =>
    (editando ? !fl.soloCrear : !fl.soloEditar) && (!fl.ve || fl.ve(u)));
}

function toBody(fields, form) {
  const body = {};
  for (const fl of fields) {
    let v = form[fl.name];
    if (fl.type === "bool") v = !!v;
    else if (fl.type === "number" || fl.type === "fk") v = v === "" || v == null ? null : Number(v);
    else if (fl.type === "mfk") v = Array.isArray(v) ? v.map(Number) : [];
    else if (fl.type === "multiselect") v = Array.isArray(v) ? v : [];
    else if (fl.type === "select") v = v === "" || v == null ? null : fl.numeric ? Number(v) : v;
    else if (fl.type === "time" || fl.type === "date") v = v === "" || v == null ? null : v;
    body[fl.name] = v;
  }
  return body;
}

export default function ResourceCrud({ config }) {
  const api = useMemo(() => resource(config.endpoint), [config.endpoint]);
  const writable = useMemo(() => canWrite(config.endpoint), [config.endpoint]);
  // Quien puede dar de alta sin poder cambiar ni borrar (p. ej. una incidencia).
  const creable = useMemo(() => (config.crear ? config.crear(getUser()) : writable), [config, writable]);
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [filtros, setFiltros] = useState({});
  const [fkOptions, setFkOptions] = useState({});
  const [filterOptions, setFilterOptions] = useState({});
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState({});
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState(null);

  async function load(filtrosAhora = filtros) {
    setLoading(true);
    setError(null);
    try {
      const p = new URLSearchParams(config.listParams);
      if (config.search && search) p.set("search", search);
      for (const f of config.filters || []) {
        const v = filtrosAhora[f.name];
        if (v !== undefined && v !== "" && v !== false) p.set(f.name, v === true ? (f.value ?? "1") : v);
      }
      const q = p.toString();
      setItems(await api.list(q ? `?${q}` : ""));
    } catch (e) {
      setError(String(e.message || e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // load fk option lists
    const fks = config.fields.filter((f) => f.type === "fk" || f.type === "mfk");
    Promise.all(
      fks.map((f) => resource(f.endpoint).list().then((rows) => [f.name, rows]).catch(() => [f.name, []]))
    ).then((pairs) => setFkOptions(Object.fromEntries(pairs)));
    const filtrosFk = (config.filters || []).filter((f) => f.type === "fk");
    Promise.all(
      filtrosFk.map((f) => resource(f.endpoint).list().then((rows) => [f.name, rows]).catch(() => [f.name, []]))
    ).then((pairs) => setFilterOptions(Object.fromEntries(pairs)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [config.endpoint]);

  // Los filtros recargan solos: obligar a pulsar "Buscar" después de elegir
  // una escuela es un paso que nadie entiende.
  function cambiarFiltro(nombre, valor) {
    const siguiente = { ...filtros, [nombre]: valor };
    setFiltros(siguiente);
    load(siguiente);
  }

  function openNew() {
    setEditing(null);
    setForm(defaults(camposDe(config.fields, false)));
    setFormError(null);
    setOpen(true);
  }
  function openEdit(row) {
    setEditing(row);
    const f = {};
    for (const fl of camposDe(config.fields, true)) f[fl.name] = row[fl.name] ?? emptyValue(fl);
    setForm(f);
    setFormError(null);
    setOpen(true);
  }

  async function save(e) {
    e.preventDefault();
    setSaving(true);
    setFormError(null);
    try {
      const body = toBody(camposDe(config.fields, !!editing), form);
      if (editing) await api.update(editing.id, body);
      else await api.create(body);
      setOpen(false);
      await load();
    } catch (err) {
      setFormError(String(err.message || err));
    } finally {
      setSaving(false);
    }
  }

  async function remove(row) {
    if (!await confirmar(`¿Eliminar este ${config.singular}?`)) return;
    try {
      await api.remove(row.id);
      await load();
    } catch (e) {
      avisar(String(e.message || e));
    }
  }

  return (
    <div>
      <div className="page-head">
        <h1>{config.title}</h1>
        {creable
          ? <button className="btn" onClick={openNew}>+ Nuevo</button>
          : <span className="pill no" title="Tu rol solo puede consultar este recurso">Solo lectura</span>}
      </div>

      {config.help && <p className="help">{config.help}</p>}

      {(config.search || config.filters) && (
        <div className="toolbar">
          {config.search && (
            <>
              <input
                className="search"
                placeholder="Buscar…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && load()}
              />
              <button className="btn ghost sm" onClick={() => load()}>Buscar</button>
            </>
          )}
          {(config.filters || []).map((f) => (
            f.type === "bool" ? (
              <label key={f.name} className="check filtro-check">
                <input
                  type="checkbox"
                  checked={!!filtros[f.name]}
                  onChange={(e) => cambiarFiltro(f.name, e.target.checked)}
                />
                {f.label}
              </label>
            ) : (
              <select
                key={f.name}
                className="filtro-select"
                value={filtros[f.name] ?? ""}
                onChange={(e) => cambiarFiltro(f.name, e.target.value)}
              >
                <option value="">{f.todas || `Todas · ${f.label}`}</option>
                {(filterOptions[f.name] || []).map((o) => (
                  <option key={o.id} value={o.id}>{f.optionLabel(o)}</option>
                ))}
                {(f.extra || []).map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
            )
          ))}
        </div>
      )}

      {error && <p className="err">{error}</p>}

      <div className="card">
        <table className="data">
          <thead>
            <tr>
              {config.numbered && <th style={{ width: 44, textAlign: "right", color: "var(--muted)" }}>#</th>}
              {config.columns.map((c) => (
                <th key={c.key}>{c.label}</th>
              ))}
              <th style={{ textAlign: "right" }}>Acciones</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={config.columns.length + (config.numbered ? 2 : 1)} className="msg">Cargando…</td></tr>
            ) : items.length === 0 ? (
              <tr><td colSpan={config.columns.length + (config.numbered ? 2 : 1)} className="msg">Sin registros.</td></tr>
            ) : (
              items.map((row, i) => (
                <tr key={row.id}>
                  {config.numbered && <td data-label="#" style={{ textAlign: "right", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>{i + 1}</td>}
                  {config.columns.map((c) => (
                    <td key={c.key} data-label={c.label}>{renderCell(c, row)}</td>
                  ))}
                  <td>
                    <div className="row-actions">
                      {(config.rowActions || []).filter((ra) => !ra.ve || ra.ve(getUser())).map((ra) => (
                        <button key={ra.label} className="btn ghost sm" onClick={() => ra.onClick(row, load)}>{ra.label}</button>
                      ))}
                      {writable && <button className="btn ghost sm" onClick={() => openEdit(row)}>Editar</button>}
                      {writable && <button className="btn danger sm" onClick={() => remove(row)}>Borrar</button>}
                      {!writable && (config.rowActions || []).length === 0 && <span className="muted">—</span>}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {open && (
        <div className="overlay" onClick={() => setOpen(false)}>
          <form className="modal" onClick={(e) => e.stopPropagation()} onSubmit={save}>
            <h2>{editing ? "Editar" : "Nuevo"} {config.singular}</h2>
            {camposDe(config.fields, !!editing).map((fl) => (
              <Field
                key={fl.name}
                field={fl}
                value={form[fl.name]}
                // `filtra` recorta la lista del endpoint: los turnos de mañana
                // son M1 y M2, no todo lo que devuelve /turnos/.
                options={(fkOptions[fl.name] || []).filter(fl.filtra || (() => true))}
                onChange={(v) => setForm((f) => ({ ...f, [fl.name]: v }))}
              />
            ))}
            {formError && <p className="err">{formError}</p>}
            <div className="actions">
              <button type="button" className="btn ghost" onClick={() => setOpen(false)}>Cancelar</button>
              <button type="submit" className="btn" disabled={saving}>
                {saving ? "Guardando…" : "Guardar"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}

function renderCell(col, row) {
  const v = row[col.key];
  if (col.render) {
    const r = col.render(v, row);
    // Un sí/no con algo que añadir: si no lo hay, la marca de siempre.
    if (r !== null || col.type !== "bool") return r;
  }
  if (col.type === "bool") return <span className={`pill ${v ? "yes" : "no"}`}>{v ? "Sí" : "No"}</span>;
  return v ?? "—";
}

function Field({ field, value, options, onChange }) {
  if (field.type === "bool") {
    return (
      <label className="check">
        <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
        {field.label}
      </label>
    );
  }
  if (field.type === "fk") {
    return (
      <label className="field">
        <span>{field.label}</span>
        <select value={value ?? ""} onChange={(e) => onChange(e.target.value)} required={field.required}>
          <option value="">—</option>
          {options.map((o) => (
            <option key={o.id} value={o.id}>{field.optionLabel(o)}</option>
          ))}
        </select>
        {field.help && <small className="mfk-help">{field.help}</small>}
      </label>
    );
  }
  // Varias opciones a la vez: "ese día no viene ni a M1 ni a M2" es una sola
  // decisión, aunque el backend la guarde franja a franja.
  if (field.type === "multiselect") {
    const marcados = Array.isArray(value) ? value : [];
    const alternar = (v) => {
      if (marcados.includes(v)) {
        const quedan = marcados.filter((x) => x !== v);
        return onChange(quedan.length || !field.required ? quedan : [v]);
      }
      const excluye = field.exclusivas || [];
      if (excluye.includes(v)) return onChange([v]);
      onChange([...marcados.filter((x) => !excluye.includes(x)), v]);
    };
    return (
      <label className="field">
        <span>{field.label}</span>
        <div className="chips-ambito">
          {field.options.map((o) => (
            <label key={String(o.value)}
              className={marcados.includes(o.value) ? "chip-ambito activo" : "chip-ambito"}>
              <input type="checkbox" checked={marcados.includes(o.value)}
                onChange={() => alternar(o.value)} />
              {o.label}
            </label>
          ))}
        </div>
      </label>
    );
  }
  if (field.type === "select") {
    return (
      <label className="field">
        <span>{field.label}</span>
        <select value={value ?? ""} onChange={(e) => onChange(e.target.value)} required={field.required}>
          <option value="">—</option>
          {field.options.map((o) => (
            <option key={String(o.value)} value={o.value}>{o.label}</option>
          ))}
        </select>
        {field.help && <small className="mfk-help">{field.help}</small>}
      </label>
    );
  }
  if (field.type === "textarea") {
    return (
      <label className="field">
        <span>{field.label}</span>
        <textarea
          rows={4}
          value={value ?? ""}
          required={field.required}
          onChange={(e) => onChange(e.target.value)}
        />
      </label>
    );
  }
  if (field.type === "mfk") {
    const sel = Array.isArray(value) ? value.map(Number) : [];
    const toggle = (id) =>
      onChange(sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id]);
    return (
      <div className="field">
        <span>{field.label}</span>
        <div className="mfk">
          {options.length === 0 ? <span className="msg">Sin opciones.</span> :
            options.map((o) => (
              <label key={o.id} className="mfk-opt">
                <input type="checkbox" checked={sel.includes(Number(o.id))} onChange={() => toggle(Number(o.id))} />
                {field.optionLabel(o)}
              </label>
            ))}
        </div>
        {field.help && <small className="mfk-help">{field.help}</small>}
      </div>
    );
  }
  const inputType =
    field.type === "number" ? "number" :
    field.type === "date" ? "date" :
    field.type === "time" ? "time" :
    field.type === "email" ? "email" : "text";
  return (
    <label className="field">
      <span>{field.label}</span>
      <input
        type={inputType}
        value={value ?? ""}
        required={field.required}
        onChange={(e) => onChange(e.target.value)}
      />
      {field.help && <small className="mfk-help">{field.help}</small>}
    </label>
  );
}
