"""Los textos que salen por WhatsApp.

Cuando la aplicación escribe primero, Meta exige una plantilla aprobada: texto
fijo con huecos ({{1}}, {{2}}) y, si lleva, un PDF de cabecera. Reglas suyas que
condicionan la redacción: los huecos no pueden llevar saltos de línea ni ir al
principio o al final, el cuerpo tiene 1.024 caracteres y el pie, 60.

Cambiar un texto de aquí obliga a mandarlo otra vez a aprobar (comando
`whatsapp_plantillas`); con otro nombre, para que el viejo siga valiendo
mientras tanto."""
import re
from dataclasses import dataclass, field

CORREO = "gestion@gtennis.com"
PIE = {
    "ES": "Responde BAJA si no quieres recibir más mensajes.",
    "EN": "Reply STOP if you don't want more messages.",
}
# A los responsables de un torneo UTR les llega siempre: es su aviso de trabajo.
PIE_RESPONSABLE = {"ES": "Aviso automático del torneo de G Tennis."}


@dataclass(frozen=True)
class Plantilla:
    nombre: str
    para_que: str
    cuerpo: dict
    ejemplo: dict
    documento: bool = True
    categoria: str = "UTILITY"
    pie: dict = field(default_factory=lambda: PIE)
    botones: tuple = ()  # respuestas rápidas, hasta 25 letras cada una

    def texto(self, idioma, variables):
        """El cuerpo tal y como se lee en el móvil."""
        idioma = idioma if idioma in self.cuerpo else "ES"
        return re.sub(r"\{\{(\d+)\}\}", lambda m: str(variables[int(m.group(1)) - 1]), self.cuerpo[idioma])

    def huecos(self, idioma):
        return len(set(re.findall(r"\{\{(\d+)\}\}", self.cuerpo[idioma])))


INFORME = Plantilla(
    nombre="informe_jugador_v1",
    para_que="Cuando se envía a la familia un informe aprobado.",
    cuerpo={
        "ES": (
            "Hola. Ya tenéis el informe de {{1}} en G Tennis: lo encontraréis en el PDF de este mensaje.\n\n"
            f"Si queréis comentarlo, escribid a {CORREO} y os contestará su equipo técnico."
        ),
        "EN": (
            "Hello. {{1}}'s report from G Tennis is ready: you will find it in the PDF attached to this message.\n\n"
            f"If you would like to discuss it, write to {CORREO} and the coaching team will get back to you."
        ),
    },
    ejemplo={"ES": ["Ana Pérez"], "EN": ["Ana Pérez"]},
)

CALENDARIO = Plantilla(
    nombre="calendario_torneos_v1",
    para_que="El calendario de torneos de cada mes, cuando lo valida su head coach.",
    cuerpo={
        "ES": (
            "Hola. Este es el calendario de torneos de {{1}} para {{2}}. En el PDF tenéis las fechas, "
            "el lugar y hasta cuándo se puede hacer cada inscripción.\n\n"
            f"Si tenéis alguna duda, escribid a {CORREO}."
        ),
        "EN": (
            "Hello. This is {{1}}'s tournament calendar for {{2}}. The PDF includes the dates, the venue "
            "and the entry deadline of each tournament.\n\n"
            f"If you have any questions, write to {CORREO}."
        ),
    },
    ejemplo={"ES": ["Ana Pérez", "enero y febrero"], "EN": ["Ana Pérez", "January and February"]},
)

CALENDARIO_JUGADOR = Plantilla(
    nombre="calendario_torneos_jugador_v1",
    para_que="El calendario de torneos, al móvil del propio jugador.",
    cuerpo={
        "ES": (
            "Hola. Este es tu calendario de torneos para {{1}}. En el PDF tienes las fechas, "
            "el lugar y hasta cuándo se puede hacer cada inscripción.\n\n"
            f"Si tienes alguna duda, escribe a {CORREO}."
        ),
        "EN": (
            "Hello. This is your tournament calendar for {{1}}. The PDF includes the dates, the venue "
            "and the entry deadline of each tournament.\n\n"
            f"If you have any questions, write to {CORREO}."
        ),
    },
    ejemplo={"ES": ["enero y febrero"], "EN": ["January and February"]},
)

CALENDARIO_ACTUALIZADO = Plantilla(
    nombre="calendario_torneos_actualizado_v1",
    para_que="Cuando el head coach manda a su grupo el calendario con cambios.",
    cuerpo={
        "ES": (
            "Hola. Hay cambios en el calendario de torneos de {{1}} para {{2}}. El PDF de este mensaje "
            "es el que vale ahora.\n\n"
            f"Si tenéis alguna duda, escribid a {CORREO}."
        ),
        "EN": (
            "Hello. There are changes in {{1}}'s tournament calendar for {{2}}. The PDF attached to this "
            "message replaces the previous one.\n\n"
            f"If you have any questions, write to {CORREO}."
        ),
    },
    ejemplo={"ES": ["Ana Pérez", "enero y febrero"], "EN": ["Ana Pérez", "January and February"]},
)

