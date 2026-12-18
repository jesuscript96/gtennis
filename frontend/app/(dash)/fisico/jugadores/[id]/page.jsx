"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  borrarSesionTests, borrarValoracion, getFichaFisica, guardarSesionTests, guardarValoracion,
} from "../../../../../lib/api";
import {
  MARCAS, dm, dma, hoyIso, mmss, notaTest, notasValoracion, num, segundos, tonoNota, vam,
} from "../../../../../lib/fisico";
import { confirmar } from "../../../../../lib/preguntar";

/** La ficha física de un jugador de Alto rendimiento (17/12/2026), el informe
 * interno: sus tests por fecha, su movilidad por fecha y sus lesiones. Aquí
 * se meten los tests y las valoraciones de movilidad. */

const LADOS = [["I", "Izq."], ["D", "Dcha."]];
// Fuerza respecto al peso: solo las cargas en kg de todo el cuerpo (ni por
// lado, ni metros, ni repeticiones).
const esRelativa = (p) => p.bloque === "FUERZA" && p.unidad === "kg" && !p.por_lado;

function valorDe(sesion, p, lado = "-") {
  return sesion.valores[p.codigo]?.[lado];
}

/** Flecha de mejora respecto a los tests anteriores. */
function Tendencia({ p, ahora, antes }) {
  if (ahora == null || antes == null || !p.mejor || ahora === antes) return null;
  const mejor = p.mejor === "MAS" ? ahora > antes : ahora < antes;
  return <span className={`fis-flecha ${mejor ? "ok" : "bad"}`} title={`Antes: ${num(antes, 2)}`}>{ahora > antes ? "▲" : "▼"}</span>;
}

// --- Tests ---------------------------------------------------------------

