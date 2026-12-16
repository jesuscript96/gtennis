// Política de privacidad de la app y de sus mensajes (16/12/2026). Es pública, sin
// sesión: la enlaza Meta para WhatsApp. Si cambia qué datos se guardan, con qué
// proveedor o qué se envía, hay que cambiarla aquí, en los dos idiomas.
export const metadata = {
  title: "Política de privacidad · G Tennis",
  description: "Qué datos usa la app de G Tennis, para qué, con quién los comparte y cómo pedir que se borren.",
};

const CORREO = <a href="mailto:gestion@gtennis.com">gestion@gtennis.com</a>;

export default function Privacidad() {
  return (
    <main className="legal">
      <p className="legal-idiomas"><a href="#es">Español</a> · <a href="#en">English</a></p>

      <article id="es">
        <h1>Política de privacidad</h1>
        <p className="legal-sub">App de G Tennis y mensajes que envía por WhatsApp y por correo. Última actualización: 16 de diciembre de 2026.</p>

        <p>Esta política explica qué datos personales usa la aplicación con la que la academia G Tennis organiza sus entrenamientos, para qué los usa y qué puedes pedirnos. La web gtennis.com tiene su propia política.</p>

        <h2>Quién es el responsable</h2>
        <p>Club de Tenis Gtennis Mas Camarena, con NIF G04985115 y domicilio en la calle Botxi 4, 46117 Bétera (Valencia). Está inscrito con el número 11121 en la sección 1ª del Registro de Entidades Deportivas de la Comunitat Valenciana. Para cualquier asunto sobre tus datos, escribe a {CORREO}.</p>

        <h2>Qué datos usamos</h2>
        <ul>
          <li><b>Jugadores:</b> nombre, fecha de nacimiento o edad, sexo, foto, correo y teléfono, grupo, nivel, entrenador, horario, preferencias de entrenamiento, torneos y contratos de patrocinio, si los hay.</li>
          <li><b>Asistencia:</b> los días que un jugador no entrena y el motivo, si se indica. El motivo puede ser de salud (una lesión, una enfermedad o una prueba médica). No es obligatorio darlo.</li>
          <li><b>Informes de rendimiento:</b> las valoraciones técnicas y físicas y los comentarios de los entrenadores y preparadores físicos.</li>
          <li><b>Familias:</b> el correo y el móvil a los que se envían los informes y los calendarios, de quién es cada móvil y el idioma.</li>
          <li><b>Entrenadores y personal:</b> nombre, foto, usuario, correo, móvil, horario y ausencias.</li>
          <li><b>Mensajes de WhatsApp:</b> el número, el nombre del perfil, el texto de los mensajes y cuándo se envían, se entregan y se leen. También si has dado permiso para recibirlos o los has dado de baja.</li>
        </ul>
        <p>Los datos nos los das tú, tu familia o el propio equipo de la academia.</p>

        <h2>Para qué los usamos y con qué base legal</h2>
        <ul>
          <li><b>Organizar los entrenamientos, las pistas, los grupos y los torneos, y seguir la evolución de cada jugador.</b> Es necesario para prestar el servicio de la academia. En el caso de los entrenadores, para la relación que tienen con el club.</li>
          <li><b>Enviar por correo los informes y los calendarios de torneos.</b> Forma parte del mismo servicio.</li>
          <li><b>Enviar mensajes por WhatsApp.</b> Solo con el permiso de quien los recibe.</li>
          <li><b>Tratar datos de salud,</b> como una lesión que impide entrenar. Solo con consentimiento explícito.</li>
          <li><b>Cumplir las obligaciones legales del club.</b></li>
        </ul>
        <p>No usamos estos datos para hacer publicidad ni los vendemos.</p>

        <h2 id="whatsapp">Los mensajes de WhatsApp</h2>
        <ul>
          <li><b>A las familias y a los jugadores</b> les enviamos informes de rendimiento y calendarios de torneos en PDF. Si respondes, tu mensaje llega al equipo de la academia.</li>
          <li><b>A los entrenadores</b> les preguntamos qué jugadores faltarán al día siguiente. Lo que contestan se guarda en la app después de que lo confirmen.</li>
          <li><b>Para dejar de recibirlos,</b> responde BAJA a cualquiera de ellos o escribe a {CORREO}. Dejar de recibirlos no cambia nada en los entrenamientos, y los informes y calendarios pueden seguir llegando por correo.</li>
        </ul>
        <p>WhatsApp es un servicio de Meta, que trata los mensajes según sus propias condiciones. Puedes leerlas en la <a href="https://www.whatsapp.com/legal/privacy-policy-eea" target="_blank" rel="noreferrer">política de privacidad de WhatsApp</a>.</p>

        <h2>Uso de inteligencia artificial</h2>
        <p>Usamos Claude, de la empresa Anthropic, para corregir y traducir los textos de los informes y para entender lo que los entrenadores escriben por WhatsApp. Una persona revisa cada informe antes de enviarlo, y el entrenador confirma cada falta antes de guardarla.</p>
        <p>Un programa propone el reparto de pistas y horarios, y el equipo puede cambiarlo. No tomamos decisiones automatizadas con efectos legales o similares sobre ti.</p>

        <h2>Quién más puede acceder</h2>
        <p>Dentro de la academia, cada persona del equipo accede a los datos según su función. Fuera de ella, solo las empresas que nos prestan estos servicios:</p>
        <ul>
          <li><b>Fly.io:</b> los servidores y la base de datos de la app, en Fráncfort (Alemania).</li>
          <li><b>Vercel:</b> las páginas de la app.</li>
          <li><b>Google:</b> el correo y el archivo de los informes.</li>
          <li><b>Meta:</b> el envío y la recepción de los mensajes de WhatsApp.</li>
          <li><b>Anthropic:</b> la inteligencia artificial.</li>
        </ul>
        <p>Estas empresas, o sus grupos, son de Estados Unidos y pueden tratar datos allí. En ese caso, la transferencia se apoya en los mecanismos que prevé el Reglamento General de Protección de Datos, como las cláusulas contractuales tipo de la Comisión Europea. Aparte de esto, solo comunicamos datos cuando lo exige la ley.</p>

        <h2>Cuánto tiempo los guardamos</h2>
        <p>Mientras el jugador o el entrenador siga en la academia. Después, solo el tiempo necesario para cumplir obligaciones legales o atender posibles reclamaciones. Puedes pedir antes que los borremos.</p>

        <h2>Menores de edad</h2>
        <p>Muchos de nuestros jugadores son menores. Cuando hace falta consentimiento y el jugador tiene menos de 14 años, lo da su madre, su padre o su tutor. La familia puede pedir en cualquier momento ver, corregir o borrar los datos del menor.</p>

        <h2 id="borrar">Tus derechos y cómo pedir que borremos tus datos</h2>
        <p>Puedes pedir acceder a tus datos, corregirlos, borrarlos, llevártelos a otro sitio, limitar su uso u oponerte a él. También puedes retirar un permiso que nos hayas dado, sin que afecte a lo que ya se hizo.</p>
        <p>Para hacerlo, escribe a {CORREO} y dinos el nombre del jugador o entrenador y qué quieres. Te contestaremos en el plazo máximo de un mes. Si no estás de acuerdo con la respuesta, puedes reclamar ante la <a href="https://www.aepd.es" target="_blank" rel="noreferrer">Agencia Española de Protección de Datos</a>.</p>

        <h2>Cookies</h2>
        <p>La app no usa cookies de publicidad ni de seguimiento. Solo guarda en el navegador del equipo los datos necesarios para mantener la sesión abierta y recordar sus preferencias.</p>

        <h2>Cambios</h2>
        <p>Si cambiamos esta política, publicaremos aquí la nueva versión con su fecha.</p>
      </article>

      <article id="en" lang="en">
        <h1>Privacy policy</h1>
        <p className="legal-sub">G Tennis app and the messages it sends by WhatsApp and email. Last updated: 16 December 2026.</p>

        <p>This policy explains what personal data is used by the application that G Tennis academy runs its training with, what it is used for and what you can ask of us. The website gtennis.com has its own policy.</p>

        <h2>Who is responsible</h2>
        <p>Club de Tenis Gtennis Mas Camarena, tax number G04985115, calle Botxi 4, 46117 Bétera (Valencia), Spain. It is registered under number 11121, section 1, in the Register of Sports Entities of the Valencian Community. For anything about your data, write to {CORREO}.</p>

        <h2>What data we use</h2>
        <ul>
          <li><b>Players:</b> name, date of birth or age, sex, photo, email and phone number, group, level, coach, schedule, training preferences, tournaments and sponsorship contracts, if any.</li>
          <li><b>Attendance:</b> the days a player does not train and the reason, if given. The reason may relate to health (an injury, an illness or a medical test). Giving it is not compulsory.</li>
          <li><b>Performance reports:</b> technical and physical assessments and comments from coaches and fitness trainers.</li>
          <li><b>Families:</b> the email address and mobile number that reports and calendars are sent to, whose number it is, and the language.</li>
          <li><b>Coaches and staff:</b> name, photo, username, email, mobile number, schedule and absences.</li>
          <li><b>WhatsApp messages:</b> the number, the profile name, the text of the messages and when they are sent, delivered and read. Also whether you have agreed to receive them or have opted out.</li>
        </ul>
        <p>The data comes from you, your family or the academy&apos;s own team.</p>

        <h2>What we use it for and on what legal basis</h2>
        <ul>
          <li><b>Organising training, courts, groups and tournaments, and following each player&apos;s progress.</b> This is necessary to provide the academy&apos;s service. For coaches, it is necessary for their relationship with the club.</li>
          <li><b>Sending reports and tournament calendars by email.</b> This is part of the same service.</li>
          <li><b>Sending WhatsApp messages.</b> Only with the permission of the person who receives them.</li>
          <li><b>Processing health data,</b> such as an injury that prevents training. Only with explicit consent.</li>
          <li><b>Meeting the club&apos;s legal obligations.</b></li>
        </ul>
        <p>We do not use this data for advertising and we do not sell it.</p>

        <h2>WhatsApp messages</h2>
        <ul>
          <li><b>Families and players</b> receive performance reports and tournament calendars as PDF files. If you reply, your message reaches the academy&apos;s team.</li>
          <li><b>Coaches</b> are asked which players will be absent the next day. Their answers are saved in the app after they confirm them.</li>
          <li><b>To stop receiving them,</b> reply STOP to any message or write to {CORREO}. Opting out changes nothing about training, and reports and calendars may still arrive by email.</li>
        </ul>
        <p>WhatsApp is a service provided by Meta, which processes messages under its own terms. You can read them in the <a href="https://www.whatsapp.com/legal/privacy-policy-eea" target="_blank" rel="noreferrer">WhatsApp privacy policy</a>.</p>

        <h2>Use of artificial intelligence</h2>
        <p>We use Claude, from the company Anthropic, to correct and translate the text of reports and to understand what coaches write on WhatsApp. A person reviews every report before it is sent, and the coach confirms every absence before it is saved.</p>
        <p>A program proposes the allocation of courts and times, and the team can change it. We do not make automated decisions that have legal or similar effects on you.</p>

        <h2>Who else can access it</h2>
        <p>Within the academy, each member of the team can access data according to their role. Outside it, only the companies that provide these services to us:</p>
        <ul>
          <li><b>Fly.io:</b> the app&apos;s servers and database, in Frankfurt (Germany).</li>
          <li><b>Vercel:</b> the app&apos;s pages.</li>
          <li><b>Google:</b> email and storage of the reports.</li>
          <li><b>Meta:</b> sending and receiving WhatsApp messages.</li>
          <li><b>Anthropic:</b> artificial intelligence.</li>
        </ul>
        <p>These companies, or their groups, are based in the United States and may process data there. In that case, the transfer relies on the mechanisms set out in the General Data Protection Regulation, such as the European Commission&apos;s standard contractual clauses. Beyond this, we only share data when the law requires it.</p>

        <h2>How long we keep it</h2>
        <p>For as long as the player or coach is at the academy. After that, only for the time needed to meet legal obligations or deal with possible claims. You can ask us to delete it sooner.</p>

        <h2>Minors</h2>
        <p>Many of our players are minors. When consent is needed and the player is under 14, it is given by their mother, father or guardian. The family can ask at any time to see, correct or delete the minor&apos;s data.</p>

        <h2 id="delete">Your rights and how to ask us to delete your data</h2>
        <p>You can ask to access your data, correct it, delete it, take it elsewhere, restrict its use or object to it. You can also withdraw any permission you have given us, without affecting what was done before.</p>
        <p>To do so, write to {CORREO} with the name of the player or coach and what you would like. We will reply within one month at most. If you disagree with the reply, you can complain to the <a href="https://www.aepd.es" target="_blank" rel="noreferrer">Spanish Data Protection Agency</a>.</p>

        <h2>Cookies</h2>
        <p>The app does not use advertising or tracking cookies. It only stores, in the team&apos;s browsers, the data needed to keep them signed in and remember their preferences.</p>

        <h2>Changes</h2>
        <p>If we change this policy, we will publish the new version here with its date.</p>
      </article>
    </main>
  );
}