# A los entrenadores, cada tarde. Con esta empieza la charla; lo que sigue va con
# texto libre (`partes.py`).
PARTE = Plantilla(
    nombre="parte_faltas_v1",
    para_que="Cada tarde, al entrenador que tiene faltas apuntadas para mañana.",
    cuerpo={"ES": ("Hola, {{1}}. Para mañana, {{2}}, tienes apuntadas estas faltas: {{3}}.\n\n¿Es correcto?")},
    ejemplo={"ES": ["Santi", "miércoles 16", "Ana Pérez (hasta el 18/12) y Luis Gil (torneo)"]},
    documento=False,
    botones=("Sí, es correcto", "Hay que corregir"),
)

PARTE_SIN_FALTAS = Plantilla(
    nombre="parte_sin_faltas_v1",
    para_que="Cada tarde, al entrenador que no tiene ninguna falta apuntada para mañana.",
    cuerpo={"ES": ("Hola, {{1}}. Para mañana, {{2}}, no tienes apuntada ninguna falta. Les toca entrenar a: {{3}}.\n\n"
                   "¿Vienen todos?")},
    ejemplo={"ES": ["Santi", "miércoles 16", "Ana Pérez, Luis Gil y Eva Ruiz"]},
    documento=False,
    botones=("Vienen todos", "Falta alguno"),
)

# A cualquiera, desde Conversaciones, cuando no ha escrito en las últimas 24
# horas: en cuanto conteste ya se le puede escribir con texto libre (23/12/2026).
ABRIR_CHAT = Plantilla(
    nombre="abrir_chat_v1",
    para_que="Desde Conversaciones, para escribir primero o pasadas 24 horas de su último mensaje.",
    cuerpo={
        "ES": ("Hola, {{1}}. Te escribimos de G Tennis y nos gustaría hablar contigo. "
               "Contéstanos por aquí cuando puedas."),
        "EN": ("Hello, {{1}}. This is G Tennis and we would like to talk to you. "
               "Please reply here when you can."),
    },
    ejemplo={"ES": ["María"], "EN": ["María"]},
    documento=False,
)

# Los torneos UTR que organiza G Tennis (23/12/2026): a los inscritos, estén o no
# en la escuela, y a los responsables de cada torneo. Ver `utr.py`.
UTR_BIENVENIDA = Plantilla(
    nombre="utr_bienvenida_v1",
    para_que="Torneo UTR: a cada inscrito, cuando entra en la lista.",
    cuerpo={
        "ES": ("Hola, {{1}}. Tu inscripción en el torneo UTR de G Tennis del {{2}} está hecha. Soy el asistente virtual del "
               "torneo: pregúntame por aquí lo que necesites sobre tu horario, la pista o las normas, y avísame si no vas a "
               "poder jugar un partido."),
        "EN": ("Hello, {{1}}. Your entry for the G Tennis UTR tournament on {{2}} is confirmed. I am the tournament's virtual "
               "assistant: ask me here anything you need about your schedule, the court or the rules, and let me know if you "
               "will not be able to play a match."),
    },
    ejemplo={"ES": ["Carlos", "domingo 17 de enero"], "EN": ["Carlos", "Sunday 17 January"]},
    documento=False,
)

UTR_HORARIO = Plantilla(
    nombre="utr_horario_v1",
    para_que="Torneo UTR: a cada inscrito, cuando salen los grupos y el horario.",
    cuerpo={
        "ES": ("Hola, {{1}}. Ya está tu horario del torneo UTR de G Tennis del {{2}}. Tu primer partido es a las {{3}} en la "
               "pista {{4}}. Tus rivales son {{5}}. Los partidos siguientes van seguidos, según se liberan las pistas.\n\n"
               "Si no vas a poder jugar alguno, contéstanos por aquí cuanto antes."),
        "EN": ("Hello, {{1}}. Your schedule for the G Tennis UTR tournament on {{2}} is ready. Your first match is at {{3}} on "
               "court {{4}}. Your opponents are {{5}}. The following matches are played one after another as courts become "
               "free.\n\nIf you will not be able to play any of them, please reply here as soon as possible."),
    },
    ejemplo={"ES": ["Carlos", "domingo 17 de enero", "09:30", "3", "Pablo Gil, Luis Sanz y Ana Mora"],
             "EN": ["Carlos", "Sunday 17 January", "09:30", "3", "Pablo Gil, Luis Sanz and Ana Mora"]},
    documento=False,
)

UTR_RIVAL = Plantilla(
    nombre="utr_rival_no_se_presenta_v1",
    para_que="Torneo UTR: al rival de quien confirma que no va a un partido.",
    cuerpo={
        "ES": ("Hola, {{1}}. En el torneo UTR de G Tennis del {{2}}, {{3}} no va a jugar su partido contra ti: lo ganas por "
               "W.O. Tus otros partidos no cambian.\n\n"
               "Para saber cuándo juegas el siguiente, pregunta al responsable del torneo."),
        "EN": ("Hello, {{1}}. In the G Tennis UTR tournament on {{2}}, {{3}} will not play the match against you: you win it by "
               "walkover. Your other matches do not change.\n\n"
               "To find out when you play next, please ask the tournament manager."),
    },
    ejemplo={"ES": ["Pablo", "domingo 17 de enero", "Carlos Ruiz"], "EN": ["Pablo", "Sunday 17 January", "Carlos Ruiz"]},
    documento=False,
)

