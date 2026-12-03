"use client";

import Link from "next/link";
import { getUser } from "../lib/api";

const TEXTO = {
  EN_CURSO: "A medias: falta la otra parte",
  PENDIENTE: "Pendiente de validar",
  DEVUELTO: "Devuelto para corregir",
  VALIDADO: "Validado",
};
const PILL = { EN_CURSO: "gris", PENDIENTE: "pend", DEVUELTO: "no", VALIDADO: "ok" };

/** El informe del que forma parte la evaluación (de Alto rendimiento y, desde
 *  el 03/12/2026, de Competición de tardes lo manda el tenis y la física se
 *  suma si está hecha; el de invitado necesita las dos), y la nota de quien
 *  lo devolvió si toca corregir esta parte. */
export default function InformeDeLaEvaluacion({ informe, parte }) {
  if (!informe) return null;
  const devuelta = informe.estado === "DEVUELTO" && informe.devuelto_partes.includes(parte);
  return (
    <div className={`informe-de-eval${devuelta ? " devuelta" : ""}`}>
      <span>
        {informe.circuito === "invitado"
          ? <>Es el <b>informe de invitado</b> (tenis + preparación física, en el mismo PDF): cuando estén las dos partes pasa a validar (<b>dirección</b> o el <b>head coach</b> del entrenador).{" "}</>
          : informe.circuito === "alto_rendimiento"
          ? (parte === "fisico"
            ? <>Se suma a su <b>informe</b> de Alto rendimiento (tenis + preparación física, en el mismo PDF). Quien valida el informe tiene que esperar a que la termines.{" "}</>
            : <>Es su <b>informe</b> de Alto rendimiento: al terminarla pasa a validar (el <b>head coach</b> de su color o <b>dirección</b>); si hay física, va en el mismo PDF.{" "}</>)
          : parte === "fisico"
            ? <>Se suma a su <b>informe</b> de Competición de tardes (tenis + preparación física, en el mismo PDF). Es opcional, pero si la empiezas, quien valida tiene que esperar a que la termines.{" "}</>
            : <>Es su <b>informe</b> de Competición de tardes: al terminarla pasa a validar; si hay física, va en el mismo PDF.{" "}</>}
        <span className={`pill ${PILL[informe.estado]}`}>
          {informe.estado === "EN_CURSO" && informe.fisica_opcional ? "A medias" : TEXTO[informe.estado]}
        </span>
      </span>
      {/* Informes solo lo abre quien evalúa en tardes, valida o envía: al
          entrenador de Alto rendimiento le basta con su parte. */}
      {getUser()?.ve_informes && <Link href={`/informes/${informe.id}`} className="btn ghost sm">Ver informe</Link>}
      {devuelta && (
        <p className="informe-nota">
          <b>Hay que corregir esta parte:</b> {informe.nota_devolucion}<br />
          Edítala y vuelve a terminarla: el informe pasa otra vez a validar.
        </p>
      )}
      {informe.estado === "VALIDADO" && (
        <p className="eval-nota">El informe ya está aprobado: para corregir algo, primero se reabre desde el informe.</p>
      )}
    </div>
  );
}