function TablaTests({ ficha, onEditar }) {
  const { pruebas, sesiones } = ficha;
  if (!sesiones.length) return <p className="fis-vacio">Aún no hay tests.</p>;
  const bloques = [...new Set(pruebas.map((p) => p.bloque))];
  return (
    <div className="fis-scroll">
      <table className="data fis-matriz">
        <thead>
          <tr>
            <th>Prueba</th>
            {sesiones.map((s) => (
              <th key={s.id}>
                <button type="button" className="fis-fecha" onClick={() => onEditar(s)} title="Cambiar estos tests">
                  {dma(s.fecha)}
                </button>
                {s.fase_display && <div className="fis-fase">{s.fase_display}</div>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {bloques.map((b) => (
            <Fragment key={b}>
              <tr className="fis-bloque-fila"><td colSpan={sesiones.length + 1}>{pruebas.find((p) => p.bloque === b).bloque_nombre}</td></tr>
              {pruebas.filter((p) => p.bloque === b).flatMap((p) => (p.por_lado ? LADOS.map(([l, n]) => [p, l, n]) : [[p, "-", ""]]))
                .map(([p, lado, nombreLado]) => (
                  <tr key={`${p.codigo}${lado}`}>
                    <td>{p.nombre}{nombreLado && ` (${nombreLado})`}{p.unidad && <span className="fis-nota"> {p.unidad}</span>}</td>
                    {sesiones.map((s, i) => {
                      const v = valorDe(s, p, lado);
                      const antes = sesiones.slice(0, i).reverse().map((x) => valorDe(x, p, lado)?.valor).find((x) => x != null);
                      const rel = esRelativa(p) && v && s.peso_ref ? v.valor / s.peso_ref : null;
                      return (
                        <td key={s.id} className="fis-num-celda"
                          title={v?.datos ? `Salida a ${num(v.datos.velocidad_inicial)} km/h, aguantó ${mmss(v.datos.tiempo_s)}` : undefined}>
                          {v ? num(v.valor, 2) : <span className="res-nada">—</span>}
                          <Tendencia p={p} ahora={v?.valor} antes={antes} />
                          {rel && <div className="fis-rel">{num(rel, 2)}× peso</div>}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              {b === "COMPOSICION" && (
                <tr>
                  <td>IMC <span className="fis-nota">calculado</span></td>
                  {sesiones.map((s) => <td key={s.id} className="fis-num-celda">{s.imc ? num(s.imc) : <span className="res-nada">—</span>}</td>)}
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FormTests({ ficha, sesion, onCerrar, onGuardado }) {
  const [fecha, setFecha] = useState(sesion?.fecha || hoyIso());
  const [fase, setFase] = useState(sesion?.fase || "");
  const [notas, setNotas] = useState(sesion?.notas || "");
  const [v, setV] = useState(() => {
    const ini = {};
    for (const p of ficha.pruebas) {
      // La salida de siempre ya puesta: solo falta el tiempo.
      if (p.tipo === "VAM" && p.activa) ini[`${p.codigo}-`] = { v0: String(p.ajustes?.inicio ?? ""), t: "" };
      for (const [lado, x] of Object.entries(sesion?.valores?.[p.codigo] || {})) {
        ini[`${p.codigo}${lado}`] = p.tipo === "VAM"
          ? { v0: String(x.datos?.velocidad_inicial ?? ""), t: mmss(x.datos?.tiempo_s) }
          : String(x.valor).replace(".", ",");
      }
    }
    return ini;
  });
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);
  const pruebas = ficha.pruebas.filter((p) => p.activa || Object.keys(v).some((k) => k.slice(0, -1) === p.codigo));
  const bloques = [...new Set(pruebas.map((p) => p.bloque))];
  const numero = (s) => Number(String(s).replace(",", "."));

  const guardar = async (e) => {
    e.preventDefault();
    setError("");
    const mediciones = [];
    for (const p of pruebas) {
      for (const lado of p.por_lado ? ["I", "D"] : ["-"]) {
        const x = v[`${p.codigo}${lado}`];
        const l = lado === "-" ? "" : lado;
        if (p.tipo === "VAM") {
          if (String(x?.t || "").trim()) mediciones.push({ prueba: p.codigo, lado: l, velocidad_inicial: numero(x.v0), tiempo: x.t });
        } else if (x != null && String(x).trim() !== "") {
          if (Number.isNaN(numero(x))) { setError(`${p.nombre}: «${x}» no es un número.`); return; }
          mediciones.push({ prueba: p.codigo, lado: l, valor: numero(x) });
        }
      }
    }
    setGuardando(true);
    try {
      await guardarSesionTests(sesion?.id, { jugador: ficha.jugador.id, fecha, fase, notas, mediciones });
      onGuardado();
    } catch (err) { setError(err.message); } finally { setGuardando(false); }
  };

  const borrar = async () => {
    if (!await confirmar(`¿Borrar los tests del ${dma(sesion.fecha)}?`)) return;
    try { await borrarSesionTests(sesion.id); onGuardado(); } catch (err) { setError(err.message); }
  };

  return (
    <form className="card fis-bloque fis-form" onSubmit={guardar}>
      <h2>{sesion ? `Tests del ${dma(sesion.fecha)}` : "Nuevos tests"}</h2>
      <div className="fis-fila">
        <label className="field"><span>Fecha</span>
          <input type="date" required value={fecha} onChange={(e) => setFecha(e.target.value)} />
        </label>
        <label className="field"><span>Momento de la temporada</span>
          <select value={fase} onChange={(e) => setFase(e.target.value)}>
            <option value="">—</option>
            <option value="PRETEMPORADA">Pretemporada</option>
            <option value="COMPETICION">Temporada de competición</option>
          </select>
        </label>
      </div>
      <p className="help">Rellena solo lo que se ha medido; lo vacío no se guarda. Si los tests se reparten en varios días, guarda cada día con su fecha.</p>
      {bloques.map((b) => (
        <fieldset key={b} className="fis-grupo">
          <legend>{pruebas.find((p) => p.bloque === b).bloque_nombre}</legend>
          {pruebas.filter((p) => p.bloque === b).map((p) => (
            p.tipo === "VAM" ? (
              <div key={p.codigo} className="fis-vam">
                <span className="fis-etq">{p.nombre}</span>
                <label>Sale a <input inputMode="decimal" className="fis-corto" aria-label={`${p.nombre}: velocidad de salida`} value={v[`${p.codigo}-`]?.v0 || ""}
                  onChange={(e) => setV({ ...v, [`${p.codigo}-`]: { ...v[`${p.codigo}-`], v0: e.target.value } })} /> km/h</label>
                <label>aguanta <input className="fis-corto" placeholder="10:31" aria-label={`${p.nombre}: tiempo aguantado`} value={v[`${p.codigo}-`]?.t || ""}
                  onChange={(e) => setV({ ...v, [`${p.codigo}-`]: { ...v[`${p.codigo}-`], t: e.target.value } })} /></label>
                <span className="fis-calc">
                  {(() => {
                    const x = v[`${p.codigo}-`];
                    const r = x ? vam(String(x.v0).replace(",", "."), segundos(x.t), p.ajustes?.incremento, p.ajustes?.etapa_s) : null;
                    return r ? <>→ <b>{num(r)}</b> km/h</> : <span className="fis-nota">{p.ayuda}</span>;
                  })()}
                </span>
              </div>
            ) : (
              <div key={p.codigo} className="fis-medida">
                <span className="fis-etq" title={p.ayuda || undefined}>{p.nombre}</span>
                {(p.por_lado ? LADOS : [["-", ""]]).map(([lado, nombre]) => (
                  <label key={lado}>{nombre}
                    <input inputMode="decimal" className="fis-corto" aria-label={`${p.nombre}${nombre ? ` ${nombre}` : ""}`} value={v[`${p.codigo}${lado}`] ?? ""}
                      onChange={(e) => setV({ ...v, [`${p.codigo}${lado}`]: e.target.value })} />
                  </label>
                ))}
                <span className="fis-nota">{p.unidad}</span>
              </div>
            )
          ))}
        </fieldset>
      ))}
      <label className="field"><span>Notas</span>
        <textarea rows={2} value={notas} onChange={(e) => setNotas(e.target.value)} />
      </label>
      {error && <p className="err">{error}</p>}
      <div className="fis-acciones">
        <button className="btn" disabled={guardando}>{guardando ? "Guardando…" : "Guardar"}</button>
        <button type="button" className="btn ghost" onClick={onCerrar}>Cancelar</button>
        {sesion && <button type="button" className="btn danger sm" onClick={borrar}>Borrar estos tests</button>}
      </div>
    </form>
  );
}

// --- Movilidad -----------------------------------------------------------

function TablaMovilidad({ ficha, onEditar }) {
  const { movilidad, valoraciones } = ficha;
  if (!valoraciones.length) return <p className="fis-vacio">Aún no hay valoraciones de movilidad.</p>;
  const nombres = Object.fromEntries(movilidad.map((t) => [t.codigo, t.nombre]));
  const codigos = [...new Set([...movilidad.map((t) => t.codigo),
    ...valoraciones.flatMap((v) => Object.keys(v.resultado.tests))])];
  return (
    <div className="fis-scroll">
      <table className="data fis-matriz">
        <thead>
          <tr>
            <th>Test</th>
            {valoraciones.map((v) => (
              <th key={v.id}>
                <button type="button" className="fis-fecha" onClick={() => onEditar(v)} title="Cambiar esta valoración">{dma(v.fecha)}</button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {codigos.map((c) => (
            <tr key={c}>
              <td>{nombres[c] || c}</td>
              {valoraciones.map((v) => {
                const r = v.resultado.tests[c];
                return (
                  <td key={v.id} className="fis-num-celda" title={r?.I != null ? `Izq. ${num(r.I)} · Dcha. ${num(r.D)}` : undefined}>
                    {r ? <span className={`res-chip ${tonoNota(r.nota)}`}>{num(r.nota)}</span> : <span className="res-nada">—</span>}
                    {r?.I != null && r.I !== r.D && <div className="fis-rel">peor: {r.I < r.D ? "izq." : "dcha."}</div>}
                  </td>
                );
              })}
            </tr>
          ))}
          <tr className="fis-global">
            <td>Nota global</td>
            {valoraciones.map((v) => (
              <td key={v.id} className="fis-num-celda">
                <b className={`res-chip ${tonoNota(v.resultado.global)}`}>{num(v.resultado.global)}</b>
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Marcador({ valor, onCambio, etiqueta }) {
  return (
    <span className="fis-marcas" role="radiogroup" aria-label={etiqueta}>
      {MARCAS.map(([n, t]) => (
        <button key={n} type="button" role="radio" aria-checked={(valor || 0) === n}
          className={`fis-marca m${n}${(valor || 0) === n ? " on" : ""}`} onClick={() => onCambio(n)}>{t}</button>
      ))}
    </span>
  );
}

function FormMovilidad({ ficha, valoracion, onCerrar, onGuardado }) {
  const cat = ficha.movilidad;
  const [fecha, setFecha] = useState(valoracion?.fecha || hoyIso());
  const [marcas, setMarcas] = useState(() => valoracion?.marcas
    || Object.fromEntries(cat.map((t) => [t.codigo, {}])));
  const [notas, setNotas] = useState(valoracion?.notas || {});
  const [obs, setObs] = useState(valoracion?.observaciones || "");
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);
  const r = notasValoracion(cat, marcas);

  const marcar = (test, item, lado, n) => setMarcas((m) => {
    const t = { ...(m[test] || {}) };
    if (lado) t[item] = { ...(typeof t[item] === "object" ? t[item] : {}), [lado]: n };
    else t[item] = n;
    return { ...m, [test]: t };
  });
  const hecho = (codigo, si) => setMarcas((m) => {
    const x = { ...m };
    if (si) x[codigo] = x[codigo] || {};
    else delete x[codigo];
    return x;
  });

  const guardar = async () => {
    setGuardando(true);
    setError("");
    try {
      await guardarValoracion(valoracion?.id, { jugador: ficha.jugador.id, fecha, marcas, notas, observaciones: obs });
      onGuardado();
    } catch (e) { setError(e.message); } finally { setGuardando(false); }
  };
  const borrar = async () => {
    if (!await confirmar(`¿Borrar la valoración del ${dma(valoracion.fecha)}?`)) return;
    try { await borrarValoracion(valoracion.id); onGuardado(); } catch (e) { setError(e.message); }
  };

  return (
    <section className="card fis-bloque fis-form">
      <h2>{valoracion ? `Movilidad del ${dma(valoracion.fecha)}` : "Nueva valoración de movilidad"}
        <span className="fis-media">Global <b className={`res-chip ${tonoNota(r.global)}`}>{num(r.global)}</b></span>
      </h2>
      <label className="field fis-corta"><span>Fecha</span>
        <input type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
      </label>
      <p className="help">Marca lo que ves en cada test: «Leve» quita la mitad del peso del ítem y «Marcado», el peso entero.
        Si va por lado, cuenta el peor lado.</p>
      {cat.map((t) => {
        const on = t.codigo in marcas;
        const nt = on ? notaTest(t.items, marcas[t.codigo]) : null;
        return (
          <fieldset key={t.codigo} className={`fis-grupo fis-test${on ? "" : " off"}`}>
            <legend>
              <label className="check">
                <input type="checkbox" checked={on} onChange={(e) => hecho(t.codigo, e.target.checked)} /> {t.nombre}
              </label>
              {nt && <b className={`res-chip ${tonoNota(nt.nota)}`}>{num(nt.nota)}</b>}
              {nt?.I != null && <span className="fis-nota">Izq. {num(nt.I)} · Dcha. {num(nt.D)}</span>}
            </legend>
            {on && (
              <>
                {t.descripcion && <p className="help">{t.descripcion}</p>}
                <ul className="fis-items">
                  {t.items.map((i) => {
                    const m = marcas[t.codigo]?.[i.codigo];
                    return (
                      <li key={i.codigo}>
                        <span className="fis-item">{i.texto} <span className="fis-peso" title="Peso">{i.peso}</span></span>
                        <span className="fis-lados">
                          {i.por_lado
                            ? LADOS.map(([l, n]) => (
                              <span key={l} className="fis-lado">{n}
                                <Marcador etiqueta={`${i.texto}, ${n}`} valor={typeof m === "object" ? m[l] : 0}
                                  onCambio={(x) => marcar(t.codigo, i.codigo, l, x)} />
                              </span>
                            ))
                            : <Marcador etiqueta={i.texto} valor={typeof m === "object" ? 0 : m}
                                onCambio={(x) => marcar(t.codigo, i.codigo, null, x)} />}
                        </span>
                      </li>
                    );
                  })}
                </ul>
                <input className="fis-otra" placeholder="Nota de este test (opcional)" value={notas[t.codigo] || ""}
                  onChange={(e) => setNotas({ ...notas, [t.codigo]: e.target.value })} />
              </>
            )}
          </fieldset>
        );
      })}
      <label className="field"><span>Observaciones</span>
        <textarea rows={2} value={obs} onChange={(e) => setObs(e.target.value)} />
      </label>
      {error && <p className="err">{error}</p>}
      <div className="fis-acciones">
        <button type="button" className="btn" disabled={guardando} onClick={guardar}>{guardando ? "Guardando…" : "Guardar"}</button>
        <button type="button" className="btn ghost" onClick={onCerrar}>Cancelar</button>
        {valoracion && <button type="button" className="btn danger sm" onClick={borrar}>Borrar esta valoración</button>}
      </div>
    </section>
  );
}

// --- Página --------------------------------------------------------------

export default function FichaFisicaPage() {
  const { id } = useParams();
  const [ficha, setFicha] = useState(null);
  const [error, setError] = useState("");
  const [tests, setTests] = useState(undefined);       // undefined = cerrado, null = nuevos, objeto = editar
  const [mov, setMov] = useState(undefined);

  const cargar = useCallback(() => {
    getFichaFisica(id).then(setFicha).catch((e) => setError(e.message));
  }, [id]);
  useEffect(() => { cargar(); }, [cargar]);

  if (error) return <p className="err">{error}</p>;
  if (!ficha) return <p className="msg">Cargando…</p>;

  return (
    <div className="fis">
      <div className="page-head">
        <h1>{ficha.jugador.nombre}</h1>
        <button type="button" className="btn ghost no-print" onClick={() => window.print()}>Imprimir o guardar en PDF</button>
      </div>
      <p className="help">Informe físico interno{ficha.jugador.escuela ? ` · ${ficha.jugador.escuela}` : ""}. Pulsa una fecha para cambiar lo de ese día.
        {ficha.jugador.externo && <> <b>Externo:</b> hace la parte física por su cuenta.</>}</p>

      <section className="card fis-bloque">
        <h2>Tests físicos
          {tests === undefined && <button type="button" className="btn sm no-print" onClick={() => setTests(null)}>Nuevos tests</button>}
        </h2>
        <TablaTests ficha={ficha} onEditar={(s) => setTests(s)} />
      </section>
      {tests !== undefined && (
        <FormTests key={tests?.id || "nuevo"} ficha={ficha} sesion={tests} onCerrar={() => setTests(undefined)}
          onGuardado={() => { setTests(undefined); cargar(); }} />
      )}

      <section className="card fis-bloque">
        <h2>Movilidad
          {mov === undefined && <button type="button" className="btn sm no-print" onClick={() => setMov(null)}>Nueva valoración</button>}
        </h2>
        <TablaMovilidad ficha={ficha} onEditar={(v) => setMov(v)} />
      </section>
      {mov !== undefined && (
        <FormMovilidad key={mov?.id || "nueva"} ficha={ficha} valoracion={mov} onCerrar={() => setMov(undefined)}
          onGuardado={() => { setMov(undefined); cargar(); }} />
      )}

      <section className="card fis-bloque">
        <h2>Lesiones</h2>
        {ficha.lesiones.length === 0
          ? <p className="fis-vacio">Ninguna registrada.</p>
          : (
            <ul className="fis-faltas">
              {ficha.lesiones.map((l) => (
                <li key={l.id}>
                  <Link href={`/fisico/lesiones/${l.id}`}><b>{dma(l.fecha_inicio)}</b></Link>
                  {l.estado === "POR_ESPECIFICAR" ? <span className="res-chip bad">Por especificar</span> : <span>{l.descripcion}</span>}
                  <span className="fis-nota">
                    {l.fecha_alta ? `volvió el ${dm(l.fecha_alta)}` : "sigue"} · {l.dias_sin_entrenar} días sin entrenar
                  </span>
                </li>
              ))}
            </ul>
          )}
      </section>
    </div>
  );
}