UTR_RESPONSABLE = Plantilla(
    nombre="utr_responsable_no_se_presenta_v1",
    para_que="Torneo UTR: al responsable, cuando un jugador confirma que no va a un partido.",
    cuerpo={"ES": ("Aviso del torneo UTR del {{1}}: {{2}}, del grupo {{3}}, ha confirmado que no va a jugar contra {{4}}. "
                   "Se gana por W.O.\n\nSu teléfono es {{5}}, por si necesitas llamar.")},
    ejemplo={"ES": ["domingo 17 de enero", "Carlos Ruiz", "B", "Pablo Gil y Luis Sanz", "+34 600 11 22 33"]},
    documento=False,
    pie=PIE_RESPONSABLE,
)

UTR_CONSULTA = Plantilla(
    nombre="utr_responsable_consulta_v1",
    para_que="Torneo UTR: al responsable, con lo que el asistente no puede resolver (un cambio de hora, un retraso…).",
    cuerpo={"ES": ("Aviso del torneo UTR del {{1}}: {{2}} necesita una respuesta tuya. Motivo: {{3}}\n\n"
                   "Su teléfono es {{4}}, por si necesitas llamar.")},
    ejemplo={"ES": ["domingo 17 de enero", "Carlos Ruiz", "Pide jugar su primer partido una hora más tarde.",
                    "+34 600 11 22 33"]},
    documento=False,
    pie=PIE_RESPONSABLE,
)

A_FAMILIAS = (INFORME, CALENDARIO, CALENDARIO_JUGADOR, CALENDARIO_ACTUALIZADO)
A_ENTRENADORES = (PARTE, PARTE_SIN_FALTAS)
A_INSCRITOS = (UTR_BIENVENIDA, UTR_HORARIO, UTR_RIVAL)
A_RESPONSABLES = (UTR_RESPONSABLE, UTR_CONSULTA)
TODAS = {p.nombre: p for p in A_FAMILIAS + A_ENTRENADORES + (ABRIR_CHAT,) + A_INSCRITOS + A_RESPONSABLES}

# Cómo llama Meta a cada idioma.
IDIOMA_META = {"ES": "es", "EN": "en"}

# Respuestas automáticas (texto libre, dentro de las 24 h; no pasan por Meta).
RESPUESTAS = {
    "generica": {
        "ES": (
            "Gracias por escribir. Este número solo manda los informes y los calendarios de G Tennis. "
            f"Hemos pasado tu mensaje al equipo; también puedes escribir a {CORREO}."
        ),
        "EN": (
            "Thank you for your message. This number only sends G Tennis reports and calendars. "
            f"We have passed your message on to the team; you can also write to {CORREO}."
        ),
    },
    "baja": {
        "ES": ("Hecho: no te mandaremos más mensajes por WhatsApp. Los informes y calendarios te seguirán "
               "llegando por correo. Si cambias de idea, responde ALTA."),
        "EN": ("Done: we will not send you any more WhatsApp messages. You will still get reports and calendars "
               "by email. If you change your mind, reply START."),
    },
    "alta": {
        "ES": "Hecho: volverás a recibir por aquí los informes y los calendarios de G Tennis.",
        "EN": "Done: you will receive G Tennis reports and calendars here again.",
    },
    "baja_utr": {
        "ES": ("Hecho: no te mandaremos más mensajes por WhatsApp sobre el torneo UTR. Tu horario y tus resultados los "
               "tienes en UTR. Si cambias de idea, responde ALTA."),
        "EN": ("Done: we will not send you any more WhatsApp messages about the UTR tournament. Your schedule and results "
               "are on UTR. If you change your mind, reply START."),
    },
    "alta_utr": {
        "ES": "Hecho: volverás a recibir por aquí los avisos del torneo UTR de G Tennis.",
        "EN": "Done: you will receive the G Tennis UTR tournament messages here again.",
    },
    "baja_entrenador": {
        "ES": ("Hecho: no te preguntaré más por las faltas. Acuérdate de apuntarlas en la aplicación. "
               "Si cambias de idea, responde ALTA."),
    },
    "alta_entrenador": {"ES": "Hecho: volveré a preguntarte cada tarde por las faltas del día siguiente."},
}


def componentes(plantilla, idioma, ejemplo_pdf=None):
    """La definición que se manda a Meta para aprobar."""
    out = []
    if plantilla.documento:
        cabecera = {"type": "HEADER", "format": "DOCUMENT"}
        if ejemplo_pdf:
            cabecera["example"] = {"header_handle": [ejemplo_pdf]}
        out.append(cabecera)
    out.append({"type": "BODY", "text": plantilla.cuerpo[idioma],
                "example": {"body_text": [plantilla.ejemplo[idioma]]}})
    out.append({"type": "FOOTER", "text": plantilla.pie[idioma]})
    if plantilla.botones:
        out.append({"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": b} for b in plantilla.botones]})
    return out
