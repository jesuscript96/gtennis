"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import AsistenteEvaluacion from "../../../../components/AsistenteEvaluacion";
import EvaluacionTexto, { InformeTexto } from "../../../../components/EvaluacionTexto";
import TipoInforme from "../../../../components/TipoInforme";
import FotoJugador from "../../../../components/FotoJugador";
import InformeDeLaEvaluacion from "../../../../components/InformeDeLaEvaluacion";
import {
  borrarEvaluacion, cambiarIdiomaFamilia, descargarPdfEvaluacion, getCatalogoEvaluacion, getEvaluacion, guardarEvaluacionEnDrive,
} from "../../../../lib/api";
import { fmtLarga } from "../../../../lib/torneos";
import { confirmar } from "../../../../lib/preguntar";

function Informe({ ev, bloques }) {
  const com = (clave) => (ev.comentarios[clave] || {}).pulido;
  return (
    <div className="eval-informe">
      {bloques.map((b) => (
        <section key={b.clave} className="card eval-informe-bloque">
          <h2>{b.titulo}</h2>
          <ul>
            {b.criterios.map((c) => (
              <li key={c.clave}>
                <span>{c.etiqueta}</span>
                <span className="eval-puntos" aria-label={`${ev.puntuaciones[c.clave] ?? "—"} de ${ev.escala || 5}`}>
                  {Array.from({ length: ev.escala || 5 }, (_, i) => i + 1).map((n) => (
                    <i key={n} className={n <= (ev.puntuaciones[c.clave] || 0) ? "on" : ""} />))}
                  <b>{ev.puntuaciones[c.clave] ?? "—"}</b>
                </span>
              </li>
            ))}
          </ul>
          <p className={com(b.clave) ? "" : "eval-nota"}>{com(b.clave) || "Sin observaciones"}</p>
        </section>
      ))}
      <section className="card eval-informe-bloque">
        <h2>Fortalezas</h2>
        {ev.fortalezas.length ? <ul className="eval-frases-lista">{ev.fortalezas.map((f) => <li key={f}>{f}</li>)}</ul>
          : <p className="eval-nota">Sin escribir.</p>}
        <h2>Áreas de mejora</h2>
        {ev.mejoras.length ? <ul className="eval-frases-lista">{ev.mejoras.map((m) => <li key={m}>{m}</li>)}</ul>
          : <p className="eval-nota">Sin escribir.</p>}
        <h2>Competición</h2>
        <p className={com("competicion") ? "" : "eval-nota"}>{com("competicion") || "Sin resultados registrados"}</p>
      </section>
    </div>
  );
}

