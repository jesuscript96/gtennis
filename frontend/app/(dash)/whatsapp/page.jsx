"use client";

// WhatsApp (15/12/2026). Las conversaciones, para leerlas y contestar a mano
// (23/12/2026, en components/ConversacionesWhatsApp). A las familias: sus móviles y el permiso que han dado,
// lo que ha salido y cómo ha llegado, y los ajustes; los
// informes y los calendarios salen solos cuando se envían por correo. A los
// entrenadores: cada tarde se les pregunta quién falta al día siguiente.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  decirEnEnsayoWhatsApp, ensayarWhatsApp, getEntrenadoresWhatsApp, getFamiliasWhatsApp, getMensajesWhatsApp,
  getParteWhatsApp, getPlantillasWhatsApp, getWhatsApp, guardarAjustesWhatsApp, guardarEntrenadorWhatsApp,
  guardarFamiliaWhatsApp, probarWhatsApp, reintentarWhatsApp,
} from "../../../lib/api";
import { PildoraWa, horaWa } from "../../../components/EstadoWhatsApp";
import Conversaciones from "../../../components/ConversacionesWhatsApp";
import { confirmar } from "../../../lib/preguntar";

const CIRCUITO = { alto_rendimiento: "Alto rendimiento", tardes: "Competición de tardes", invitado: "Invitados" };
// Los móviles a los que de verdad se escribe, según a quién se envía (18/12/2026).
const cuentan = (f) => f.contactos.filter((c) => [f.informes_a, f.calendarios_a].some((a) => a === "AMBOS" || a === c.de));
const FILTROS = [
  { v: "", label: "Todas", si: () => true },
  { v: "sin", label: "Sin móvil", si: (f) => !cuentan(f).length },
  { v: "permiso", label: "Falta el permiso", si: (f) => cuentan(f).length > 0 && !cuentan(f).some((c) => c.acepta) },
  { v: "reciben", label: "Lo reciben", si: (f) => cuentan(f).some((c) => c.recibe) },
  { v: "baja", label: "De baja", si: (f) => f.contactos.some((c) => c.baja_en) },
];
const MODO_AYUDA = {
  SIMULACION: "No sale nada: cada mensaje se apunta en «Mensajes» para ver qué saldría y a quién.",
  PRUEBA: "Sale de verdad solo a los teléfonos de prueba. A los demás, nada: se apunta como simulado.",
  ACTIVO: "Sale a todas las familias y a los entrenadores que han dado permiso.",
};
const META_ESTADO = { APPROVED: ["ok", "Aprobada"], PENDING: ["pend", "En revisión"], REJECTED: ["no", "Rechazada"],
  PAUSED: ["no", "Parada por Meta"], DISABLED: ["no", "Desactivada"], IN_APPEAL: ["pend", "Recurrida"] };

// Hasta dos móviles de los padres y uno del jugador (18/12/2026). A cuál se
// escribe lo dice «a quién se envía» de su ficha.
const vacio = (de) => ({ telefono: "", de, quien: "", acepta: false });
const aFilas = (f) => {
  const de = (x) => f.contactos.filter((c) => c.de === x);
  return [0, 1].map((i) => ({ ...vacio("PADRES"), ...de("PADRES")[i] })).concat({ ...vacio("JUGADOR"), ...de("JUGADOR")[0] });
};
const igual = (a, b) => a.telefono === b.telefono && a.quien === b.quien && a.acepta === b.acepta;
const A = { PADRES: "a los padres", JUGADOR: "al jugador", AMBOS: "a los padres y al jugador" };

