"use client";

// WhatsApp a las familias (15/12/2026): sus móviles y el permiso que han dado,
// lo que ha salido y cómo ha llegado, lo que contestan y los ajustes. Los
// informes y los calendarios salen solos cuando se envían por correo.

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  getFamiliasWhatsApp, getMensajesWhatsApp, getPlantillasWhatsApp, getWhatsApp, guardarAjustesWhatsApp,
  guardarFamiliaWhatsApp, probarWhatsApp, reintentarWhatsApp,
} from "../../../lib/api";
import { PildoraWa, horaWa } from "../../../components/EstadoWhatsApp";

const CIRCUITO = { alto_rendimiento: "Alto rendimiento", tardes: "Competición de tardes", invitado: "Invitados" };
const FILTROS = [
  { v: "", label: "Todas", si: () => true },
  { v: "sin", label: "Sin móvil", si: (f) => !f.contactos.length },
  { v: "permiso", label: "Falta el permiso", si: (f) => f.contactos.length > 0 && !f.contactos.some((c) => c.acepta) },
  { v: "reciben", label: "Lo reciben", si: (f) => f.contactos.some((c) => c.recibe) },
  { v: "baja", label: "De baja", si: (f) => f.contactos.some((c) => c.baja_en) },
];
const MODO_AYUDA = {
  SIMULACION: "No sale nada: cada mensaje se apunta en «Mensajes» para ver qué saldría y a quién.",
  PRUEBA: "Sale de verdad solo a los teléfonos de prueba. A las familias, nada: se apunta como simulado.",
  ACTIVO: "Sale a todas las familias que han dado permiso.",
};
const META_ESTADO = { APPROVED: ["ok", "Aprobada"], PENDING: ["pend", "En revisión"], REJECTED: ["no", "Rechazada"],
  PAUSED: ["no", "Parada por Meta"], DISABLED: ["no", "Desactivada"], IN_APPEAL: ["pend", "Recurrida"] };

const vacio = { telefono: "", quien: "", acepta: false };
const aFilas = (f) => [0, 1].map((i) => ({ ...vacio, ...(f.contactos[i] || {}) }));
const igual = (a, b) => a.telefono === b.telefono && a.quien === b.quien && a.acepta === b.acepta;

function Familia({ f, onGuardada }) {
  const [filas, setFilas] = useState(() => aFilas(f));
  const [segunda, setSegunda] = useState(f.contactos.length > 1);
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const antes = aFilas(f);
  const cambiada = filas.some((x, i) => !igual(x, antes[i]));
  const pon = (i, campos) => { setError(""); setFilas((v) => v.map((x, k) => (k === i ? { ...x, ...campos } : x))); };

  async function guardar() {
    setOcupado(true); setError("");
    try {
      const nueva = await guardarFamiliaWhatsApp(f.jugador, filas.filter((x) => x.telefono.trim()));
      setFilas(aFilas(nueva)); setSegunda(nueva.contactos.length > 1); onGuardada(nueva);
    } catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }

  return (
    <div className="wa-familia">
      <div className="wa-quien">
        <b>{f.nombre}</b>
        <div className="muted">{[f.entrenador, f.idioma === "EN" && "en inglés", !f.menor && "mayor de edad"].filter(Boolean).join(" · ")}</div>
      </div>
      <div className="wa-moviles">
        {filas.slice(0, segunda ? 2 : 1).map((x, i) => (
          <div key={i} className="wa-movil">
            <input type="tel" inputMode="tel" placeholder="Móvil" value={x.telefono} aria-label={`Móvil ${i + 1} de ${f.nombre}`}
              onChange={(e) => pon(i, { telefono: e.target.value })} />
            <input placeholder={f.menor ? "Madre, padre…" : "De quién es"} value={x.quien} maxLength={40}
              aria-label={`De quién es el móvil ${i + 1} de ${f.nombre}`} onChange={(e) => pon(i, { quien: e.target.value })} />
            <label className="check" title="Ha dicho que quiere recibirlo por WhatsApp">
              <input type="checkbox" checked={x.acepta} onChange={(e) => pon(i, { acepta: e.target.checked })} /> Ha dado permiso
            </label>
            {x.baja_en && x.acepta && <span className="pill no" title="Para volver a escribirle: quita la marca, guarda y vuelve a ponerla cuando lo pida">Se dio de baja el {horaWa(x.baja_en)}</span>}
          </div>
        ))}
        <div className="wa-pie">
          {!segunda && filas[0].telefono && <button type="button" className="link-mas" onClick={() => setSegunda(true)}>+ otro móvil</button>}
          {f.sugerido && !filas.some((x) => x.telefono) && (
            <button type="button" className="link-mas" onClick={() => pon(0, { telefono: f.sugerido })}>
              Usar el de su ficha: {f.sugerido}
            </button>
          )}
          {!f.sugerido && f.telefono_ficha && !f.contactos.length && (
            <span className="muted">En su ficha pone «{f.telefono_ficha}»</span>
          )}
          {cambiada && <button type="button" className="btn sm" disabled={ocupado} onClick={guardar}>{ocupado ? "Guardando…" : "Guardar"}</button>}
          {error && <span className="wa-error">{error}</span>}
        </div>
      </div>
    </div>
  );
}

