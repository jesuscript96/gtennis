"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import {
  altaLesion, borrarLesion, getCatalogoLesiones, getLesion, getLesiones, guardarLesion, juntarLesion,
  reabrirLesion, separarLesion,
} from "../../../../../lib/api";
import { dm, dma, hoyIso } from "../../../../../lib/fisico";
import { confirmar } from "../../../../../lib/preguntar";

/** Una lesión (17/12/2026): la especifica el equipo físico en tres pasos (zona
 * → tejido → estructura, o «otra» escrita), y quien la ve puede decir que ya
 * entrena. Abajo, las faltas por lesión que cuelgan de ella. */

const CAMPOS = ["zona", "lado", "tejido", "estructura", "estructura_otra", "tipo", "mecanismo", "donde", "recaida",
  "nota", "fecha_inicio"];

function Opciones({ opciones, valor, onElegir, etiqueta }) {
  return (
    <div className="fis-opciones" role="radiogroup" aria-label={etiqueta}>
      {opciones.map((o) => (
        <button key={o.valor} type="button" role="radio" aria-checked={valor === o.valor}
          className={`fis-opcion${valor === o.valor ? " on" : ""}`}
          onClick={() => onElegir(valor === o.valor ? "" : o.valor)}>{o.nombre}</button>
      ))}
    </div>
  );
}

function Especificar({ lesion, catalogo, onGuardada }) {
  const [f, setF] = useState(() => Object.fromEntries(CAMPOS.map((c) => [c, lesion[c] ?? ""])));
  const [otra, setOtra] = useState(Boolean(lesion.estructura_otra));
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);
  const zona = catalogo.zonas.find((z) => z.id === f.zona);
  const tejidosZona = zona ? catalogo.tejidos.filter((t) => zona.tejidos[t.valor] || t.valor === "OTRO") : [];
  const estructuras = zona && f.tejido ? zona.tejidos[f.tejido] || [] : [];
  const tipos = f.tejido ? catalogo.tipos[f.tejido] || [] : [];
  const set = (cambios) => setF((x) => ({ ...x, ...cambios }));

  const guardar = async () => {
    setGuardando(true);
    setError("");
    try {
      const datos = { ...f, zona: f.zona || null, estructura: otra ? null : f.estructura || null,
        estructura_otra: otra ? f.estructura_otra : "", tipo: f.tipo || null };
      onGuardada(await guardarLesion(lesion.id, datos));
    } catch (e) { setError(e.message); } finally { setGuardando(false); }
  };

  return (
    <section className="card fis-bloque">
      <h2>Qué es</h2>
      <div className="fis-paso">
        <span className="fis-num">1</span>
        <div>
          <h3>Zona</h3>
          <Opciones etiqueta="Zona" valor={f.zona}
            opciones={catalogo.zonas.map((z) => ({ valor: z.id, nombre: z.nombre }))}
            onElegir={(v) => { set({ zona: v || "", tejido: "", estructura: "", tipo: "", lado: "" }); setOtra(false); }} />
          {zona?.con_lado && (
            <>
              <h4>Lado</h4>
              <Opciones etiqueta="Lado" valor={f.lado} opciones={catalogo.lados} onElegir={(v) => set({ lado: v })} />
            </>
          )}
        </div>
      </div>
      {zona && (
        <div className="fis-paso">
          <span className="fis-num">2</span>
          <div>
            <h3>Tejido</h3>
            <Opciones etiqueta="Tejido" valor={f.tejido} opciones={tejidosZona}
              onElegir={(v) => { set({ tejido: v, estructura: "", tipo: "" }); setOtra(false); }} />
          </div>
        </div>
      )}
      {zona && f.tejido && (
        <div className="fis-paso">
          <span className="fis-num">3</span>
          <div>
            <h3>Estructura</h3>
            <div className="fis-opciones" role="radiogroup" aria-label="Estructura">
              {estructuras.map((e) => (
                <button key={e.id} type="button" role="radio" aria-checked={!otra && f.estructura === e.id}
                  className={`fis-opcion${!otra && f.estructura === e.id ? " on" : ""}`}
                  onClick={() => { setOtra(false); set({ estructura: e.id }); }}>{e.nombre}</button>
              ))}
              <button type="button" role="radio" aria-checked={otra} className={`fis-opcion${otra ? " on" : ""}`}
                onClick={() => { setOtra(true); set({ estructura: "" }); }}>Otra (escribir)</button>
            </div>
            {otra && (
              <input className="fis-otra" autoFocus placeholder="¿Qué estructura?" value={f.estructura_otra}
                onChange={(e) => set({ estructura_otra: e.target.value })} />
            )}
          </div>
        </div>
      )}
      <div className="fis-mas">
        {tipos.length > 0 && (
          <label className="field"><span>Qué le pasa (opcional)</span>
            <select value={f.tipo || ""} onChange={(e) => set({ tipo: e.target.value ? Number(e.target.value) : "" })}>
              <option value="">—</option>
              {tipos.map((t) => <option key={t.id} value={t.id}>{t.nombre}</option>)}
            </select>
          </label>
        )}
        <h4>Cómo se hizo</h4>
        <Opciones etiqueta="Cómo se hizo" valor={f.mecanismo} opciones={catalogo.mecanismos}
          onElegir={(v) => set({ mecanismo: v })} />
        <h4>Dónde (opcional)</h4>
        <Opciones etiqueta="Dónde" valor={f.donde} opciones={catalogo.donde} onElegir={(v) => set({ donde: v })} />
        <label className="check fis-recaida">
          <input type="checkbox" checked={Boolean(f.recaida)} onChange={(e) => set({ recaida: e.target.checked })} />
          Es una recaída
          {lesion.posible_recaida && (
            <span className="fis-nota"> · Puede serlo: «{lesion.posible_recaida.descripcion}», volvió el {dma(lesion.posible_recaida.fecha_alta)}.</span>
          )}
        </label>
        <div className="fis-fila">
          <label className="field"><span>Empezó</span>
            <input type="date" value={f.fecha_inicio} onChange={(e) => set({ fecha_inicio: e.target.value })} />
          </label>
        </div>
        <label className="field"><span>Nota</span>
          <textarea rows={3} value={f.nota} onChange={(e) => set({ nota: e.target.value })} />
        </label>
      </div>
      {error && <p className="err">{error}</p>}
      <div className="fis-acciones">
        <button type="button" className="btn" disabled={guardando} onClick={guardar}>
          {guardando ? "Guardando…" : "Guardar"}
        </button>
        {(!f.zona || !f.tejido || !(otra ? f.estructura_otra : f.estructura)) && (
          <span className="fis-nota">Con zona, tejido y estructura queda especificada; si no, sigue por especificar.</span>
        )}
      </div>
    </section>
  );
}