export default function EvaluacionPage() {
  const { id } = useParams();
  const router = useRouter();
  const [ev, setEv] = useState(null);
  const [catalogo, setCatalogo] = useState(null);
  const [editando, setEditando] = useState(false);
  const [error, setError] = useState("");
  // null · "subiendo" · {aviso}: estado de la copia en la carpeta del jugador.
  const [drive, setDrive] = useState(null);
  const [descargando, setDescargando] = useState(""); // el idioma del PDF que se está generando

  useEffect(() => {
    Promise.all([getEvaluacion(id), getCatalogoEvaluacion()])
      .then(([e, c]) => {
        setEv(e); setCatalogo(c);
        setEditando(e.estado === "BORRADOR" && e.puede_editar);
      })
      .catch((e) => setError(e.message));
  }, [id]);

  async function descargar(idioma) {
    setDescargando(idioma); setError("");
    try {
      const f = await descargarPdfEvaluacion(id, idioma);
      const url = URL.createObjectURL(f.blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: f.nombre });
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e.message); }
    setDescargando("");
  }

  async function subirADrive() {
    setDrive("subiendo");
    try {
      const { aviso, ...nuevo } = await guardarEvaluacionEnDrive(id);
      setEv(nuevo);
      setDrive(aviso ? { aviso } : null);
    } catch (e) { setDrive({ aviso: e.message }); }
  }

  async function borrar() {
    if (!await confirmar(`¿Borrar la evaluación de ${ev.jugador_nombre} del ${fmtLarga(ev.fecha)}?`)) return;
    try { await borrarEvaluacion(id); router.push("/evaluaciones"); } catch (e) { setError(e.message); }
  }

  // El tipo de informe solo lo cambia el selector: un guardado del asistente que
  // responde tarde no lo devuelve al de antes.
  const guardada = (nueva) => setEv((antes) => ({ ...nueva, formato: antes.formato }));

  if (error && !ev) return <p className="err">{error}</p>;
  if (!ev || !catalogo) return <p className="msg">Cargando…</p>;

  return (
    <div>
      <div className="page-head">
        <h1>{ev.jugador_nombre}<span className="h1-sub"> · evaluación</span></h1>
        <Link href="/evaluaciones" className="btn ghost sm">Todas las evaluaciones</Link>
      </div>

      {editando && <TipoInforme evaluacion={ev} parte="tenis" onCambio={setEv} />}
      {editando && ev.formato === "TEXTO" ? (
        <EvaluacionTexto evaluacion={ev} parte="tenis" ia={catalogo.ia} onCambio={guardada}
          onTerminada={(e) => { setEv(e); setEditando(false); if (catalogo.drive && !e.informe) subirADrive(); }} />
      ) : editando ? (
        <AsistenteEvaluacion evaluacion={ev} bloques={catalogo.bloques} ia={catalogo.ia}
          pasoInicio={ev.estado === "TERMINADA" ? 1 : undefined}
          onCambio={guardada} onTerminada={(e) => { setEv(e); setEditando(false); if (catalogo.drive && !e.informe) subirADrive(); }} />
      ) : (
        <>
          {/* Alto rendimiento (12/11/2026): la foto del informe se sube aquí,
              porque su entrenador no entra en Informes. */}
          <div className={ev.de_tardes ? "" : "inf-cabecera"}>
            {!ev.de_tardes && <FotoJugador jugadorId={ev.jugador} nombre={ev.jugador_nombre} />}
            <div className={ev.de_tardes ? "" : "inf-resumen"}>
              <p className="eval-cabecera">
                {fmtLarga(ev.fecha)} · evaluado por <b>{ev.nombre_evaluador}</b>
                {ev.estado === "BORRADOR" && <span className="pill pend"> A medias{ev.formato === "TEXTO" ? "" : ` · ${ev.puntuados}/34`}</span>}
                {ev.formato === "TEXTO" && <span className="pill"> Informe de texto</span>}
              </p>
              <InformeDeLaEvaluacion informe={ev.informe} parte="tenis" />
            </div>
          </div>
          <div className="eval-acciones">
            {ev.puede_editar && <button type="button" className="btn" onClick={() => setEditando(true)}>
              {ev.estado === "BORRADOR" ? "Seguir" : "Editar"}</button>}
            {ev.drive_url && <a className="btn ghost" href={ev.drive_url} target="_blank" rel="noreferrer">Abrir en Drive</a>}
            {ev.estado === "TERMINADA" && catalogo.drive && ev.puede_editar && !ev.drive_url && !ev.informe && (
              <button type="button" className="btn ghost" disabled={drive === "subiendo"} onClick={subirADrive}>Guardar en Drive</button>
            )}
            {/* 17/11/2026 y 14/12/2026: en los dos idiomas, vaya la familia en el que vaya. */}
            {ev.estado === "TERMINADA" && [["ES", "español"], ["EN", "inglés"]].map(([idioma, nombre]) => (
              <button key={idioma} type="button" className="btn ghost" disabled={!!descargando} onClick={() => descargar(idioma)}>
                {descargando === idioma ? `Generando PDF en ${nombre}…` : `Descargar PDF en ${nombre}`}
              </button>
            ))}
            {ev.estado === "TERMINADA" && !ev.de_tardes && (
              <label className="inf-asignado">PDF para la familia en
                <select value={ev.idioma_familia} disabled={!ev.puede_editar}
                  onChange={(e) => cambiarIdiomaFamilia(ev.id, e.target.value).then(setEv).catch((err) => setError(err.message))}>
                  <option value="ES">español</option>
                  <option value="EN">inglés</option>
                </select>
              </label>
            )}
            {ev.puede_borrar && <button type="button" className="btn danger" onClick={borrar}>Borrar</button>}
          </div>
          {drive === "subiendo" && <p className="eval-nota" role="status">Guardando en la carpeta del jugador en Drive…</p>}
          {drive?.aviso && <p className="err" role="alert">{drive.aviso}</p>}
          {error && <p className="err">{error}</p>}
          {ev.formato === "TEXTO" ? <InformeTexto apartados={ev.texto} /> : <Informe ev={ev} bloques={catalogo.bloques} />}
        </>
      )}
    </div>
  );
}
