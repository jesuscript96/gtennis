"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { getResumenInformes } from "../../../../lib/api";
import { fmtLarga } from "../../../../lib/torneos";

/** Rendimiento › Resumen (14/12/2026), solo dirección: de un vistazo, cada
 * jugador de Alto rendimiento y de Competición de tardes con lo que lleva
 * hecho su informe (tenis, física, validación, reunión con el jugador y correo
 * a la familia). Las cifras de arriba filtran la tabla. Se imprime o se guarda
 * en PDF con el botón. */

const dm = (iso) => (iso ? `${iso.slice(8, 10)}/${iso.slice(5, 7)}` : "");
const hora = (iso) => (iso ? iso.slice(11, 16) : "");

const porHacer = (j) => !j.informe && ["primera", "pronto", "vencido"].includes(j.ciclo);
const faltaReunion = (j) => ["sin_fecha", "prevista"].includes(j.reunion?.estado);

// [clave, etiqueta, quién entra, tono de la cifra]
const CIFRAS = [
  ["todos", "Jugadores", () => true, ""],
  ["porhacer", "Por hacer", porHacer, "bad"],
  ["tenis", "Tenis hecho", (j) => j.tenis === "hecho", ""],
  ["fisica", "Física hecha", (j) => j.fisica === "hecho", ""],
  ["validar", "Por validar", (j) => j.estado === "PENDIENTE", "pend"],
  ["validados", "Validados", (j) => j.estado === "VALIDADO", "ok"],
  ["reunion", "Falta la reunión", faltaReunion, "bad"],
  ["listos", "Listos para enviar", (j) => j.lista, "ok"],
  ["enviados", "Enviados", (j) => Boolean(j.enviado_en), "ok"],
];

function Chip({ tono, children, title }) {
  return <span className={`res-chip ${tono}`} title={title}>{children}</span>;
}
const Nada = () => <span className="res-nada">—</span>;

function Parte({ v, externo }) {
  if (v === "hecho") return <Chip tono="ok">✓</Chip>;
  if (v === "a_medias") return <Chip tono="pend">A medias</Chip>;
  if (externo) return <span className="res-nada" title="Hace la parte física por su cuenta">Externo</span>;
  return <Nada />;
}

function Validado({ j }) {
  if (j.estado === "VALIDADO") {
    return <Chip tono="ok" title={j.validado_por ? `Validado por ${j.validado_por}` : undefined}>✓ {dm(j.validado_en)}</Chip>;
  }
  if (j.estado === "PENDIENTE") return <Chip tono="pend">Por validar</Chip>;
  if (j.estado === "DEVUELTO") return <Chip tono="bad">Devuelto</Chip>;
  return <Nada />;
}

function Reunion({ r }) {
  if (!r) return <Nada />;
  if (r.estado === "hecha") return <Chip tono="ok">✓ {dm(r.fecha)}</Chip>;
  if (r.estado === "prevista") return <Chip tono="info">{dm(r.fecha)} {hora(r.fecha)}</Chip>;
  if (r.estado === "sin_fecha") return <Chip tono="bad">Sin fecha</Chip>;
  return <span className="res-nada">No hace falta</span>;
}

function Correo({ j }) {
  if (j.enviado_en) return <Chip tono="ok">✓ {dm(j.enviado_en)}</Chip>;
  if (j.envio_programado) return <Chip tono="info">Sale el {dm(j.envio_programado)}</Chip>;
  if (j.sin_email) return <Chip tono="bad">Sin email</Chip>;
  return <Nada />;
}

const textoParte = (v, nombre) => (v ? `${nombre} ${v === "hecho" ? (nombre === "física" ? "hecha" : "hecho") : "a medias"}` : "");

function Notas({ j, clave }) {
  const notas = [];
  if (j.lista) notas.push(<Chip key="lista" tono="ok">Lista para enviar</Chip>);
  if (!j.informe) {
    notas.push(j.ciclo === "nuevo" ? "Aún no le toca (nuevo)" : "Por hacer");
  } else if (j.estado === "EN_CURSO" && !j.tenis) {
    notas.push("Falta el tenis");
  }
  if (j.estado === "VALIDADO" && j.ciclo === "pronto") notas.push("Toca el siguiente");
  if (j.estado === "VALIDADO" && j.ciclo === "vencido") notas.push("El siguiente, vencido");
  if (!j.entrenador) notas.push("Sin entrenador asignado");
  if (j.previsto && j.entrenador && !j.previsto.includes(j.entrenador)) {
    notas.push(`${clave === "tardes" ? "Asignado a" : "En Grupos:"} ${j.previsto}`);
  }
  if (j.otro) {
    const partes = [textoParte(j.otro.tenis, "tenis"), textoParte(j.otro.fisica, "física")].filter(Boolean).join(" + ");
    notas.push(
      <Link key="otro" href={`/informes/${j.otro.id}`}>
        Otro informe abierto{partes ? `: ${partes}` : ""} ({dm(j.otro.creado)})
      </Link>,
    );
  }
  return notas.map((n, i) => <span key={i} className="res-nota">{n}</span>);
}

