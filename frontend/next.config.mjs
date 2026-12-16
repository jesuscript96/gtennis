/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // Pantallas que se juntaron con otra el 10/11/2026: un enlace o favorito
  // antiguo lleva a la nueva en vez de dar «página no encontrada». Las que aún
  // existen como página las redirige el menú (RUTAS_VIEJAS en lib/menu.js).
  async redirects() {
    return [
      { source: "/ausencias", destination: "/faltas", permanent: false },
      { source: "/ausencias-fechas", destination: "/faltas", permanent: false },
      { source: "/vacaciones", destination: "/mi-agenda", permanent: false },
      { source: "/disponibilidad-entrenador", destination: "/mi-agenda", permanent: false },
      { source: "/responsables", destination: "/jugadores", permanent: false },
      { source: "/semana", destination: "/cuadrante?vista=semana", permanent: false },
      { source: "/divisiones", destination: "/grupos?vista=division", permanent: false },
      // La política de privacidad de la app está en la web del club (páginas 5743 y
      // 5745 de WordPress, 16/12/2026): si cambia qué datos se guardan o con qué
      // proveedor, hay que cambiarla allí, en los dos idiomas.
      { source: "/privacidad", destination: "https://gtennis.com/privacidad-app/", permanent: false },
    ];
  },
};

export default nextConfig;