function Familia({ f, onGuardada }) {
  const [filas, setFilas] = useState(() => aFilas(f));
  // Lo elegido es enviárselo también a él: su móvil hace falta, así que se pide.
  const seLeEnvia = [f.informes_a, f.calendarios_a].some((a) => a !== "PADRES");
  const [masFilas, setMasFilas] = useState({ segunda: false, jugador: false });
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const antes = aFilas(f);
  const sugeridos = f.sugeridos || [];
  const cambiada = filas.some((x, i) => !igual(x, antes[i]));
  const pon = (i, campos) => { setError(""); setFilas((v) => v.map((x, k) => (k === i ? { ...x, ...campos } : x))); };
  const segunda = masFilas.segunda || !!antes[1].telefono;
  const delJugador = masFilas.jugador || !!antes[2].telefono || seLeEnvia;

  async function guardar() {
    setOcupado(true); setError("");
    try {
      const nueva = await guardarFamiliaWhatsApp(f.jugador, filas.filter((x) => x.telefono.trim()));
      setFilas(aFilas(nueva)); setMasFilas({ segunda: false, jugador: false }); onGuardada(nueva);
    } catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }

  return (
    <div className="wa-familia">
      <div className="wa-quien">
        <b>{f.nombre}</b>
        <div className="muted">{[f.entrenador, f.idioma === "EN" && "en inglés", !f.menor && "mayor de edad"].filter(Boolean).join(" · ")}</div>
        {seLeEnvia && (
          <div className="muted">
            {f.calendarios_a === f.informes_a ? `Todo ${A[f.informes_a]}` : `Calendarios ${A[f.calendarios_a]}; informes ${A[f.informes_a]}`}
          </div>
        )}
      </div>
      <div className="wa-moviles">
        {filas.map((x, i) => {
          if ((i === 1 && !segunda) || (i === 2 && !delJugador)) return null;
          const suyo = x.de === "JUGADOR";
          const cual = suyo ? `Móvil de ${f.nombre}` : `Móvil ${i + 1} de los padres de ${f.nombre}`;
          return (
            <div key={i} className="wa-movil">
              <input type="tel" inputMode="tel" placeholder={suyo ? "Móvil del jugador" : "Móvil de los padres"} value={x.telefono} aria-label={cual}
                onChange={(e) => pon(i, { telefono: e.target.value })} />
              {suyo ? <span className="wa-suyo">Jugador</span> : (
                <input placeholder="Madre, padre…" value={x.quien} maxLength={40}
                  aria-label={`De quién es: ${cual}`} onChange={(e) => pon(i, { quien: e.target.value })} />
              )}
              <label className="check" title="Ha dicho que quiere recibirlo por WhatsApp">
                <input type="checkbox" checked={x.acepta} onChange={(e) => pon(i, { acepta: e.target.checked })} /> Ha dado permiso
              </label>
              {x.baja_en && x.acepta && <span className="pill no" title="Para volver a escribirle: quita la marca, guarda y vuelve a ponerla cuando lo pida">Se dio de baja el {horaWa(x.baja_en)}</span>}
            </div>
          );
        })}
        <div className="wa-pie">
          {!segunda && filas[0].telefono && <button type="button" className="link-mas" onClick={() => setMasFilas({ ...masFilas, segunda: true })}>+ otro de los padres</button>}
          {!delJugador && <button type="button" className="link-mas" onClick={() => setMasFilas({ ...masFilas, jugador: true })}>+ el del jugador</button>}
          {sugeridos.filter((t) => (!filas[0].telefono || !filas[1].telefono) && !filas.some((x) => x.telefono === t)).map((t) => (
            <button key={t} type="button" className="link-mas" onClick={() => {
              const i = filas[0].telefono ? 1 : 0;
              pon(i, { telefono: t });
              if (i) setMasFilas({ ...masFilas, segunda: true });
            }}>
              Usar el de los padres de su ficha: {t}
            </button>
          ))}
          {f.sugerido_jugador && delJugador && !filas[2].telefono && (
            <button type="button" className="link-mas" onClick={() => pon(2, { telefono: f.sugerido_jugador })}>
              Usar el del jugador de su ficha: {f.sugerido_jugador}
            </button>
          )}
          {!sugeridos.length && f.telefono_ficha && !antes[0].telefono && (
            <span className="muted">En su ficha, los padres: «{f.telefono_ficha}»</span>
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
        Cada informe y cada calendario llega a los móviles con <b>permiso</b>, además de al correo: a los de los padres, al del
        jugador o a todos, según lo elegido en «Contactos y envíos» (si nadie ha elegido, a los padres). Meta obliga a habérselo
        pedido antes: márcalo solo cuando hayan dicho que sí. Si alguien contesta «BAJA», se le deja de escribir solo.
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
  const [prueba, setPrueba] = useState({ telefono: "", plantilla: "" });
  useEffect(() => { if (a.configurado) getPlantillasWhatsApp().then(setMeta).catch(() => {}); }, [a.configurado]);

  async function guardar(datos) {
    setOcupado(true); setError(""); setAviso("");
    try { setA(await guardarAjustesWhatsApp(datos)); setTel(""); }
    catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }
  async function cambiaModo(m) {
    if (m.v === a.modo) return;
    // Calendarios de alto rendimiento: solo por WhatsApp si lo tienen (21/12/2026).
    const que = [
      a.envia_calendarios && "los calendarios de torneos de alto rendimiento saldrán por WhatsApp a las familias con "
        + "permiso (por correo, las que no lo tengan o si no les llega)",
      a.envia_informes && "cada informe que se envíe por correo saldrá también por WhatsApp a las familias con permiso",
    ].filter(Boolean).join(", y ");
    if (m.v === "ACTIVO" && !await confirmar(
      `${que ? `Desde ahora, ${que}`
        : "A las familias no les saldrá nada: están apagados los calendarios y los informes"}`
      + `${a.parte_activo ? ", y cada tarde se preguntará a los entrenadores quién falta" : ""}. ¿Activarlo?`)) return;
    guardar({ modo: m.v });
  }
  async function cambiaAsistente(e) {
    const si = e.target.checked;
    if (si && !await confirmar("Desde ahora, la IA contestará a las familias, a los jugadores y a cualquiera que escriba al número. ¿Encenderla?")) return;
    guardar({ asistente_activo: si });
  }
  const primera = a.plantillas.find((x) => x.nombre.startsWith("calendario")) || a.plantillas[0];
  const elegida = a.plantillas.find((x) => `${x.nombre}:${x.idioma}` === prueba.plantilla) || primera;
  async function probar() {
    setOcupado(true); setError(""); setAviso("");
    try {
      const m = await probarWhatsApp({ telefono: prueba.telefono || a.telefonos_prueba[0], plantilla: elegida.nombre,
        idioma: elegida.idioma });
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
        <h3>Qué les llega a las familias</h3>
        <p className="muted wa-nota">Además del correo, que sale siempre.</p>
        {[["envia_calendarios", "Los calendarios de torneos"], ["envia_informes", "Los informes"]].map(([campo, label]) => (
          <label key={campo} className="check">
            <input type="checkbox" checked={a[campo]} disabled={ocupado || !a.puede_cambiar}
              onChange={(e) => guardar({ [campo]: e.target.checked })} /> {label}
          </label>
        ))}
        <h3>Quién contesta</h3>
        <label className="check">
          <input type="checkbox" checked={a.asistente_activo} disabled={ocupado || !a.puede_cambiar} onChange={cambiaAsistente} /> El
          asistente (IA) contesta a todos los que escriban
        </label>
        <p className="muted wa-nota">{a.asistente_activo
          ? "Reconoce a cada uno por su móvil: con los de la escuela habla de la escuela, y con los inscritos en un torneo UTR, solo de ese torneo. Lo que no sepa o haya que hacer se lo pasa al equipo: correo a gestion@ y «sin leer» en Conversaciones."
          : "Apagado: reciben un aviso fijo y su mensaje llega a gestion@. A los teléfonos de prueba sí les contesta."}</p>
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
              <select aria-label="Mensaje de prueba" value={`${elegida.nombre}:${elegida.idioma}`} onChange={(e) => setPrueba({ ...prueba, plantilla: e.target.value })}>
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
        <p className="muted">Meta tiene que aprobar cada texto antes de usarlo. Los de las familias van con el PDF del informe o del calendario.</p>
        {meta?.error && <p className="err">No se ha podido preguntar a Meta: {meta.error}</p>}
        <div className="wa-plantillas">
          {a.plantillas.map((p) => {
            const [clase, texto] = META_ESTADO[meta?.estados?.[`${p.nombre}:${p.idioma}`]] || ["gris", "Sin mandar a Meta"];
            return (
              <div key={`${p.nombre}:${p.idioma}`} className="wa-plantilla">
                <div className="wa-plantilla-cab"><b>{p.para_que}</b> <span className="muted">{p.idioma === "EN" ? "Inglés" : "Español"}</span>
                  <span className={`pill ${clase}`}>{texto}</span></div>
                <div className="wa-globo">{p.lleva_pdf && <div className="wa-pdf">📄 PDF</div>}{p.texto}<div className="wa-globo-pie">{p.pie}</div></div>
                {p.botones.length > 0 && <div className="wa-botones">{p.botones.map((b) => <span key={b} className="wa-boton">{b}</span>)}</div>}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

const dia = (iso) => new Date(`${iso}T12:00`).toLocaleDateString("es-ES", { weekday: "long", day: "numeric" });
const hora = (iso) => new Date(iso).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });

/** Una conversación con un entrenador. Las de verdad se leen; en un ensayo se
    contesta como si uno fuera él, y ni sale nada ni se apunta ninguna falta. */
function Charla({ inicial, ia, onCerrar }) {
  const [c, setC] = useState(inicial);
  const [texto, setTexto] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  const fin = useRef(null);
  useEffect(() => { fin.current?.scrollIntoView({ block: "nearest" }); }, [c, ocupado]);
  useEffect(() => {
    const esc = (e) => e.key === "Escape" && onCerrar();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onCerrar]);

  async function haz(fn) {
    setOcupado(true); setError("");
    try { setC(await fn()); setTexto(""); }
    catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }
  const di = (datos) => haz(() => decirEnEnsayoWhatsApp(c.id, datos));
  const ultima = c.lineas.length - 1;

  return (
    <div className="overlay" onClick={onCerrar}>
      <div className="modal wa-charla" role="dialog" aria-modal="true" aria-label={`Conversación con ${c.entrenador_nombre}`}
        onClick={(e) => e.stopPropagation()}>
        <div className="wa-charla-cab">
          <div><h2>{c.entrenador_nombre}</h2>
            <div className="muted">{c.ensayo ? `Ensayo para el ${dia(c.fecha)}: contestas tú haciendo de ${c.entrenador_nombre}. No sale ningún mensaje ni se apunta ninguna falta.`
              : `Sobre el ${dia(c.fecha)} · ${c.paso_display}`}</div></div>
          <button type="button" className="btn sm ghost" onClick={onCerrar}>Cerrar</button>
        </div>
        <div className="wa-hilo">
          {c.lineas.map((l, i) => {
            const viva = c.ensayo && i === ultima && !ocupado;
            return (
              <div key={l.id} className={`wa-dicho ${l.de}`}>
                <div className="wa-globo">{l.texto || "(sin texto)"}
                  {!c.ensayo && <div className="wa-globo-pie">{hora(l.cuando)}{l.de === "app" && ` · ${l.estado_display}`}</div>}
                </div>
                {l.error && <div className="wa-error">{l.error}</div>}
                {l.opciones?.botones && (
                  <div className="wa-botones">{l.opciones.botones.map((b) => (
                    <button key={b.id} type="button" className="wa-boton" disabled={!viva} onClick={() => di({ boton: b.id })}>{b.titulo}</button>
                  ))}</div>
                )}
                {l.opciones?.lista && (
                  <div className="wa-botones lista">{l.opciones.lista.map((b) => (
                    <button key={b.id} type="button" className="wa-boton" disabled={!viva} onClick={() => di({ boton: b.id })}>
                      {b.titulo}{b.detalle && <span className="muted"> · {b.detalle}</span>}</button>
                  ))}</div>
                )}
              </div>
            );
          })}
          {ocupado && <p className="muted">Escribiendo…</p>}
          <div ref={fin} />
        </div>
        {error && <p className="err">{error}</p>}
        {c.ensayo && (
          <form className="wa-linea" onSubmit={(e) => { e.preventDefault(); if (texto.trim() && !ocupado) di({ texto }); }}>
            <input aria-label="Contestar" maxLength={1500} value={texto} onChange={(e) => setTexto(e.target.value)} disabled={ocupado}
              placeholder={ia ? "Escribe como si fueras el entrenador: «Eva tiene médico, llega a las 11»" : "Escribe «sí» o «no», o usa los botones"} />
            <button className="btn" disabled={ocupado || !texto.trim()}>Enviar</button>
            <button type="button" className="btn ghost" disabled={ocupado} onClick={() => haz(() => ensayarWhatsApp(c.entrenador))}>Empezar otra vez</button>
          </form>
        )}
      </div>
    </div>
  );
}

/** Cómo va la última conversación: [clase de la píldora, texto]. */
function comoVa(p) {
  if (["FALLIDO", "ANULADO"].includes(p.estado) && !p.contestado_en) return ["no", "No le ha llegado"];
  if (p.paso === "HECHO") return ["ok", p.guardados ? `Contestado · ${p.guardados} ${p.guardados === 1 ? "cambio" : "cambios"}` : "Contestado"];
  if (p.contestado_en) return ["pend", "A medias"];
  return p.estado === "SIMULADO" ? ["gris", "Simulado"] : ["pend", "Sin contestar"];
}

function Entrenador({ e, onGuardado, onAbrir }) {
  const [telefono, setTelefono] = useState(e.telefono);
  const [acepta, setAcepta] = useState(e.acepta);
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const cambiado = telefono !== e.telefono || acepta !== e.acepta;

  async function haz(fn) {
    setOcupado(true); setError("");
    try { await fn(); }
    catch (x) { setError(x.message); }
    finally { setOcupado(false); }
  }
  const guardar = () => haz(async () => {
    const n = (await guardarEntrenadorWhatsApp(e.id, { telefono, acepta })) || { ...e, telefono: "", acepta: false, baja_en: null };
    setTelefono(n.telefono); setAcepta(n.acepta); onGuardado(n);
  });
  const [clase, estado] = e.parte ? comoVa(e.parte) : [];

  return (
    <div className="wa-familia">
      <div className="wa-quien"><b>{e.nombre}</b><div className="muted">{e.jugadores} {e.jugadores === 1 ? "jugador" : "jugadores"}</div></div>
      <div className="wa-moviles">
        <div className="wa-movil">
          <input type="tel" inputMode="tel" placeholder="Móvil" value={telefono} aria-label={`Móvil de ${e.nombre}`}
            onChange={(x) => { setError(""); setTelefono(x.target.value); if (x.target.value !== e.telefono) setAcepta(false); }} />
          <label className="check" title="Ha dicho que quiere que se le pregunte por WhatsApp">
            <input type="checkbox" checked={acepta} disabled={!telefono.trim()} onChange={(x) => setAcepta(x.target.checked)} /> Ha dado permiso
          </label>
          {e.baja_en && acepta && <span className="pill no" title="Para volver a escribirle: quita la marca, guarda y vuelve a ponerla cuando lo pida">Se dio de baja el {horaWa(e.baja_en)}</span>}
          {cambiado && <button type="button" className="btn sm" disabled={ocupado} onClick={guardar}>{ocupado ? "Guardando…" : "Guardar"}</button>}
        </div>
        <div className="wa-pie">
          {e.parte && <span><span className="muted">Para el {dia(e.parte.fecha)}:</span> <span className={`pill wa ${clase}`} title={e.parte.error || e.parte.paso_display}>{estado}</span>{" "}
            <button type="button" className="link-mas" disabled={ocupado} onClick={() => haz(async () => onAbrir(await getParteWhatsApp(e.parte.id)))}>Leer</button></span>}
          {e.jugadores > 0 && <button type="button" className="link-mas" disabled={ocupado} onClick={() => haz(async () => onAbrir(await ensayarWhatsApp(e.id)))}>Probar la conversación</button>}
          {error && <span className="wa-error">{error}</span>}
        </div>
      </div>
    </div>
  );
}

const ANTES = (m) => (m < 60 ? `${m} minutos antes` : m % 60 ? `${Math.floor(m / 60)} h y ${m % 60} min antes` : `${m / 60} h antes`);

function Entrenadores({ a, setA }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [ocupado, setOcupado] = useState(false);
  const [charla, setCharla] = useState(null);
  const cargar = useCallback(() => getEntrenadoresWhatsApp().then(setD).catch((e) => setError(e.message)), []);
  useEffect(() => { cargar(); }, [cargar]);
  const cerrar = useCallback(() => setCharla(null), []);

  async function ajusta(datos) {
    setOcupado(true); setError("");
    try { setA(await guardarAjustesWhatsApp(datos)); await cargar(); }
    catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }
  if (!d) return error ? <p className="err">{error}</p> : <p className="msg">Cargando…</p>;
  const reciben = d.entrenadores.filter((e) => e.recibe && e.jugadores).length;
  return (
    <>
      {error && <p className="err">{error}</p>}
      <div className="card wa-caja wa-preguntar">
        <h2>Preguntar cada tarde quién falta</h2>
        <p className="muted">A cada entrenador, por los jugadores de su columna de Grupos: primero si están bien las faltas
          apuntadas y después si vienen los demás. Contesta con botones o escribiendo, y no se apunta nada hasta que dice que sí.</p>
        <div className="wa-linea">
          <label className="check"><input type="checkbox" checked={a.parte_activo} disabled={ocupado || !a.puede_cambiar}
            onChange={(e) => ajusta({ parte_activo: e.target.checked })} /> Preguntar</label>
          <select aria-label="Cuándo se pregunta" value={a.parte_antelacion} disabled={ocupado || !a.puede_cambiar}
            onChange={(e) => ajusta({ parte_antelacion: Number(e.target.value) })}>
            {d.antelaciones.map((m) => <option key={m} value={m}>{ANTES(m)} del cierre</option>)}
          </select>
        </div>
        <p className="wa-cuando">
          {a.parte_activo
            ? <>Sobre el {dia(d.fecha)} se pregunta a las <b>{hora(d.sale_en)}</b> (ese día se cierra a las {hora(d.cierre)}), a {reciben} de {d.entrenadores.length} entrenadores.
              {a.modo_efectivo !== "ACTIVO" && " Con el modo actual no les llega: se apunta como simulado."}</>
            : <>Apagado: no se pregunta a nadie. Con esta antelación, sobre el {dia(d.fecha)} se preguntaría a las {hora(d.sale_en)}.</>}
        </p>
      </div>
      <div className="card">
        {d.entrenadores.map((e) => (
          <Entrenador key={e.id} e={e} onAbrir={setCharla}
            onGuardado={(n) => setD((v) => ({ ...v, entrenadores: v.entrenadores.map((x) => (x.id === n.id ? n : x)) }))} />
        ))}
        {!d.entrenadores.length && <p className="msg">Ningún entrenador tiene jugadores en Grupos.</p>}
      </div>
      {charla && <Charla key={charla.id} inicial={charla} ia={d.ia} onCerrar={cerrar} />}
    </>
  );
}

const PESTAÑAS = [["conversaciones", "Conversaciones"], ["familias", "Familias"], ["entrenadores", "Entrenadores"], ["mensajes", "Mensajes"], ["ajustes", "Ajustes"]];

export default function WhatsAppPage() {
  const [a, setA] = useState(null);
  const [error, setError] = useState("");
  const [vista, setVista] = useState("conversaciones");
  const [sinLeer, setSinLeer] = useState(0);
  useEffect(() => { getWhatsApp().then((d) => { setA(d); setSinLeer(d.sin_leer); }).catch((e) => setError(e.message)); }, []);
  if (error) return <p className="err">{error}</p>;
  if (!a) return <p className="msg">Cargando…</p>;
  const modo = a.modos.find((m) => m.v === a.modo_efectivo);
  return (
    <div>
      <div className="page-head">
        <h1>WhatsApp</h1>
        <span className={`pill ${a.modo_efectivo === "ACTIVO" ? "ok" : "pend"}`} title={MODO_AYUDA[a.modo_efectivo]}>{modo.nombre}</span>
      </div>
      <div className="tabs-inv" role="tablist">
        {PESTAÑAS.map(([v, label]) => (
          <button key={v} type="button" role="tab" aria-selected={vista === v} className={`chip${vista === v ? " on" : ""}`}
            onClick={() => setVista(v)}>{label}{v === "conversaciones" && sinLeer > 0 && ` (${sinLeer})`}</button>
        ))}
      </div>
      {vista === "conversaciones" && <Conversaciones onSinLeer={setSinLeer} />}
      {vista === "familias" && <Familias />}
      {vista === "entrenadores" && <Entrenadores a={a} setA={setA} />}
      {vista === "mensajes" && <Mensajes />}
      {vista === "ajustes" && <Ajustes a={a} setA={setA} />}
    </div>
  );
}