function Circuito({ c, q }) {
  const [filtro, setFiltro] = useState("todos");
  const busca = q.trim().toLowerCase();
  const lista = c.jugadores
    .filter((j) => !busca || j.nombre.toLowerCase().includes(busca) || (j.entrenador || "").toLowerCase().includes(busca))
    .filter(CIFRAS.find(([k]) => k === filtro)[2]);
  return (
    <section className="res-circuito">
      <h2>{c.nombre}</h2>
      <div className="res-cifras" role="group" aria-label={`Filtrar ${c.nombre}`}>
        {CIFRAS.map(([k, t, f, tono]) => (
          <button key={k} type="button" className={`res-cifra ${tono}${filtro === k ? " on" : ""}`}
            aria-pressed={filtro === k} onClick={() => setFiltro(filtro === k ? "todos" : k)}>
            <b>{c.jugadores.filter(f).length}</b>
            <span>{t}</span>
          </button>
        ))}
      </div>
      {filtro !== "todos" && (
        <p className="res-filtro no-print">
          Solo «{CIFRAS.find(([k]) => k === filtro)[1]}».{" "}
          <button type="button" className="btn ghost sm" onClick={() => setFiltro("todos")}>Ver todos</button>
        </p>
      )}
      <div className="card res-card">
        <table className="data res-tabla">
          <thead>
            <tr>
              <th>Jugador</th><th>Entrenador</th><th>Tenis</th><th>Física</th>
              <th>Validado</th><th>Reunión</th><th>Correo</th><th>Notas</th>
            </tr>
          </thead>
          <tbody>
            {lista.length === 0 && <tr><td className="msg" colSpan={8}>Nadie aquí.</td></tr>}
            {lista.map((j) => (
              <tr key={j.id} className={j.lista ? "lista" : ""}>
                <td data-label="Jugador" className="res-nombre">
                  {j.informe ? <Link href={`/informes/${j.informe}`}>{j.nombre}</Link> : j.nombre}
                </td>
                <td data-label="Entrenador">{j.entrenador || <span className="res-nada">Sin asignar</span>}</td>
                <td data-label="Tenis"><Parte v={j.tenis} /></td>
                <td data-label="Física"><Parte v={j.fisica} externo={j.externo} /></td>
                <td data-label="Validado"><Validado j={j} /></td>
                <td data-label="Reunión"><Reunion r={j.reunion} /></td>
                <td data-label="Correo"><Correo j={j} /></td>
                <td data-label="Notas" className="res-notas"><Notas j={j} clave={c.clave} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const NOMBRE_CIRCUITO = { alto_rendimiento: "Alto rendimiento", tardes: "Competición de tardes" };
const ESTADO = { EN_CURSO: "en marcha", PENDIENTE: "por validar", DEVUELTO: "devuelto", VALIDADO: "validado" };

function Fuera({ informes }) {
  if (!informes.length) return null;
  return (
    <section className="res-fuera">
      <h3>Informes sin enviar de jugadores que ya no están en la lista</h3>
      <p className="help">De baja o que han cambiado de escuela: no cuentan arriba.</p>
      <ul>
        {informes.map((i) => (
          <li key={i.id}>
            <Link href={`/informes/${i.id}`}>{i.jugador}</Link>
            {" · "}{NOMBRE_CIRCUITO[i.circuito] || i.circuito}
            {" · "}{ESTADO[i.estado] || i.estado}{i.validado_en ? ` el ${dm(i.validado_en)}` : ""}
            {i.estado === "VALIDADO" && (i.reunion_hecha ? ", reunión hecha" : ", sin reunión")}
            {i.estado !== "VALIDADO" && !i.tenis && i.fisica && ", solo la física"}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function ResumenInformesPage() {
  const [datos, setDatos] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => {
    getResumenInformes().then(setDatos).catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="err">{error}</p>;
  if (!datos) return <p className="msg">Cargando…</p>;

  return (
    <div className="res">
      {/* Al imprimir: apaisado y sin el menú. */}
      <style>{`@media print { @page { size: A4 landscape; margin: 10mm; } }`}</style>
      <div className="page-head res-cab">
        <h1>Resumen de informes</h1>
        <div className="res-acciones no-print">
          <input className="eval-busca" type="search" placeholder="Buscar jugador o entrenador"
            value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="button" className="btn ghost" onClick={() => window.print()}>Imprimir o guardar en PDF</button>
        </div>
      </div>
      <p className="help">
        Datos a {fmtLarga(datos.fecha)}. Cada jugador con su informe de este trimestre. Pulsa una cifra para ver
        solo esos jugadores; el nombre abre el informe. La física es opcional en los dos circuitos.
      </p>
      <div className="res-leyenda">
        <span><Chip tono="ok">✓ 10/12</Chip> hecho</span>
        <span><Chip tono="pend">A medias</Chip> <Chip tono="pend">Por validar</Chip></span>
        <span><Chip tono="info">14/12 12:30</Chip> reunión con fecha, sin confirmar</span>
        <span><Chip tono="bad">Sin fecha</Chip> validado y sin fecha de reunión</span>
        <span><Chip tono="bad">Sin email</Chip> falta el correo al que se envía</span>
        <span><span className="res-nada">—</span> no hecho o aún no toca</span>
        <span><span className="res-verde" /> lista para enviar</span>
      </div>
      {datos.circuitos.map((c) => <Circuito key={c.clave} c={c} q={q} />)}
      <Fuera informes={datos.fuera} />
    </div>
  );
}
