"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { getToken, getUser, refrescarUsuario } from "../../lib/api";
import { canVisit, inicio } from "../../lib/perms";
import { RUTAS_VIEJAS } from "../../lib/menu";
import Sidebar from "../../components/Sidebar";
import SectionTabs from "../../components/SectionTabs";
import { AvisoSatelites } from "../../components/Satelites";

// Cada cuánto, como mucho, se vuelven a pedir los permisos al navegar.
const REFRESCO_MS = 30 * 1000;

export default function DashLayout({ children }) {
  const router = useRouter();
  const pathname = usePathname();
  const [ok, setOk] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const ultimo = useRef(0);
  // «Volver atrás» (10/12/2026, Sergio): instalada como app en el móvil no
  // hay botón del navegador. Se lleva la lista de pantallas por las que se ha
  // pasado dentro de la app: si hay una anterior, se vuelve a ella; si se
  // entró directamente (un enlace, recargar), se sube un nivel
  // (/torneos/12 → /torneos).
  const [pila, setPila] = useState([]);
  useEffect(() => {
    setPila((p) => {
      if (p[p.length - 1] === pathname) return p;
      if (p.length > 1 && p[p.length - 2] === pathname) return p.slice(0, -1);
      return [...p, pathname].slice(-50);
    });
  }, [pathname]);
  const tramos = pathname.split("/").filter(Boolean);
  const arriba = tramos.length > 1 ? `/${tramos.slice(0, -1).join("/")}` : null;
  const puedeVolver = pila.length > 1 || Boolean(arriba);
  const volver = () => {
    if (pila.length > 1) router.back();
    else if (arriba) router.push(arriba);
  };

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    if (RUTAS_VIEJAS[pathname]) {
      router.replace(RUTAS_VIEJAS[pathname]);
      return;
    }
    // Si la ruta no le toca, a su inicio.
    if (!canVisit(pathname)) {
      router.replace(inicio(getUser()));
      return;
    }
    setOk(true);
    // Los permisos se vuelven a pedir al navegar: si dirección le cambia el
    // perfil o una función, lo nota sin cerrar sesión.
    if (Date.now() - ultimo.current > REFRESCO_MS) {
      ultimo.current = Date.now();
      refrescarUsuario().then((u) => {
        window.dispatchEvent(new Event("gt-user"));
        if (!canVisit(pathname, u)) router.replace(inicio(u));
      }).catch(() => {});
    }
  }, [router, pathname]);

  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    document.body.classList.toggle("nav-locked", navOpen);
    return () => document.body.classList.remove("nav-locked");
  }, [navOpen]);

  if (!ok) return null;

  return (
    <div className={`shell${navOpen ? " nav-open" : ""}`}>
      <header className="mobile-topbar">
        <button
          className="hamburger"
          aria-label={navOpen ? "Cerrar menú" : "Abrir menú"}
          aria-expanded={navOpen}
          onClick={() => setNavOpen((v) => !v)}
        >
          <span /><span /><span />
        </button>
        {puedeVolver && (
          <button type="button" className="btn-atras-movil" onClick={volver} aria-label="Volver atrás" title="Volver atrás">
            <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
              <path d="M12.5 4.5 7 10l5.5 5.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        )}
        <div className="mobile-brand">G<span>Tennis</span></div>
      </header>

      <div className="nav-scrim" onClick={() => setNavOpen(false)} aria-hidden="true" />

      <Sidebar onNavigate={() => setNavOpen(false)} />

      <main className="content">
        {puedeVolver && (
          <button type="button" className="btn-atras" onClick={volver} title="Volver a la pantalla anterior">
            <svg width="14" height="14" viewBox="0 0 20 20" aria-hidden="true">
              <path d="M12.5 4.5 7 10l5.5 5.5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            Atrás
          </button>
        )}
        <SectionTabs />
        {children}
      </main>
      <AvisoSatelites />
    </div>
  );
}
