"use client";

import { useEffect, useState } from "react";
import { getUser } from "./api";

// Como useState, pero el filtro aguanta al refrescar la página y al entrar en
// una ficha y volver (15/12/2026, Dani: «cuando filtro algo y refresco, se me
// van los filtros»). Se guarda en la sesión de la pestaña, no para siempre: en
// una pestaña nueva se empieza sin filtros, para que nadie se encuentre días
// después un calendario a medias sin saber por qué. Va por usuario.
// `vale(v)` descarta un valor guardado que ya no sirve (p. ej. un año pasado).
//
// Solo dentro de (dash): su layout no pinta nada hasta estar en el navegador,
// así que se puede leer sessionStorage ya en el primer render.
export default function useFiltro(nombre, inicial, vale) {
  const [clave] = useState(() => `gt_filtro_${getUser()?.id ?? ""}_${nombre}`);
  const [valor, setValor] = useState(() => {
    try {
      const v = JSON.parse(sessionStorage.getItem(clave));
      const mismoTipo = v !== null && typeof v === typeof inicial && Array.isArray(v) === Array.isArray(inicial);
      return mismoTipo && (!vale || vale(v)) ? v : inicial;
    } catch { return inicial; }
  });
  useEffect(() => {
    try { sessionStorage.setItem(clave, JSON.stringify(valor)); } catch {}
  }, [clave, valor]);
  return [valor, setValor];
}
