"use client";

// La bandeja de entrada del número de la escuela (23/12/2026): todos los chats,
// lo que dice el asistente y lo que se escribe a mano. Al escribir en un chat,
// el asistente se calla ahí hasta que se le devuelve o pasa un día.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  abrirConversacionWhatsApp, getConversacionWhatsApp, getConversacionesWhatsApp, leidaConversacionWhatsApp, pararAsistenteWhatsApp,
  responderWhatsApp,
} from "../lib/api";
import { horaWa } from "./EstadoWhatsApp";

const FILTROS = [
  { v: "escrito", label: "Han escrito", si: (c) => c.ha_escrito },
  { v: "leer", label: "Sin leer", si: (c) => c.sin_leer > 0 },
  { v: "familia", label: "Familias", si: (c) => c.tipo === "familia" },
  { v: "entrenador", label: "Entrenadores", si: (c) => c.tipo === "entrenador" },
  { v: "utr", label: "Torneos UTR", si: (c) => c.tipo === "utr" || /Torneo UTR/.test(c.detalle) },
  { v: "otro", label: "Otros", si: (c) => c.tipo === "otro" },
  { v: "todos", label: "Todos", si: () => true },
];
const CADA_LISTA = 15000, CADA_CHAT = 4000;
const llano = (t) => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const hora = (iso) => new Date(iso).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
const elDia = (iso) => {
  const d = new Date(iso), hoy = new Date(), ayer = new Date();
  ayer.setDate(hoy.getDate() - 1);
  if (d.toDateString() === hoy.toDateString()) return "Hoy";
  if (d.toDateString() === ayer.toDateString()) return "Ayer";
  return d.toLocaleDateString("es-ES", { weekday: "long", day: "numeric", month: "long" });
};
const cuandoCorto = (iso) => { const d = elDia(iso); return d === "Hoy" ? hora(iso) : d === "Ayer" ? d
  : new Date(iso).toLocaleDateString("es-ES", { day: "numeric", month: "short" }); };

/** Repite `fn` cada `ms` mientras la pestaña está a la vista, y al volver a ella. */
function useCada(fn, ms) {
  useEffect(() => {
    const si = () => { if (!document.hidden) fn(); };
    const id = setInterval(si, ms);
    document.addEventListener("visibilitychange", si);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", si); };
  }, [fn, ms]);
}

const COLORES = ["#b3573a", "#2f7a6b", "#7a5aa6", "#a8782a", "#3f6fa3", "#9a4a6b"];
function Avatar({ c }) {
  const letras = (/\p{L}/u.test(c.nombre) ? c.nombre.replace(/^Familia de /, "") : "?").split(/\s+/).slice(0, 2).map((p) => p[0]).join("");
  return <span className="wa-avatar" aria-hidden="true" style={{ background: COLORES[c.id % COLORES.length] }}>{letras.toUpperCase()}</span>;
}

/** Hasta dónde ha llegado lo nuestro, como en WhatsApp: reloj, una palomita, dos y dos azules. */
function Palomitas({ l }) {
  if (["FALLIDO", "SIMULADO"].includes(l.estado)) return <span className={l.estado === "FALLIDO" ? "wa-error" : ""}>{l.estado_display.toLowerCase()}</span>;
  const doble = ["ENTREGADO", "LEIDO"].includes(l.estado);
  return (
    <svg className={`wa-palomitas${l.estado === "LEIDO" ? " leido" : ""}`} viewBox="0 0 18 12" width="17" height="11" role="img" aria-label={l.estado_display}>
      <title>{l.estado_display}</title>
      {["PENDIENTE", "ENVIANDO"].includes(l.estado) ? <><circle cx="11" cy="6" r="4.6" /><path d="M11 3.4V6l1.8 1.2" /></>
        : <>{doble && <path d="M1 6.6 4.2 10 11 1.8" />}<path d={doble ? "M8.4 9.2 9.2 10 16 1.8" : "M5 6.6 8.2 10 15 1.8"} /></>}
    </svg>
  );
}

