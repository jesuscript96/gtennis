"use client";

import { useEffect, useRef } from "react";

// Mantiene al día una pantalla abierta (28/12/2026): el cuadrante se retoca
// durante la mañana y quien ya lo tenía abierto seguía viendo el de antes.
// Llama a `refrescar` cada `cada` ms mientras se ve, y nada más volver a la
// app (el móvil en el bolsillo) o recuperar la conexión. Con la pantalla
// oculta no pide nada, ni mientras se está arrastrando a alguien.
export function useAlDia(refrescar, cada = 30000) {
  const fn = useRef(refrescar);
  useEffect(() => { fn.current = refrescar; });

  useEffect(() => {
    let enMarcha = false;
    let arrastrando = false;
    const mirar = async () => {
      if (enMarcha || arrastrando || document.visibilityState !== "visible") return;
      enMarcha = true;
      try { await fn.current(); } catch { /* sin conexión: a la próxima */ }
      finally { enMarcha = false; }
    };
    const coge = () => { arrastrando = true; };
    const suelta = () => { arrastrando = false; };
    const id = setInterval(mirar, cada);
    document.addEventListener("visibilitychange", mirar);
    window.addEventListener("pageshow", mirar);
    window.addEventListener("online", mirar);
    document.addEventListener("dragstart", coge);
    // `drop` corta la propagación en las pistas: se escucha en captura.
    document.addEventListener("dragend", suelta, true);
    document.addEventListener("drop", suelta, true);
    // Por si lo arrastrado ya no está en pantalla y no llega `dragend`.
    document.addEventListener("pointerdown", suelta, true);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", mirar);
      window.removeEventListener("pageshow", mirar);
      window.removeEventListener("online", mirar);
      document.removeEventListener("dragstart", coge);
      document.removeEventListener("dragend", suelta, true);
      document.removeEventListener("drop", suelta, true);
      document.removeEventListener("pointerdown", suelta, true);
    };
  }, [cada]);
}