function Familias() {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [circuito, setCircuito] = useState("");
  const [filtro, setFiltro] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { getFamiliasWhatsApp().then(setD).catch((e) => setError(e.message)); }, []);
  const delCircuito = useMemo(() => (d || []).filter((f) => !circuito || f.circuito === circuito), [d, circuito]);
  // Al guardar, la fila se queda donde está aunque ya no encaje en el filtro.
  const [vistas, setVistas] = useState(null);
  useEffect(() => {
    if (!d) return;
    const si = FILTROS.find((x) => x.v === filtro).si;
    setVistas(new Set(d.filter((f) => (!circuito || f.circuito === circuito) && si(f)
      && f.nombre.toLowerCase().includes(q.trim().toLowerCase())).map((f) => f.jugador)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [d === null, circuito, filtro, q]);

  if (error) return <p className="err">{error}</p>;
  if (!d || !vistas) return <p className="msg">Cargando…</p>;
  const filas = d.filter((f) => vistas.has(f.jugador));
  const circuitos = Object.keys(CIRCUITO).filter((c) => d.some((f) => f.circuito === c));
  return (
    <>
      <p className="help">
        Cada informe y cada calendario llega a los móviles con <b>permiso</b>, además de al correo. Meta obliga a habérselo
        pedido antes: márcalo solo cuando la familia haya dicho que sí. Si alguien contesta «BAJA», se le deja de escribir solo.
      </p>
      <div className="toolbar correos-toolbar">
        <select value={circuito} onChange={(e) => setCircuito(e.target.value)} aria-label="Circuito">
          <option value="">Todos los jugadores ({d.length})</option>
          {circuitos.map((c) => <option key={c} value={c}>{CIRCUITO[c]} ({d.filter((f) => f.circuito === c).length})</option>)}
        </select>
        <select value={filtro} onChange={(e) => setFiltro(e.target.value)} aria-label="Qué familias">
          {FILTROS.map((x) => <option key={x.v} value={x.v}>{x.label} ({delCircuito.filter(x.si).length})</option>)}
        </select>
        <input className="search" placeholder="Buscar jugador…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      <div className="card">
        {filas.length ? filas.map((f) => (
          <Familia key={f.jugador} f={f} onGuardada={(n) => setD((v) => v.map((x) => (x.jugador === n.jugador ? n : x)))} />
        )) : <p className="msg">Nadie con ese filtro.</p>}
      </div>
    </>
  );
}

function Mensajes() {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [abierto, setAbierto] = useState(null);
  const [soloMal, setSoloMal] = useState(false);
  const cargar = useCallback(() => { getMensajesWhatsApp().then(setD).catch((e) => setError(e.message)); }, []);
  useEffect(cargar, [cargar]);
  async function repetir(m) {
    setError(""); setAviso("");
    try { await reintentarWhatsApp(m.id); setAviso("Sale en el próximo minuto."); cargar(); }
    catch (e) { setError(e.message); }
  }
  if (!d) return error ? <p className="err">{error}</p> : <p className="msg">Cargando…</p>;
  const filas = d.mensajes.filter((m) => !soloMal || m.estado === "FALLIDO");
  return (
    <>
      {error && <p className="err">{error}</p>}
      {aviso && <p className="ok-msg">{aviso}</p>}
      {d.recibidos.length > 0 && (
        <div className="card wa-recibidos">
          <h2>Han contestado</h2>
          {d.recibidos.map((r) => (
            <div key={r.id} className="wa-recibido">
              <div><b>{r.jugador_nombre ? `Familia de ${r.jugador_nombre}` : r.perfil || r.telefono}</b>
                <span className="muted"> · {horaWa(r.recibido_en)}{r.reenviar && (r.reenviado_en ? " · reenviado por correo" : " · se reenvía por correo")}</span></div>
              <p>{r.texto || "—"}</p>
              {r.enlace && <a href={r.enlace} target="_blank" rel="noreferrer">Escribirle desde tu WhatsApp</a>}
            </div>
          ))}
        </div>
      )}
      <div className="toolbar">
        <label className="check" style={{ marginBottom: 0 }}>
          <input type="checkbox" checked={soloMal} onChange={(e) => setSoloMal(e.target.checked)} /> Solo los que no han llegado
        </label>
        <button type="button" className="btn sm ghost" onClick={cargar}>Actualizar</button>
      </div>
      {!filas.length ? <div className="card tj-vacio">{soloMal ? "Han llegado todos." : "Aún no ha salido ningún mensaje. Salen solos al enviar un informe o al validar un calendario de torneos."}</div> : (
        <div className="card">
          <table className="data">
            <thead><tr><th>Jugador</th><th>Mensaje</th><th>Para</th><th>Estado</th><th /></tr></thead>
            <tbody>
              {filas.map((m) => (
                <tr key={m.id}>
                  <td data-label="Jugador"><b>{m.jugador_nombre || "—"}</b><div className="muted correo-cuando">{horaWa(m.creado_en)}{m.creado_por_nombre ? ` · ${m.creado_por_nombre}` : ""}</div></td>
                  <td data-label="Mensaje">
                    <button type="button" className="link-mas wa-ver" onClick={() => setAbierto(abierto === m.id ? null : m.id)}>
                      {m.tipo_display}{m.idioma === "EN" ? " · EN" : ""}
                    </button>
                    {abierto === m.id && <pre className="wa-texto">{m.lleva_pdf ? "📎 PDF\n\n" : ""}{m.texto}</pre>}
                  </td>
                  <td data-label="Para">{m.quien || "Familia"}<div className="muted">{m.telefono}</div></td>
                  <td data-label="Estado"><PildoraWa m={m} />
                    <div className="muted correo-cuando">
                      {m.estado === "PENDIENTE" ? `sale a partir del ${horaWa(m.salir_desde)}` : horaWa(m.leido_en || m.entregado_en || m.enviado_en)}
                    </div>
                    {m.error && <div className="wa-error">{m.error}</div>}</td>
                  <td>{["INFORME", "CALENDARIO"].includes(m.tipo) && ["FALLIDO", "SIMULADO"].includes(m.estado)
                    && <button className="btn sm ghost" onClick={() => repetir(m)}>Enviar otra vez</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function Ajustes({ a, setA }) {
  const [tel, setTel] = useState("");
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [meta, setMeta] = useState(null);
  const [prueba, setPrueba] = useState({ telefono: "", plantilla: "", idioma: "ES" });
  useEffect(() => { if (a.configurado) getPlantillasWhatsApp().then(setMeta).catch(() => {}); }, [a.configurado]);

  async function guardar(datos) {
    setOcupado(true); setError(""); setAviso("");
    try { setA(await guardarAjustesWhatsApp(datos)); setTel(""); }
    catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }
  function cambiaModo(m) {
    if (m.v === a.modo) return;
    if (m.v === "ACTIVO" && !window.confirm(
      "Desde ahora, cada informe y cada calendario que se envíe saldrá también por WhatsApp a las familias con permiso. ¿Activarlo?")) return;
    guardar({ modo: m.v });
  }
  async function probar() {
    setOcupado(true); setError(""); setAviso("");
    try {
      const p = a.plantillas.find((x) => `${x.nombre}:${x.idioma}` === prueba.plantilla) || a.plantillas[0];
      const m = await probarWhatsApp({ telefono: prueba.telefono || a.telefonos_prueba[0], plantilla: p.nombre, idioma: p.idioma });
      if (m.estado === "FALLIDO") setError(`No ha salido: ${m.error}`);
      else setAviso(m.estado === "SIMULADO" ? "Simulado: con el modo actual no sale de verdad." : "Enviado. En «Mensajes» se ve si ha llegado.");
    } catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }

  return (
    <div className="wa-ajustes">
      {error && <p className="err">{error}</p>}
      {aviso && <p className="ok-msg">{aviso}</p>}
      {!a.configurado && (
        <p className="aviso-correo">Aún no está puesta la clave de Meta en el servidor: todo va en simulación. Mientras tanto
          se pueden ir anotando los móviles y los permisos.</p>
      )}
      {a.configurado && !a.respuestas_configuradas && (
        <p className="aviso-correo">Falta conectar las respuestas de Meta: los mensajes salen, pero no se sabe si se han
          entregado ni llega lo que contestan.</p>
      )}
      <div className="card wa-caja">
        <h2>Cómo sale</h2>
        {a.modos.map((m) => (
          <label key={m.v} className={`wa-modo${a.modo === m.v ? " on" : ""}`}>
            <input type="radio" name="modo" checked={a.modo === m.v} onChange={() => cambiaModo(m)}
              disabled={ocupado || !a.puede_cambiar || (m.v !== "SIMULACION" && !a.configurado)} />
            <span><b>{m.nombre}</b><br /><span className="muted">{MODO_AYUDA[m.v]}</span></span>
          </label>
        ))}
        {a.cambiado_por_nombre && <p className="muted wa-cambiado">Último cambio: {a.cambiado_por_nombre}, {horaWa(a.cambiado_en)}</p>}
      </div>
      {a.puede_cambiar && (
        <div className="card wa-caja">
          <h2>Teléfonos de prueba</h2>
          <div className="wa-chips">
            {a.telefonos_prueba.map((t) => (
              <span key={t} className="pill gris">{t} <button type="button" className="link-mas" aria-label={`Quitar ${t}`}
                onClick={() => guardar({ telefonos_prueba: a.telefonos_prueba.filter((x) => x !== t) })}>×</button></span>
            ))}
            {!a.telefonos_prueba.length && <span className="muted">Ninguno todavía.</span>}
          </div>
          <form className="wa-linea" onSubmit={(e) => { e.preventDefault(); if (tel.trim()) guardar({ telefonos_prueba: [...a.telefonos_prueba, tel] }); }}>
            <input type="tel" placeholder="Añadir un móvil" aria-label="Móvil de prueba" value={tel} onChange={(e) => setTel(e.target.value)} />
            <button className="btn ghost" disabled={ocupado || !tel.trim()}>Añadir</button>
          </form>
          {a.telefonos_prueba.length > 0 && (
            <div className="wa-linea">
              <select aria-label="Mensaje de prueba" value={prueba.plantilla} onChange={(e) => setPrueba({ ...prueba, plantilla: e.target.value })}>
                {a.plantillas.map((p) => <option key={`${p.nombre}:${p.idioma}`} value={`${p.nombre}:${p.idioma}`}>{p.para_que} ({p.idioma})</option>)}
              </select>
              <select aria-label="Teléfono de prueba" value={prueba.telefono} onChange={(e) => setPrueba({ ...prueba, telefono: e.target.value })}>
                {a.telefonos_prueba.map((t) => <option key={t}>{t}</option>)}
              </select>
              <button type="button" className="btn" disabled={ocupado} onClick={probar}>Mandar una prueba</button>
            </div>
          )}
        </div>
      )}
      <div className="card wa-caja">
        <h2>Los mensajes</h2>
        <p className="muted">Meta tiene que aprobar cada texto antes de usarlo. Van con el PDF del informe o del calendario.</p>
        {meta?.error && <p className="err">No se ha podido preguntar a Meta: {meta.error}</p>}
        <div className="wa-plantillas">
          {a.plantillas.map((p) => {
            const [clase, texto] = META_ESTADO[meta?.estados?.[`${p.nombre}:${p.idioma}`]] || ["gris", "Sin mandar a Meta"];
            return (
              <div key={`${p.nombre}:${p.idioma}`} className="wa-plantilla">
                <div className="wa-plantilla-cab"><b>{p.para_que}</b> <span className="muted">{p.idioma === "EN" ? "Inglés" : "Español"}</span>
                  <span className={`pill ${clase}`}>{texto}</span></div>
                <div className="wa-globo"><div className="wa-pdf">📄 PDF</div>{p.texto}<div className="wa-globo-pie">{p.pie}</div></div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

const PESTAÑAS = [["familias", "Familias"], ["mensajes", "Mensajes"], ["ajustes", "Ajustes"]];

export default function WhatsAppPage() {
  const [a, setA] = useState(null);
  const [error, setError] = useState("");
  const [vista, setVista] = useState("familias");
  useEffect(() => { getWhatsApp().then(setA).catch((e) => setError(e.message)); }, []);
  if (error) return <p className="err">{error}</p>;
  if (!a) return <p className="msg">Cargando…</p>;
  const modo = a.modos.find((m) => m.v === a.modo_efectivo);
  return (
    <div>
      <div className="page-head">
        <h1>WhatsApp a las familias</h1>
        <span className={`pill ${a.modo_efectivo === "ACTIVO" ? "ok" : "pend"}`} title={MODO_AYUDA[a.modo_efectivo]}>{modo.nombre}</span>
      </div>
      <div className="tabs-inv" role="tablist">
        {PESTAÑAS.map(([v, label]) => (
          <button key={v} type="button" role="tab" aria-selected={vista === v} className={`chip${vista === v ? " on" : ""}`}
            onClick={() => setVista(v)}>{label}</button>
        ))}
      </div>
      {vista === "familias" && <Familias />}
      {vista === "mensajes" && <Mensajes />}
      {vista === "ajustes" && <Ajustes a={a} setA={setA} />}
    </div>
  );
}