const autor = (l) => (l.de === "ellos" ? "" : l.de === "persona" ? l.quien || "Escrito a mano" : l.que === "Prueba" ? "Prueba" : "Asistente");

function Globo({ l, primero }) {
  const opciones = l.opciones?.botones || l.opciones?.lista;
  return (
    <div className={`wa-dicho ${l.de}${primero ? " primero" : ""}`}>
      <div className="wa-globo">
        {primero && l.de !== "ellos" && <div className="wa-de">{autor(l)}</div>}
        {l.lleva_pdf && <div className="wa-pdf">📄 {l.que}</div>}
        {l.texto || "(sin texto)"}
        <span className="wa-hora">{l.sale_en ? `sale el ${horaWa(l.sale_en)}` : hora(l.cuando)}{l.estado && <Palomitas l={l} />}</span>
      </div>
      {opciones && <div className="wa-botones">{opciones.map((b) => <span key={b.id} className="wa-boton">{b.titulo}</span>)}</div>}
      {l.error && <div className="wa-error">{l.error}</div>}
      {l.nota && <div className="wa-nota-equipo"><b>Para el equipo:</b> {l.nota}</div>}
    </div>
  );
}

/** `leer`: si cuenta como leída. La que sale abierta al entrar, no hasta que se toca. */
function Chat({ id, leer, onTocar, onVolver, onCambio }) {
  const [c, setC] = useState(null);
  const [texto, setTexto] = useState("");
  const [saliendo, setSaliendo] = useState([]); // lo recién escrito, mientras contesta el servidor
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState("");
  const caja = useRef(null), escribe = useRef(null);
  const leido = useRef(0), cola = useRef(Promise.resolve()), pedidos = useRef({ n: 0, puesto: 0 });

  // Una respuesta que se pidió antes que la que ya se ve no la pisa.
  const pedir = useCallback(async (fn) => {
    const n = ++pedidos.current.n;
    const r = await fn();
    if (n > pedidos.current.puesto) { pedidos.current.puesto = n; setC(r); }
  }, []);
  const cargar = useCallback(() => pedir(() => getConversacionWhatsApp(id)).catch((e) => setError(e.message)), [id, pedir]);
  useEffect(() => { cargar(); }, [cargar]);
  useCada(cargar, CADA_CHAT);

  useEffect(() => {
    if (!c || !leer || document.hidden || c.ultimo_recibido <= leido.current) return;
    const antes = leido.current;
    leido.current = c.ultimo_recibido;
    leidaConversacionWhatsApp(id, c.ultimo_recibido).then(onCambio).catch(() => { leido.current = antes; });
  }, [c, leer, id, onCambio]);

  // Al final cuando hay algo nuevo; si no, donde esté leyendo.
  const ultima = c ? `${c.lineas.at(-1)?.id}-${saliendo.length}-${Boolean(c.persona)}` : "";
  useEffect(() => { if (caja.current) caja.current.scrollTop = caja.current.scrollHeight; }, [ultima]);
  // La caja crece con lo que se escribe.
  useEffect(() => {
    const t = escribe.current;
    if (t) { t.style.height = "auto"; t.style.height = `${Math.min(t.scrollHeight + 2, 140)}px`; }
  }, [texto]);

  function enviar() {
    const dicho = texto.trim();
    if (!dicho) return;
    const l = { id: `s${Date.now()}`, de: "persona", quien: " ", texto: dicho, cuando: new Date().toISOString(), estado: "PENDIENTE", estado_display: "Enviando" };
    setError(""); setTexto(""); setSaliendo((v) => [...v, l]);
    // De uno en uno, para que lleguen en el orden en que se han escrito.
    cola.current = cola.current.then(async () => {
      try { await pedir(() => responderWhatsApp(id, dicho)); onCambio(); }
      catch (e) { setError(e.message); setTexto((t) => t || dicho); }
      finally { setSaliendo((v) => v.filter((x) => x.id !== l.id)); }
    });
  }
  async function haz(fn) {
    setOcupado(true); setError("");
    try { await pedir(fn); onCambio(); }
    catch (e) { setError(e.message); }
    finally { setOcupado(false); }
  }
  if (!c) return <div className="wa-chat">{error ? <p className="err">{error}</p> : <p className="msg">Cargando…</p>}</div>;

  const lineas = [...c.lineas, ...saliendo];
  return (
    <section className="wa-chat" aria-label={`Conversación con ${c.nombre}`} onPointerDown={onTocar} onFocus={onTocar}>
      <header className="wa-chat-cab">
        <button type="button" className="btn sm ghost wa-volver" onClick={onVolver} aria-label="Volver a la lista">←</button>
        <Avatar c={c} />
        <div className="wa-chat-quien"><b>{c.nombre}</b>
          <div className="muted">{[c.detalle, c.telefono !== c.nombre && c.telefono].filter(Boolean).join(" · ")}</div></div>
        <button type="button" role="switch" aria-checked={!c.persona} className="wa-interruptor" disabled={ocupado} onClick={() => haz(() => pararAsistenteWhatsApp(id, !c.persona))}
          title={c.persona ? "Está parado en este chat: pulsa para que vuelva a contestar" : "Contesta solo en este chat: pulsa para pararlo"}>
          <span>Asistente</span><i /></button>
      </header>
      <div className="wa-hilo" ref={caja} role="log">
        {lineas.map((l, i) => {
          const antes = lineas[i - 1], otroDia = !antes || elDia(l.cuando) !== elDia(antes.cuando);
          const primero = otroDia || antes.de !== l.de || (l.quien !== " " && autor(antes) !== autor(l));
          return (
            <div key={l.id} className="wa-fila">
              {otroDia && <div className="wa-dia">{elDia(l.cuando)}</div>}
              <Globo l={l} primero={primero} />
            </div>
          );
        })}
        {!lineas.length && <p className="msg">Aún no hay mensajes.</p>}
        {c.persona && (
          <div className="wa-aviso">Lo lleva {c.persona.nombre || "una persona"}. El asistente vuelve el {horaWa(c.persona.hasta)}.
            {c.tipo === "entrenador" && " Si te dice que falta alguien, apúntalo tú."}</div>
        )}
        {c.baja_en && <div className="wa-aviso">Pidió no recibir más mensajes automáticos el {horaWa(c.baja_en)}.</div>}
      </div>
      {error && <p className="err">{error}</p>}
      {c.se_puede_hasta ? (
        <form className="wa-escribir" onSubmit={(e) => { e.preventDefault(); enviar(); }}>
          <textarea ref={escribe} aria-label="Escribir un mensaje" rows={1} maxLength={4096} value={texto} placeholder="Escribe un mensaje"
            onChange={(e) => setTexto(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); enviar(); } }} />
          <button className="wa-enviar" disabled={!texto.trim()} aria-label="Enviar">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M3 20.5 21.5 12 3 3.5v6.6L15 12 3 13.9z" /></svg></button>
          <p>Le llega por WhatsApp desde el número de G Tennis.</p>
        </form>
      ) : (
        <div className="wa-escribir cerrado">
          {c.abrir.motivo ? <p>{c.abrir.motivo}</p> : (
            <>
              <p>{c.ultimo_recibido ? "Han pasado más de 24 horas desde su último mensaje." : "Aún no ha escrito nunca."} Mándale
                este y, en cuanto conteste, podrás escribirle lo que quieras:</p>
              <div className="wa-globo">{c.abrir.texto}</div>
              <button type="button" className="btn" disabled={ocupado} onClick={() => haz(() => abrirConversacionWhatsApp(id))}>
                {ocupado ? "Enviando…" : "Enviar este mensaje"}</button>
            </>
          )}
        </div>
      )}
    </section>
  );
}

