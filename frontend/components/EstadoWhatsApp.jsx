"use client";

// Junto a un informe o un calendario, si le llega también por WhatsApp y cómo
// ha ido (15/12/2026). Con el correo no cambia nada: esto va además.
export const ESTADO_WA = {
  PENDIENTE: "pend", ENVIANDO: "pend", ENVIADO: "gris", ENTREGADO: "ok", LEIDO: "ok",
  FALLIDO: "no", SIMULADO: "gris", ANULADO: "gris",
};

export const horaWa = (iso) => (iso
  ? new Date(iso).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

export function PildoraWa({ m }) {
  return (
    <span className={`pill wa ${ESTADO_WA[m.estado]}`} title={m.error || `${m.quien} · ${horaWa(m.cuando || m.creado_en)}`}>
      {m.estado_display}
    </span>
  );
}

/** Una línea por móvil: a quién le ha llegado. Sin móviles con permiso ni mensajes, nada.
 * `tambien`: false si no hay correo (21/12/2026), y entonces solo va por WhatsApp. */
export default function EstadoWhatsApp({ w, enviado, tambien = true }) {
  if (!w || (!w.mensajes.length && !w.contactos.length)) return null;
  if (!w.mensajes.length) {
    if (enviado) return null;
    return (
      <p className="eval-nota">
        {tambien ? "También le llegará" : "Le llega"} por WhatsApp a {w.contactos.map((c) => `${c.quien}${c.telefono ? ` (${c.telefono})` : ""}`).join(" y ")}.
      </p>
    );
  }
  return (
    <div className="wa-estado">
      {w.mensajes.map((m) => (
        <div key={m.id}>
          <span className="muted">WhatsApp · {m.quien}{m.telefono ? ` ${m.telefono}` : ""}</span> <PildoraWa m={m} />
          <span className="muted"> {m.sale_en && new Date(m.sale_en) > new Date() ? `sale el ${horaWa(m.sale_en)}` : horaWa(m.cuando)}</span>
          {m.error && <span className="wa-error"> {m.error}</span>}
        </div>
      ))}
    </div>
  );
}