function Alta({ lesion, onHecho }) {
  const [fecha, setFecha] = useState(hoyIso());
  const [quitar, setQuitar] = useState(true);
  const [error, setError] = useState("");
  const pendientes = lesion.lista_faltas.filter((x) => x.fecha_fin >= fecha);
  const dar = async () => {
    try { onHecho(await altaLesion(lesion.id, { fecha, quitar_faltas: quitar })); } catch (e) { setError(e.message); }
  };
  return (
    <section className="card fis-bloque">
      <h2>Ya entrena</h2>
      <p className="help">La lesión acaba el día que vuelve a entrenar.</p>
      <div className="fis-fila">
        <label className="field"><span>Vuelve el</span>
          <input type="date" value={fecha} min={lesion.fecha_inicio} onChange={(e) => setFecha(e.target.value)} />
        </label>
        <button type="button" className="btn" onClick={dar}>Ya entrena</button>
      </div>
      {pendientes.length > 0 && (
        <label className="check">
          <input type="checkbox" checked={quitar} onChange={(e) => setQuitar(e.target.checked)} />
          Quitar también sus faltas por lesión desde ese día (como «Ha vuelto»), para que salga en el cuadrante
        </label>
      )}
      {error && <p className="err">{error}</p>}
    </section>
  );
}

function Faltas({ lesion, equipo, otras }) {
  const router = useRouter();
  const [marcadas, setMarcadas] = useState([]);
  const [con, setCon] = useState("");
  const [error, setError] = useState("");
  const hacer = async (fn) => {
    setError("");
    try { await fn(); } catch (e) { setError(e.message); }
  };
  return (
    <section className="card fis-bloque">
      <h2>Faltas por lesión <span className="fis-media">{lesion.dias_sin_entrenar} días sin entrenar</span></h2>
      {lesion.lista_faltas.length === 0
        ? <p className="fis-vacio">Ninguna: se abrió a mano.</p>
        : (
          <ul className="fis-faltas">
            {lesion.lista_faltas.map((x) => (
              <li key={x.id}>
                {equipo && lesion.lista_faltas.length > 1 && (
                  <input type="checkbox" aria-label="Es de otra lesión" checked={marcadas.includes(x.id)}
                    onChange={(e) => setMarcadas(e.target.checked ? [...marcadas, x.id] : marcadas.filter((i) => i !== x.id))} />
                )}
                <b>{x.fecha_inicio === x.fecha_fin ? dma(x.fecha_inicio) : `${dm(x.fecha_inicio)} → ${dma(x.fecha_fin)}`}</b>
                <span>{x.ambito}</span>
                {x.apuntada_por && <span className="fis-nota">· {x.apuntada_por}</span>}
                {x.nota && <span className="fis-nota">· «{x.nota}»</span>}
              </li>
            ))}
          </ul>
        )}
      {equipo && marcadas.length > 0 && (
        <button type="button" className="btn ghost sm" onClick={() => hacer(async () => {
          const nueva = await separarLesion(lesion.id, marcadas);
          router.push(`/fisico/lesiones/${nueva.id}`);
        })}>Las marcadas son otra lesión</button>
      )}
      {equipo && otras.length > 0 && (
        <div className="fis-fila fis-juntar">
          <label className="field"><span>Es la misma lesión que…</span>
            <select value={con} onChange={(e) => setCon(e.target.value)}>
              <option value="">—</option>
              {otras.map((o) => (
                <option key={o.id} value={o.id}>{dm(o.fecha_inicio)} · {o.descripcion || "Por especificar"}</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn ghost sm" disabled={!con} onClick={() => hacer(async () => {
            const junta = await juntarLesion(lesion.id, Number(con));
            router.push(`/fisico/lesiones/${junta.id}`);
          })}>Juntarlas</button>
        </div>
      )}
      {error && <p className="err">{error}</p>}
      {equipo && lesion.lista_faltas.length === 0 && (
        <button type="button" className="btn danger sm" onClick={() => hacer(async () => {
          if (!await confirmar("¿Borrar esta lesión?")) return;
          await borrarLesion(lesion.id);
          router.push("/fisico");
        })}>Borrar la lesión</button>
      )}
    </section>
  );
}