export default function Conversaciones({ onSinLeer }) {
  const [lista, setLista] = useState(null);
  const [error, setError] = useState("");
  const [filtro, setFiltro] = useState("escrito");
  const [busca, setBusca] = useState("");
  const [abierta, setAbierta] = useState(null);
  const [tocada, setTocada] = useState(false); // la ha abierto quien mira, no la aplicación al entrar
  const tocar = useCallback(() => setTocada(true), []);
  const abrir = (id) => { setAbierta(id); setTocada(true); };
  const cargar = useCallback(() => getConversacionesWhatsApp()
    .then((l) => { setLista(l); setError(""); onSinLeer(l.filter((c) => c.sin_leer).length); })
    .catch((e) => setError(e.message)), [onSinLeer]);
  useEffect(() => { cargar(); }, [cargar]);
  useCada(cargar, CADA_LISTA);
  // Al entrar en un ordenador se ve ya el último chat; en el móvil, la lista.
  const primera = lista?.find((c) => c.ha_escrito)?.id;
  const entrado = useRef(false);
  useEffect(() => {
    if (!primera || entrado.current) return;
    entrado.current = true;
    if (window.matchMedia("(min-width: 821px)").matches) setAbierta((a) => a || primera);
  }, [primera]);

  const filas = useMemo(() => {
    const q = llano(busca.trim());
    const si = FILTROS.find((f) => f.v === filtro).si;
    // La abierta no desaparece de «Sin leer» al leerla. Si se busca, en todos.
    return (lista || []).filter((c) => (q ? llano(`${c.nombre} ${c.detalle} ${c.telefono.replace(/\s/g, "")} ${c.telefono}`).includes(q)
      : si(c) || c.id === abierta));
  }, [lista, filtro, busca, abierta]);

  if (!lista) return error ? <p className="err">{error}</p> : <p className="msg">Cargando…</p>;
  return (
    <>
      {error && <p className="err">{error}</p>}
      <div className={`wa-bandeja card${abierta ? " con-chat" : ""}`}>
        <div className="wa-chats">
          <div className="wa-chats-cab">
            <input type="search" placeholder="Buscar por nombre o móvil" aria-label="Buscar una conversación" value={busca}
              onChange={(e) => setBusca(e.target.value)} />
            <select aria-label="Qué conversaciones se ven" value={filtro} disabled={Boolean(busca.trim())} onChange={(e) => setFiltro(e.target.value)}>
              {FILTROS.map((f) => <option key={f.v} value={f.v}>{f.label} ({lista.filter(f.si).length})</option>)}
            </select>
          </div>
          <div className="wa-chats-lista">
            {filas.map((c) => (
              <button key={c.id} type="button" className={`wa-chat-fila${c.id === abierta ? " on" : ""}${c.sin_leer ? " nuevo" : ""}`}
                aria-current={c.id === abierta || undefined} onClick={() => abrir(c.id)}>
                <Avatar c={c} />
                <span className="wa-chat-texto">
                  <span className="wa-chat-linea"><b>{c.nombre}</b><span className="muted">{c.ultimo_en && cuandoCorto(c.ultimo_en)}</span></span>
                  <span className="wa-chat-detalle muted">{c.detalle}</span>
                  <span className="wa-chat-linea"><span className="wa-chat-ultimo">{c.ultimo_en ? `${c.ultimo_suyo ? "" : "Nosotros: "}${c.ultimo || "(sin texto)"}` : "Sin mensajes"}</span>
                    {c.sin_leer > 0 && <span className="wa-cuenta" aria-label={`${c.sin_leer} sin leer`}>{c.sin_leer}</span>}
                    {c.ultimo_estado === "FALLIDO" && <span className="wa-error">No ha llegado</span>}</span>
                </span>
              </button>
            ))}
            {!filas.length && <p className="msg">{busca.trim() ? "Nadie con ese nombre o ese móvil." : filtro === "leer" ? "Está todo leído." : "No hay ninguna."}</p>}
          </div>
        </div>
        {abierta ? <Chat key={abierta} id={abierta} leer={tocada} onTocar={tocar} onVolver={() => setAbierta(null)} onCambio={cargar} />
          : <div className="wa-chat vacio"><p className="muted">Elige una conversación para leerla o contestar.</p></div>}
      </div>
    </>
  );
}