export default function LesionPage() {
  const { id } = useParams();
  const [lesion, setLesion] = useState(null);
  const [catalogo, setCatalogo] = useState(null);
  const [otras, setOtras] = useState([]);
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [editando, setEditando] = useState(false);

  useEffect(() => {
    setLesion(null);
    Promise.all([getLesion(id), getCatalogoLesiones()])
      .then(([l, c]) => {
        setLesion(l);
        setCatalogo(c);
        setEditando(l.puede_especificar && l.estado === "POR_ESPECIFICAR");
        if (l.puede_especificar) {
          getLesiones({ jugador: l.jugador.id })
            .then((r) => setOtras(r.results.filter((o) => o.id !== l.id))).catch(() => {});
        }
      })
      .catch((e) => setError(e.message));
  }, [id]);

  if (error) return <p className="err">{error}</p>;
  if (!lesion || !catalogo) return <p className="msg">Cargando…</p>;

  const reabrir = async () => {
    try { setLesion(await reabrirLesion(lesion.id)); setAviso(""); } catch (e) { setError(e.message); }
  };

  return (
    <div className="fis">
            <div className="page-head">
        <h1>
          {lesion.puede_especificar
            ? <Link href={`/fisico/jugadores/${lesion.jugador.id}`}>{lesion.jugador.nombre}</Link>
            : lesion.jugador.nombre}
        </h1>
      </div>
      <p className="fis-resumen">
        {lesion.estado === "POR_ESPECIFICAR"
          ? <span className="res-chip bad">Por especificar</span>
          : <b>{lesion.descripcion}</b>}
        <span>Desde el {dma(lesion.fecha_inicio)}</span>
        {lesion.fecha_alta
          ? <span className="res-chip ok">Volvió el {dma(lesion.fecha_alta)}{lesion.alta_por ? ` (${lesion.alta_por})` : ""}</span>
          : <span className="res-chip pend">Sigue lesionado · {lesion.duracion === 1 ? "1 día" : `${lesion.duracion} días`}</span>}
        {lesion.especificada_por && <span className="fis-nota">Especificada por {lesion.especificada_por}</span>}
      </p>
      {aviso && <p className="fis-aviso">{aviso}</p>}

      {lesion.puede_especificar && editando && (
        <Especificar key={`${lesion.id}-${lesion.estado}`} lesion={lesion} catalogo={catalogo}
          onGuardada={(l) => { setLesion(l); setAviso("Guardada."); setEditando(l.estado === "POR_ESPECIFICAR"); }} />
      )}
      {!editando && (
        <section className="card fis-bloque">
          <h2>Qué es
            {lesion.puede_especificar && <button type="button" className="btn ghost sm" onClick={() => setEditando(true)}>Cambiar</button>}
          </h2>
          <dl className="fis-datos">
            <dt>Lesión</dt><dd>{lesion.descripcion || "Por especificar"}</dd>
            {lesion.mecanismo && <><dt>Cómo se hizo</dt><dd>{catalogo.mecanismos.find((m) => m.valor === lesion.mecanismo)?.nombre}</dd></>}
            {lesion.donde && <><dt>Dónde</dt><dd>{catalogo.donde.find((m) => m.valor === lesion.donde)?.nombre}</dd></>}
            {lesion.recaida && <><dt>Recaída</dt><dd>Sí</dd></>}
            {lesion.nota && <><dt>Nota</dt><dd className="fis-texto-largo">{lesion.nota}</dd></>}
          </dl>
        </section>
      )}

      {lesion.abierta
        ? <Alta lesion={lesion} onHecho={(l) => {
            setLesion(l);
            setAviso(l.faltas_quitadas ? "Hecho. También se han quitado sus faltas desde ese día." : "Hecho.");
          }} />
        : (
          <section className="card fis-bloque">
            <h2>Ya entrena</h2>
            <p>Volvió a entrenar el {dma(lesion.fecha_alta)}.</p>
            <button type="button" className="btn ghost sm" onClick={reabrir}>No, sigue lesionado (reabrir)</button>
          </section>
        )}

      <Faltas lesion={lesion} equipo={lesion.puede_especificar} otras={otras} />
    </div>
  );
}
