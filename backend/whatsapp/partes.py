"""La conversación con los entrenadores sobre quién falta (15/12/2026).

Cada tarde, antes del cierre del día siguiente, se le pregunta a cada entrenador
por sus jugadores: primero si están bien las faltas que ya hay apuntadas y luego
si vienen los demás. Contesta con botones o escribiendo; lo escrito lo lee Claude
(`interprete`), se le repite y **no se guarda nada hasta que dice que sí**.

Las faltas quedan donde siempre y con las mismas reglas que desde la pantalla
(`scheduling.faltas`): a su nombre, marcadas como tardías si el día ya está
cerrado y avisando a quien toca.

Cada pregunta sube `Parte.vuelta`, que va dentro de los botones: así uno viejo,
tocado otra vez, no confirma algo distinto de lo que decía."""
import logging
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import date, time, timedelta

from django.db import connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from academy.models import Entrenador, Jugador, VacacionesEntrenador
from evaluaciones.ia import IANoDisponible
from scheduling import faltas as registro
from scheduling.corte import DOMINGO, cerrado, corte, lunes_y_dia
from scheduling.festivos import bloques_abiertos
from scheduling.models import ESTADOS_EXCLUYENTES, AusenciaJugador, Estado, Semana, SubtipoAusencia
from scheduling.serializers import AusenciaJugadorSerializer

from . import interprete, plantillas, voz
from .interprete import DIAS, MOTIVOS, RATOS
from .models import Ajustes, ContactoEntrenador, Conversacion, Mensaje, Parte, Recibido

log = logging.getLogger(__name__)

P = Parte.Paso
UN_DIA = timedelta(days=1)
MAXIMO_DIAS = 120       # una falta más larga se apunta en la aplicación
MEDIODIA = time(12, 0)  # desde aquí, si escribe él, habla de mañana
TOPE_LISTA = 10         # lo que admite WhatsApp
FILA = 24               # letras de cada nombre de la lista
TOPE_NOMBRES = 700      # para no pasar de las 1.024 letras de un mensaje
ESPERA_REPESCA = timedelta(seconds=90)
INTENTOS = 3
EN_ELLO = timedelta(minutes=15)

RATO_TXT = {"MANANA": "solo por la mañana", "TARDE": "solo por la tarde", "JP": "solo el Junior Program",
            **{t: f"solo {t}" for t in ("M1", "M2", "T1", "T2")}}
VIENE_TXT = {"MANANA": " por la mañana", "TARDE": " por la tarde", "JP": " al Junior Program",
             **{t: f" a {t}" for t in ("M1", "M2", "T1", "T2")}}
# A qué parte del día pertenece cada franja (el Junior Program es de mañana).
FRANJAS = {"M1": "MANANA", "M2": "MANANA", "JP": "MANANA", "T1": "TARDE", "T2": "TARDE"}
MOTIVO_TXT = {**{v: n.lower() for v, n in SubtipoAusencia.choices}, "ENFERMEDAD": "enfermedad", "TORNEO": "torneo"}


# ---------------------------------------------------------------- cómo se dice

def _dia(d, hoy):
    """«mañana, miércoles 16», «hoy, martes 15» o «el viernes 18»."""
    nombre = f"{DIAS[d.weekday()]} {d.day}" + (f"/{d.month}" if (d.month, d.year) != (hoy.month, hoy.year) else "")
    return {0: f"hoy, {nombre}", 1: f"mañana, {nombre}"}.get((d - hoy).days, f"el {nombre}")


def _lista(nombres):
    """«Ana, Luis y Eva», sin pasarse de largo."""
    nombres, quepan, largo = list(nombres), [], 0
    for n in nombres:
        largo += len(n) + 2
        if largo > TOPE_NOMBRES:
            break
        quepan.append(n)
    faltan = len(nombres) - len(quepan)
    if faltan:
        quepan.append(f"{faltan} más")
    return quepan[0] if len(quepan) == 1 else f"{', '.join(quepan[:-1])} y {quepan[-1]}" if quepan else ""


def _hora(h):
    return h.strftime("%H:%M") if h else ""


def _a_hora(texto):
    return time.fromisoformat(texto) if texto else None


# ---------------------------------------------------------------- qué hay apuntado

@dataclass(frozen=True)
class Falta:
    desde: date
    hasta: date
    rato: str = "DIA"
    hora_desde: time | None = None
    hora_hasta: time | None = None
    motivo: str = "SIN_MOTIVO"
    nota: str = ""

    @classmethod
    def de_fila(cls, a):
        motivo = "TORNEO" if a.estado == Estado.EN_TORNEO else a.subtipo or "SIN_MOTIVO"
        return cls(a.fecha_inicio, a.fecha_fin, a.ambito, a.hora_desde, a.hora_hasta, motivo, a.nota)

    @property
    def todo_el_dia(self):
        return self.rato == "DIA" and not self.hora_desde and not self.hora_hasta

    def cuanto(self):
        partes = [RATO_TXT[self.rato]] if self.rato != "DIA" else []
        if self.hora_desde and self.hora_hasta:
            partes.append(f"de {_hora(self.hora_desde)} a {_hora(self.hora_hasta)}")
        elif self.hora_hasta:
            partes.append(f"hasta las {_hora(self.hora_hasta)}")
        elif self.hora_desde:
            partes.append(f"desde las {_hora(self.hora_desde)}")
        return " ".join(partes)

    def resumen(self, fecha):
        """Lo que se pone entre paréntesis en las listas. Los motivos de salud no
        salen: solo se repiten cuando los acaba de decir el entrenador."""
        trozos = ["torneo"] if self.motivo == "TORNEO" else []
        if self.cuanto():
            trozos.append(self.cuanto())
        if self.hasta > fecha:
            trozos.append(f"hasta el {self.hasta.day}/{self.hasta.month}")
        return ", ".join(trozos)

    def para_claude(self):
        return (f"falta del {self.desde.isoformat()} al {self.hasta.isoformat()}, {self.rato}"
                f"{f', {self.cuanto()}' if self.hora_desde or self.hora_hasta else ''}, motivo {self.motivo}")


def _sin_dias(faltas, desde, hasta):
    """Esas faltas sin los días de `desde` a `hasta` (solo en los ensayos)."""
    quedan = []
    for f in faltas:
        if f.hasta < desde or f.desde > hasta:
            quedan.append(f)
            continue
        if f.desde < desde:
            quedan.append(replace(f, hasta=desde - UN_DIA))
        if f.hasta > hasta:
            quedan.append(replace(f, desde=hasta + UN_DIA))
    return quedan


def franjas(rato):
    """Las franjas que toca un rato: todas, las de una parte del día o una sola."""
    return {f for f, parte in FRANJAS.items() if rato in ("DIA", parte, f)}


def se_pisan(a, b):
    """Dos ratos que comparten alguna franja. Una falta de tarde no toca la de
    la mañana por estudios del mismo día (17/12/2026)."""
    return bool(franjas(a) & franjas(b))


def _juntar(faltas):
    """Dos faltas iguales en T1 y en T2 se dicen «solo por la tarde»."""
    for a, b, las_dos in (("M1", "M2", "MANANA"), ("T1", "T2", "TARDE")):
        for f in [x for x in faltas if x.rato == a]:
            otra = next((x for x in faltas if x.rato == b and x.hasta == f.hasta and x.motivo == f.motivo
                         and (x.hora_desde, x.hora_hasta) == (f.hora_desde, f.hora_hasta)), None)
            if otra:
                faltas = [x for x in faltas if x is not f and x is not otra] + [replace(f, rato=las_dos)]
    return faltas


def se_entrena(fecha, rato):
    """¿Hay entreno ese día a esa hora? El miércoles por la tarde, no."""
    from engine.service import FRANJA_CERRADA

    if rato == "DIA":
        return bool(bloques_abiertos(fecha))
    bloque = {"M": "MANANA", "J": "MANANA", "T": "TARDE"}[rato[0]]
    return bloque in bloques_abiertos(fecha) and (fecha.weekday(), rato) not in FRANJA_CERRADA


def _de_cambio(c):
    return Falta(date.fromisoformat(c["desde"]), date.fromisoformat(c["hasta"]), c["rato"], _a_hora(c["hora_desde"]),
                 _a_hora(c["hora_hasta"]), c["motivo"], c["nota"])


def sus_jugadores(entrenador):
    """Los de su columna de Grupos (los gestiona o comparte la gestión); quien
    gestiona a todos (dirección: Sergio, Iván), toda la academia, como en la
    aplicación. Ni los de Competición de tardes, que no salen en el cuadrante,
    ni los invitados, ni quien ya se ha ido."""
    qs = (Jugador.objects.filter(activo=True)
          .filter(Q(fecha_baja__isnull=True) | Q(fecha_baja__gte=timezone.localdate()))
          .exclude(escuela__solo_informes=True).filter(invitaciones__isnull=True))
    if not entrenador.gestiona_todos_jugadores:
        qs = qs.filter(Q(entrenador_responsable=entrenador) | Q(cogestores=entrenador))
    return qs.distinct().order_by("nombre")


def les_toca(fecha):
    """Los que ese día deberían entrenar, vengan o no: la regla del cuadrante."""
    from engine.service import quien_viene

    lunes, dia = lunes_y_dia(fecha)
    if dia == DOMINGO:
        return set()
    return set(quien_viene(Semana.objects.filter(fecha_inicio=lunes).first() or Semana(fecha_inicio=lunes), dia,
                           bloques_abiertos(fecha)))


class Situacion:
    """Cómo está el día para un entrenador, con lo que se haya dicho en un ensayo."""

    def __init__(self, parte, toca=None):
        self.parte, self.fecha = parte, parte.fecha
        # Dirección habla de cualquiera: no se le pregunta por «los demás».
        self.toda = parte.entrenador.gestiona_todos_jugadores
        self.suyos = {j.pk: j for j in sus_jugadores(parte.entrenador)}
        toca = les_toca(parte.fecha) if toca is None else toca
        self.les_toca = [j for j in self.suyos.values() if j.pk in toca]
        self._faltas = {}
        # También las de hoy: si se pregunta por el lunes, puede hablar de «esta tarde».
        desde = min(timezone.localdate(), parte.fecha - UN_DIA)
        for a in (AusenciaJugador.objects.filter(jugador__in=self.suyos, estado__in=ESTADOS_EXCLUYENTES,
                                                 fecha_fin__gte=desde).order_by("fecha_inicio", "pk")):
            self._faltas.setdefault(a.jugador_id, []).append(Falta.de_fila(a))
        if parte.ensayo:
            for c in parte.guardado:
                self._ensayar(c)

    def _ensayar(self, c):
        f = _de_cambio(c)
        antes = self._faltas.get(c["jugador"], [])
        otras = [g for g in antes if not se_pisan(g.rato, f.rato)]
        quedan = otras + _sin_dias([g for g in antes if se_pisan(g.rato, f.rato)], f.desde, f.hasta)
        self._faltas[c["jugador"]] = quedan + ([f] if c["accion"] == "falta" else [])

    def faltas(self, jugador, desde=None, hasta=None, rato="DIA"):
        desde, hasta = desde or self.fecha, hasta or desde or self.fecha
        return [f for f in self._faltas.get(jugador, [])
                if f.desde <= hasta and f.hasta >= desde and se_pisan(f.rato, rato)]

    def ese_dia(self, jugador):
        """Las que le quitan entreno ese día: una de tarde, en miércoles, no."""
        return _juntar([f for f in self.faltas(jugador) if se_entrena(self.fecha, f.rato)])

    @property
    def faltan(self):
        return [j for j in self.les_toca if self.ese_dia(j.pk)]

    @property
    def resto(self):
        return [j for j in self.les_toca if not self.ese_dia(j.pk)]

    @property
    def por_saber(self):
        """El resto, menos los que ya ha dicho que sí vienen."""
        dicho = {c["jugador"] for c in self.parte.guardado if c["accion"] == "viene"
                 and c["desde"] <= self.fecha.isoformat() <= c["hasta"]}
        return [j for j in self.resto if j.pk not in dicho]

    def detalle(self, j):
        return "; ".join(dict.fromkeys(x for x in (f.resumen(self.fecha) for f in self.ese_dia(j.pk)) if x))

    def nombre(self, j):
        detalle = self.detalle(j)
        return f"{j.nombre} ({detalle})" if detalle else j.nombre


# ---------------------------------------------------------------- la charla

SI = {"SI", "SII", "OK", "VALE", "CORRECTO", "SI CORRECTO", "SI ES CORRECTO", "PERFECTO", "ESTA BIEN", "SI VALE", "SI GRACIAS",
      "OK GRACIAS", "SI GUARDAR", "GUARDAR", "GUARDALO", "SI GUARDALO"}
NO = {"NO", "NO ES CORRECTO", "HAY QUE CORREGIR", "FALTA ALGUNO"}
TODOS = {"TODOS", "VIENEN TODOS", "SI VIENEN TODOS", "SI TODOS", "TODOS VIENEN", "VIENEN"}
ADIOS = {"GRACIAS", "MUCHAS GRACIAS", "GENIAL", "PERFECTO GRACIAS", "VALE GRACIAS", "HASTA MANANA", "DE NADA"} | SI


class Charla:
    """Un turno de la conversación: entra lo que ha dicho el entrenador y en
    `salida` quedan los mensajes que hay que mandarle."""

    def __init__(self, parte, ahora=None):
        self.parte = parte
        self.hoy = timezone.localdate(ahora)
        self.ahora = ahora or timezone.now()
        self.sit = Situacion(parte)
        self.salida = []

    @property
    def dia(self):
        return _dia(self.parte.fecha, self.hoy)

    @property
    def nombre(self):
        return (self.parte.entrenador.nombre.split() or [""])[0]

    # ------------------------------------------------------------ decir

    def _decir(self, texto, opciones=None, **campos):
        contacto = getattr(self.parte.entrenador, "whatsapp", None)
        self.salida.append(Mensaje.objects.create(
            tipo=Mensaje.Tipo.PARTE, parte=self.parte, quien=self.parte.entrenador.nombre[:40], texto=texto,
            telefono="" if self.parte.ensayo or contacto is None else contacto.telefono, opciones=opciones or {},
            estado=Mensaje.Estado.SIMULADO if self.parte.ensayo else Mensaje.Estado.PENDIENTE, **campos))

    def _id(self, accion):
        return f"{self.parte.pk}:{self.parte.vuelta}:{accion}"

    def _botones(self, *pares):
        return {"botones": [{"id": self._id(a), "titulo": t} for a, t in pares]}

    def _elegir(self, jugadores):
        return {"abrir": "Elegir jugador", "lista": [
            {"id": self._id(f"j{j.pk}"),
             "titulo": j.nombre if len(j.nombre) <= FILA else f"{j.nombre[:FILA - 1].rstrip()}…",
             "detalle": self.sit.detalle(j)[:72]}
            for j in jugadores[:TOPE_LISTA]]}

    def _pasar(self, paso, propuesta=None, antes=""):
        """Cambia de paso y hace su pregunta. Si ya había contado el día entero,
        un cambio posterior no vuelve a preguntar por los demás (`contado`)."""
        propuesta = dict(propuesta or {})
        if self.parte.paso == P.HECHO or self.parte.propuesta.get("contado"):
            propuesta["contado"] = True
        self.parte.paso, self.parte.propuesta = paso, propuesta
        self.parte.cerrado_en = self.ahora if paso == P.HECHO else None
        self._preguntar(antes)

    def _preguntar(self, antes=""):
        """La pregunta del paso en el que está (otra vez, si hace falta)."""
        self.parte.vuelta += 1
        texto, opciones = getattr(self, f"_p_{self.parte.paso.lower()}")()
        self._decir(f"{antes} {texto}".strip(), opciones)

    def _p_confirmar(self):
        return (f"Para {self.dia}, tienes apuntadas estas faltas: {_lista(map(self.sit.nombre, self.sit.faltan))}.\n\n"
                "¿Es correcto?", self._botones(("si", "Sí, es correcto"), ("no", "Hay que corregir")))

    def _p_resto(self):
        faltan, resto = self.sit.faltan, self.sit.por_saber
        nombres = _lista(j.nombre for j in resto)
        if len(resto) == 1:
            pregunta = f"¿Y {nombres}? ¿Viene?" if faltan else f"¿Viene {nombres} {self.dia}?"
            botones = self._botones(("si", "Sí, viene"), ("no", "No viene"))
        else:
            pregunta = (f"¿Y los demás: {nombres}? ¿Vienen todos?" if faltan else
                        f"Para {self.dia}, les toca entrenar a: {nombres}.\n\n¿Vienen todos?")
            botones = self._botones(("si", "Vienen todos"), ("no", "Falta alguno"))
        return pregunta, botones

    def _p_dime(self):
        if self.sit.toda:
            return ("Dime qué hay que apuntar, de quien sea. Por ejemplo: «Eva Ruiz tiene médico y llega a las 11» "
                    "o «Luis Gil sí viene».", {})
        if self.parte.propuesta.get("modo") == "viene" and self.sit.faltan:
            return ("¿Quién sí viene? Tócale en la lista o escríbeme qué hay que cambiar, por ejemplo: «Luis sí viene» "
                    "o «Ana falta solo por la mañana».", self._elegir(self.sit.faltan))
        if not self.sit.resto:
            return "Escríbeme qué hay que cambiar.", {}
        return ("¿Quién falta? Tócale en la lista o escríbemelo todo junto, por ejemplo: «Eva tiene médico y llega a "
                "las 11».", self._elegir(self.sit.resto))

    def _p_rato(self):
        j = self.sit.suyos[self.parte.propuesta["jugador"]]
        return f"{j.nombre}: ¿a qué falta {self.dia}?", self._botones(
            ("DIA", "Todo el día"), ("MANANA", "Solo la mañana"), ("TARDE", "Solo la tarde"))

    def _p_guardar(self):
        cambios = self.parte.propuesta["cambios"]
        lineas = [f"• {self._cambio(c)}" for c in cambios]
        texto = "Apunto:\n" + "\n".join(lineas)
        cerrados = [c for c in cambios if cerrado(date.fromisoformat(c["desde"]), self.ahora)]
        if cerrados:
            texto += "\n\nEse cuadrante ya está hecho y no cambia solo: lo tienen que arreglar a mano."
        if any(c["accion"] == "falta" and c["motivo"] == "SIN_MOTIVO" for c in cambios):
            texto += "\n\nSi quieres que conste el motivo, escríbemelo antes."
        return f"{texto}\n\n¿Lo guardo?", self._botones(("si", "Sí, guárdalo"), ("no", "No"))

    def _p_hecho(self):
        if self.sit.toda:
            return f"Perfecto, {self.nombre}. Si hay algo más, escríbemelo por aquí.", {}
        faltan = self.sit.faltan
        como = (f"para {self.dia}, faltan {_lista(map(self.sit.nombre, faltan))}" if len(faltan) > 1 else
                f"para {self.dia}, falta {self.sit.nombre(faltan[0])}" if faltan else
                f"{self.dia}, vienen todos" if self.sit.les_toca else f"{self.dia}, no te toca nadie")
        return f"Perfecto, {self.nombre}: {como}. Si cambia algo, escríbemelo por aquí.", {}

    def _cambio(self, c):
        nombre, f = self.sit.suyos[c["jugador"]].nombre, _de_cambio(c)
        varios = f.hasta > f.desde
        if c["accion"] == "viene":
            parte = VIENE_TXT.get(f.rato, "")
            if varios:
                return (f"{nombre} sí viene{parte} desde {_dia(f.desde, self.hoy)}: le quito la falta que tenía hasta "
                        f"{_dia(f.hasta, self.hoy)}.")
            return f"{nombre} sí viene {_dia(f.desde, self.hoy)}{',' + parte if parte else ''}: le quito la falta."
        cuando = (f"desde {_dia(f.desde, self.hoy)}, hasta {_dia(f.hasta, self.hoy)}" if varios
                  else _dia(f.desde, self.hoy))
        motivo = [MOTIVO_TXT[f.motivo]] if f.motivo in MOTIVO_TXT else []
        detalle = ", ".join(motivo + ([f.nota] if f.nota else []))
        texto = f"{nombre} falta {cuando}" + (f", {f.cuanto()}" if f.cuanto() else "") + (f" ({detalle})" if detalle else "")
        return texto + ("; cambia lo que tenía apuntado." if self.sit.faltas(c["jugador"], f.desde, f.hasta, f.rato)
                        else ".")

    # ------------------------------------------------------------ empezar

    def abrir(self):
        """El primer mensaje del día: va con plantilla, que es como Meta deja
        escribir a quien no ha escrito antes."""
        faltan = self.sit.faltan
        plantilla = plantillas.PARTE if faltan else plantillas.PARTE_SIN_FALTAS
        dia = f"{DIAS[self.parte.fecha.weekday()]} {self.parte.fecha.day}"
        variables = [self.nombre, dia, _lista(map(self.sit.nombre, faltan) if faltan else
                                              (j.nombre for j in self.sit.resto))]
        self.parte.paso, self.parte.propuesta = P.CONFIRMAR if faltan else P.RESTO, {}
        self.parte.vuelta += 1
        self.parte.preguntado_en, self.parte.cerrado_en = self.ahora, None
        texto = plantilla.texto("ES", variables)
        if (self.parte.fecha - self.hoy).days != 1:  # un ensayo en víspera de domingo
            texto = texto.replace("Para mañana, ", "Para el ", 1)
        self._decir(texto,
                    self._botones(*zip(("si", "no"), plantilla.botones)),
                    plantilla=plantilla.nombre, variables=variables)

    # ------------------------------------------------------------ atender

    def atender(self, boton="", texto="", tipo="text"):
        self.parte.contestado_en = self.parte.contestado_en or self.ahora
        if boton:
            self._boton(boton)
        elif tipo in voz.AUDIOS:  # se ha escuchado, pero no dice nada que se entienda
            self._decir("No he entendido el audio. ¿Me lo repites o me lo escribes?")
        elif tipo != "text" or not texto.strip():
            self._decir("Entiendo los mensajes escritos y los audios, pero no las fotos ni los vídeos. "
                        "¿Me lo escribes?")
        else:
            self._texto(texto.strip()[:1500])
        self.parte.save()
        return self.salida

    def _boton(self, boton):
        _, vuelta, accion = boton.split(":", 2)
        if self.parte.fecha < self.hoy:
            return self._decir("Esa pregunta era de un día que ya ha pasado. Si falta alguien, escríbemelo.")
        if int(vuelta) != self.parte.vuelta:
            return self._preguntar("Ese botón era de una pregunta anterior.")
        paso = self.parte.paso
        if accion == "si":
            self._si()
        elif accion == "no":
            self._no()
        elif paso == P.DIME and accion.startswith("j") and accion[1:].isdigit():
            self._elegido(int(accion[1:]))
        elif paso == P.RATO and accion in ("DIA", "MANANA", "TARDE"):
            self._proponer([self._falta(self.parte.propuesta["jugador"], accion)])
        else:
            self._preguntar()

    def _si(self):
        paso = self.parte.paso
        if paso == P.CONFIRMAR and self.sit.por_saber:
            self._pasar(P.RESTO, antes="Vale.")
        elif paso in (P.CONFIRMAR, P.RESTO):
            self._pasar(P.HECHO)
        elif paso == P.GUARDAR:
            self._guardar()
        else:
            self._preguntar()

    def _no(self):
        paso = self.parte.paso
        if paso == P.CONFIRMAR:
            self._pasar(P.DIME, {"modo": "viene"})
        elif paso == P.RESTO and len(self.sit.por_saber) == 1:
            self._elegido(self.sit.por_saber[0].pk)
        elif paso == P.GUARDAR:
            self._pasar(P.DIME, {"modo": self.parte.propuesta.get("modo", "falta")}, antes="No guardo nada.")
        else:
            self._pasar(P.DIME, {"modo": "falta"})

    def _falta(self, jugador, rato):
        dia = self.parte.fecha.isoformat()
        return {"jugador": jugador, "accion": "falta", "desde": dia, "hasta": dia, "rato": rato, "hora_desde": "",
                "hora_hasta": "", "motivo": "SIN_MOTIVO", "nota": ""}

    def _elegido(self, pk):
        """Ha tocado un nombre de la lista."""
        if pk not in self.sit.suyos:
            return self._preguntar("Ese jugador ya no está en tu grupo.")
        if self.parte.propuesta.get("modo") == "viene":
            return self._proponer([{**self._falta(pk, "DIA"), "accion": "viene", "hasta": ""}], modo="viene")
        if len(bloques_abiertos(self.parte.fecha)) == 2:
            return self._pasar(P.RATO, {"jugador": pk})
        self._proponer([self._falta(pk, "DIA")])

    def _texto(self, texto):
        from .servicio import _clave

        clave, paso = _clave(texto), self.parte.paso
        if paso == P.HECHO and (clave in ADIOS or "GRACIAS" in (palabras := clave.split()) and len(palabras) <= 4):
            return  # a un «gracias» no se contesta
        if clave in SI and paso in (P.CONFIRMAR, P.RESTO, P.GUARDAR):
            return self._si()
        if clave in NO and paso in (P.CONFIRMAR, P.RESTO, P.GUARDAR):
            return self._no()
        if clave in TODOS and paso in (P.RESTO, P.DIME):
            return self._todos()
        try:
            d = interprete.leer(
                texto, hoy=self.hoy, fecha=self.parte.fecha, charla=self._ultimos(),
                pendientes=self.parte.propuesta.get("cambios") if paso == P.GUARDAR else [],
                jugadores=[(j.pk, j.nombre, self._estado(j)) for j in self.sit.suyos.values()])
        except IANoDisponible:
            log.warning("WhatsApp: Claude no ha podido leer lo de %s", self.parte.entrenador, exc_info=True)
            no_leo = "Ahora mismo no puedo leer lo que escribes. Usa los botones o apúntalo en la aplicación."
            if paso == P.HECHO:
                return self._pasar(P.DIME, {"modo": "falta"}, antes=no_leo)
            return self._preguntar(no_leo)
        que = d.get("intencion")
        if que == "cambios" and d.get("cambios"):
            self._proponer(d["cambios"], resto=bool(d.get("resto_viene")))
        elif que == "si" and paso != P.HECHO:
            self._si()
        elif que == "no":
            self._no()
        elif que == "vienen_todos":
            self._todos()
        elif que == "duda" and (d.get("pregunta") or "").strip():
            if paso == P.HECHO:
                self.parte.paso, self.parte.propuesta, self.parte.cerrado_en = P.DIME, {"modo": "falta"}, None
            self._decir(d["pregunta"].strip()[:600])
        elif paso == P.HECHO:
            self._decir(f"Por aquí solo llevo las faltas de tus jugadores. Para lo demás, escribe a {plantillas.CORREO}.")
        else:
            self._preguntar("Por aquí solo llevo las faltas de tus jugadores.")

    def _todos(self):
        paso = self.parte.paso
        if paso == P.GUARDAR:
            self.parte.propuesta["resto"] = True
            self._preguntar()
        elif paso == P.CONFIRMAR:
            self._preguntar("Antes dime si lo que ya hay apuntado está bien.")
        else:
            self._pasar(P.HECHO)

    def _estado(self, j):
        faltas = self.sit.faltas(j.pk, min(self.hoy, self.parte.fecha), self.parte.fecha + MAXIMO_DIAS * UN_DIA)
        toca = "entrena ese día" if j in self.sit.les_toca else "ese día no le toca entrenar"
        return "; ".join([toca, *(f.para_claude() for f in faltas)])

    def _ultimos(self, cuantos=6):
        """Los últimos mensajes, para entender un «Ruiz» suelto detrás de «¿Qué Eva?»."""
        lineas = [(m.creado_en, f"Aplicación: {m.texto}") for m in self.parte.mensajes.order_by("-pk")[:cuantos]]
        lineas += [(r.recibido_en, f"Entrenador: {r.texto}") for r in
                   self.parte.recibidos.filter(atender=False).order_by("-pk")[:cuantos]]
        return "\n".join(t for _, t in sorted(lineas)[-cuantos:])

    # ------------------------------------------------------------ proponer y guardar

    def _proponer(self, cambios, resto=False, modo="falta"):
        """Repite lo entendido y espera el «sí». Lo que no cuadra no se propone."""
        limpios, pegas = [], []
        for c in cambios:
            try:
                limpio = self._limpiar(c)
            except ValueError as e:
                pegas.append(str(e))
                continue
            limpios = [x for x in limpios if not (x["jugador"] == limpio["jugador"] and x["desde"] == limpio["desde"])]
            limpios.append(limpio)
        antes = " ".join(dict.fromkeys(pegas))
        if not limpios:
            return self._preguntar(antes)
        self._pasar(P.GUARDAR, {"cambios": limpios, "resto": resto, "modo": modo}, antes=f"{antes}\n\n" if antes else "")

    def _limpiar(self, c):
        """Comprueba un cambio y lo deja listo para guardar. ValueError con lo
        que hay que decirle si no puede ser."""
        j = self.sit.suyos.get(c.get("jugador"))
        if j is None:
            raise ValueError("Hay uno que no encuentro en tu grupo.")
        try:
            desde = date.fromisoformat(c.get("desde") or self.parte.fecha.isoformat())
            hasta = date.fromisoformat(c["hasta"]) if c.get("hasta") else None
            h_desde, h_hasta = (_a_hora(c.get(k) or "") for k in ("hora_desde", "hora_hasta"))
        except ValueError:
            raise ValueError(f"No me ha quedado clara la fecha de {j.nombre}.")
        if c.get("dia") == "HOY" and desde != self.hoy:
            # Ha dicho «hoy» o «esta tarde» y la fecha que viene es la del día por
            # el que se pregunta (18/12/2026): manda lo que ha dicho.
            hasta = self.hoy if hasta == desde else hasta
            desde = self.hoy
        if c.get("accion") == "viene":
            # Solo la falta de esa parte del día: si dice que viene por la
            # tarde, la de la mañana se queda (17/12/2026).
            rato = c.get("rato") if c.get("rato") in RATOS else "DIA"
            suyas = self.sit.faltas(j.pk, desde, hasta or desde, rato)
            if not suyas:
                parte = VIENE_TXT.get(rato, "")
                raise ValueError(f"{j.nombre} no tenía ninguna falta apuntada {_dia(desde, self.hoy)}"
                                 f"{',' + parte if parte else ''}.")
            if any(not franjas(g.rato) <= franjas(rato) for g in suyas):
                raise ValueError(f"{j.nombre} tiene apuntada una falta de más rato. ¿A qué parte del día sigue "
                                 "faltando?")
            hasta = min(hasta or date.max, max(f.hasta for f in suyas))
            desde = max(desde, self.hoy, min(f.desde for f in suyas))
            f = Falta(desde, hasta, rato)
        else:
            hasta = hasta or desde
            f = Falta(desde, hasta, c.get("rato") if c.get("rato") in RATOS else "DIA", h_desde, h_hasta,
                      c.get("motivo") if c.get("motivo") in MOTIVOS else "SIN_MOTIVO",
                      " ".join(str(c.get("nota") or "").split())[:200])
        if f.desde < self.hoy:
            raise ValueError(f"Lo de {j.nombre} es de un día que ya ha pasado: eso hay que cambiarlo en la aplicación.")
        if f.hasta < f.desde or (f.hasta - f.desde).days > MAXIMO_DIAS:
            raise ValueError(f"No me cuadran las fechas de {j.nombre}.")
        if (f.hora_desde or f.hora_hasta) and (f.hasta > f.desde or (f.hora_desde and f.hora_hasta
                                                                    and f.hora_hasta <= f.hora_desde)):
            raise ValueError(f"No me cuadran las horas de {j.nombre}.")
        if c.get("accion") != "viene" and f.desde == f.hasta and not se_entrena(f.desde, f.rato):
            raise ValueError(f"{_dia(f.desde, self.hoy).capitalize()}, no hay entreno a esa hora: no hace falta "
                             f"apuntar lo de {j.nombre}.")
        if c.get("accion") != "viene" and any(
                g.desde <= f.desde and g.hasta >= f.hasta and (g.rato, g.hora_desde, g.hora_hasta)
                == (f.rato, f.hora_desde, f.hora_hasta) and f.motivo in (g.motivo, "SIN_MOTIVO") and f.nota in (g.nota, "")
                for g in self.sit.faltas(j.pk, f.desde, f.hasta)):
            raise ValueError(f"Lo de {j.nombre} ya estaba apuntado.")
        return {"jugador": j.pk, "accion": "viene" if c.get("accion") == "viene" else "falta",
                "desde": f.desde.isoformat(), "hasta": f.hasta.isoformat(), "rato": f.rato,
                "hora_desde": _hora(f.hora_desde), "hora_hasta": _hora(f.hora_hasta), "motivo": f.motivo, "nota": f.nota}

    def _guardar(self):
        cambios = self.parte.propuesta["cambios"]
        resto = self.parte.propuesta.get("resto") or self.parte.propuesta.get("contado")
        cambios = [c for c in cambios if c["jugador"] in self.sit.suyos]
        if not self.parte.ensayo:
            for c in cambios:
                _apuntar(c, self.parte.entrenador, self.sit.suyos[c["jugador"]])
        self.parte.guardado = [*self.parte.guardado, *cambios]
        self.sit = Situacion(self.parte)
        self._pasar(P.HECHO if resto or self.sit.toda or not self.sit.por_saber else P.RESTO, antes="Guardado.")


def _apuntar(c, entrenador, jugador):
    """Guarda un cambio ya confirmado, como si lo hubiera hecho en Faltas."""
    f = _de_cambio(c)
    viene = c["accion"] == "viene"
    for fila in AusenciaJugador.objects.filter(jugador=jugador, estado__in=ESTADOS_EXCLUYENTES,
                                               fecha_inicio__lte=f.hasta, fecha_fin__gte=f.desde):
        if not se_pisan(fila.ambito, f.rato):
            continue  # otra parte del día: la falta de la mañana no se toca al hablar de la tarde
        # Si va a seguir faltando todo el día, quitar lo de antes no es «ya viene».
        registro.quitar(fila, max(f.desde, fila.fecha_inicio), min(f.hasta, fila.fecha_fin), entrenador.user,
                        avisando=viene or not f.todo_el_dia)
    if viene:
        return
    s = AusenciaJugadorSerializer(data={
        "jugador": jugador.pk, "fecha_inicio": f.desde, "fecha_fin": f.hasta, "ambito": f.rato,
        "hora_desde": f.hora_desde, "hora_hasta": f.hora_hasta, "nota": f.nota,
        "estado": Estado.EN_TORNEO if f.motivo == "TORNEO" else Estado.AUSENCIA_JUGADOR,
        "subtipo": f.motivo if f.motivo in SubtipoAusencia.values else ""})
    s.is_valid(raise_exception=True)
    registro.tras_guardar(s.save(declarada_por=entrenador, creada_por=entrenador.user), entrenador.user)


# ---------------------------------------------------------------- preguntar cada tarde

def hora_de_preguntar(fecha, antelacion=None):
    """El momento en que sale la pregunta sobre `fecha`."""
    minutos = Ajustes.actuales().parte_antelacion if antelacion is None else antelacion
    return corte(fecha) - timedelta(minutes=minutos)


def esta_fuera(entrenador, fecha):
    """De vacaciones o de baja todo el día. De torneo sí se le pregunta: los que
    no han ido con él siguen entrenando."""
    for v in VacacionesEntrenador.objects.filter(entrenador=entrenador, fecha_inicio__lte=fecha, fecha_fin__gte=fecha,
                                                 ambito="DIA", hora_desde__isnull=True, hora_hasta__isnull=True):
        if "torneo" not in v.motivo.lower():
            return v.motivo or "fuera"
    return ""


def preguntar(ahora=None):
    """Lo llama el programador cada minuto: a su hora, abre la conversación de
    cada entrenador, una vez. Pasado el cierre ya no pregunta."""
    ahora = ahora or timezone.now()
    ajustes = Ajustes.actuales()
    fecha = timezone.localdate(ahora) + UN_DIA
    if not ajustes.parte_activo or fecha.weekday() == DOMINGO:
        return 0
    if not hora_de_preguntar(fecha, ajustes.parte_antelacion) <= ahora < corte(fecha):
        return 0
    ya = {p.entrenador_id: p for p in Parte.objects.filter(fecha=fecha, ensayo=False)}
    quienes = [c.entrenador for c in ContactoEntrenador.objects.filter(
        acepta=True, baja_en__isnull=True, entrenador__activo=True).select_related("entrenador__user")
        if c.entrenador_id not in ya or not (ya[c.entrenador_id].preguntado_en or ya[c.entrenador_id].paso == P.HECHO)]
    if not quienes:
        return 0
    toca, n = les_toca(fecha), 0
    for ent in quienes:
        # Dirección no recibe la pregunta de la tarde: le tocaría toda la academia.
        if ent.gestiona_todos_jugadores or esta_fuera(ent, fecha) or not any(j.pk in toca for j in sus_jugadores(ent)):
            continue
        try:
            with transaction.atomic():
                ContactoEntrenador.objects.select_for_update().get(entrenador=ent)
                parte, _ = Parte.objects.get_or_create(entrenador=ent, fecha=fecha, ensayo=False)
                if parte.preguntado_en or parte.paso == P.HECHO:
                    continue
                if parte.recibidos.filter(recibido_en__gte=ahora - EN_ELLO).exists():
                    continue  # está escribiendo ahora mismo: en otro minuto
                Charla(parte, ahora).abrir()
                parte.save()
                # Se le pregunta: lo que conteste lo tiene que apuntar el asistente.
                Conversacion.vuelve_el_asistente(ent.whatsapp.telefono)
            n += 1
        except Exception:  # noqa: BLE001 — que uno no deje sin preguntar a los demás
            log.exception("WhatsApp: no se ha podido preguntar a %s", ent)
    return n


# ---------------------------------------------------------------- contestar

def dia_del_que_habla(entrenador, ahora=None):
    """Si escribe él sin que se le pregunte: por la mañana habla de hoy; desde
    mediodía, del siguiente día en que le toca entrenar a alguno suyo."""
    local = timezone.localtime(ahora or timezone.now())
    desde = local.date() + (UN_DIA if local.time() >= MEDIODIA else timedelta(0))
    suyos = set(sus_jugadores(entrenador).values_list("pk", flat=True))
    dias = [desde + i * UN_DIA for i in range(7)]
    return next((d for d in dias if suyos & les_toca(d)), next(d for d in dias if d.weekday() != DOMINGO))


def _parte_de(r, ahora):
    """La conversación a la que pertenece lo que ha mandado."""
    if r.boton:
        pk = r.boton.split(":")[0]
        p = Parte.objects.filter(pk=pk if pk.isdigit() else 0, entrenador=r.entrenador, ensayo=False).first()
        if p is not None and r.boton.count(":") == 2 and r.boton.split(":")[1].isdigit():
            return p
        r.boton = ""
    # Aún no se le ha preguntado nada: se espera a que diga quién falta.
    return Parte.objects.get_or_create(entrenador=r.entrenador, fecha=dia_del_que_habla(r.entrenador, ahora),
                                       ensayo=False, defaults={"paso": P.DIME, "propuesta": {"modo": "falta"}})[0]


def atender(pk, ahora=None):
    """Contesta a un mensaje de un entrenador. Los del mismo entrenador van de
    uno en uno, aunque lleguen a la vez."""
    from . import servicio

    r = Recibido.objects.filter(pk=pk, atender=True).first()
    if r is None or r.entrenador_id is None:
        return []
    intento = r.atender_intentos + 1
    Recibido.objects.filter(pk=pk).update(atender_intentos=F("atender_intentos") + 1)
    try:
        if r.adjunto and not r.transcrito:  # una nota de voz: primero, a texto (fuera del cerrojo: tarda)
            voz.transcribir(r, "es", [j.nombre for j in sus_jugadores(r.entrenador)])
        with transaction.atomic():
            ContactoEntrenador.objects.select_for_update().get(entrenador=r.entrenador_id)
            r = Recibido.objects.select_related("entrenador__user", "entrenador__whatsapp").get(pk=pk)
            if not r.atender:
                return []
            parte = _parte_de(r, ahora)
            parte.entrenador = r.entrenador
            escrito = r.tipo in ("button", "interactive") or (r.transcrito and r.texto.strip())
            salida = Charla(parte, ahora).atender(r.boton, r.texto, "text" if escrito else r.tipo)
            r.parte, r.atender = parte, False
            r.save(update_fields=["parte", "atender", "boton"])
    except Exception as e:  # noqa: BLE001
        definitivo = isinstance(e, voz.NoSeHaPodido) and e.definitivo
        if not definitivo:
            log.exception("WhatsApp: no se ha podido atender el mensaje %s", pk)
            if intento < INTENTOS:
                return []  # lo repesca el programador
        Recibido.objects.filter(pk=pk).update(atender=False)
        r.refresh_from_db(fields=["transcrito"])
        texto = (str(e) if definitivo
                 else "No he podido escuchar tu audio. ¿Me lo escribes, por favor?" if r.adjunto and not r.transcrito
                 else "No he podido apuntar lo último que me has dicho. Apúntalo en la aplicación, por favor.")
        salida = [Mensaje.objects.create(
            tipo=Mensaje.Tipo.RESPUESTA, telefono=r.telefono, quien=r.entrenador.nombre[:40], texto=texto)]
    for m in salida:
        servicio.despachar(m)
    return salida


def atender_pendientes(ahora=None):
    """Los que se quedaron a medias (el servidor se reinició mientras tanto),
    también los de las familias (`asistente.py`)."""
    from . import asistente

    ahora = ahora or timezone.now()
    n = 0
    for pk in (Recibido.objects.filter(atender=True, recibido_en__lt=ahora - ESPERA_REPESCA)
               # Un audio puede llevar unos minutos: mientras, no se escucha dos veces.
               .exclude(adjunto__gt="", transcrito=False, recibido_en__gt=ahora - voz.ESCUCHANDO)
               .order_by("pk").values_list("pk", flat=True)[:20]):
        if not atender(pk):
            asistente.atender(pk)  # el de una familia; si no lo es, no hace nada
        n += 1
    return n


def en_segundo_plano(pk):
    """Meta espera que se le conteste enseguida, y leer un texto lleva unos
    segundos: se atiende aparte. Si se corta, lo repesca el programador."""
    def corre():
        try:
            atender(pk)
        finally:
            connection.close()

    threading.Thread(target=corre, daemon=True).start()


# ---------------------------------------------------------------- ensayar desde la pantalla

def ensayar(entrenador, usuario):
    """Empieza una conversación de mentira, haciendo de ese entrenador: con sus
    jugadores y sus faltas de verdad, pero sin mandar ni apuntar nada."""
    Parte.objects.filter(ensayo=True, ensayado_por=usuario).delete()
    manana = timezone.localdate() + UN_DIA
    suyos = set(sus_jugadores(entrenador).values_list("pk", flat=True))
    fecha = next((d for d in (manana + i * UN_DIA for i in range(7)) if suyos & les_toca(d)), manana)
    with transaction.atomic():
        parte = Parte.objects.create(entrenador=entrenador, fecha=fecha, ensayo=True, ensayado_por=usuario)
        c = Charla(parte)
        if entrenador.gestiona_todos_jugadores:  # a dirección no se le pregunta: escribe él
            c._pasar(P.DIME, {"modo": "falta"}, antes=f"Hola, {c.nombre}.")
        else:
            c.abrir()
        parte.save()
    return parte


def decir_en_ensayo(parte, texto="", boton=""):
    with transaction.atomic():
        parte = Parte.objects.select_for_update(of=("self",)).select_related("entrenador").get(pk=parte.pk)
        titulo = texto
        if boton:
            opciones = [o for m in parte.mensajes.all() for o in (m.opciones.get("botones") or m.opciones.get("lista") or [])]
            titulo = next((o["titulo"] for o in opciones if o["id"] == boton), "")
            if not titulo:
                raise ValueError("Ese botón no es de esta conversación.")
        r = Recibido.objects.create(wamid=f"ensayo-{uuid.uuid4().hex}", tipo="interactive" if boton else "text",
                                    texto=titulo, boton=boton, entrenador=parte.entrenador, parte=parte, atender=True,
                                    recibido_en=timezone.now())
        Charla(parte).atender(boton, titulo)
        r.atender = False
        r.save(update_fields=["atender"])
    return parte


def conversacion(parte):
    """Los mensajes en orden, para enseñarla en la pantalla."""
    lineas = [{"de": "app", "id": f"m{m.pk}", "texto": m.texto, "cuando": m.creado_en, "estado": m.estado,
               "estado_display": m.get_estado_display(), "error": m.error, "opciones": m.opciones or None,
               "orden": (m.creado_en, 1, m.pk)} for m in parte.mensajes.all()]
    lineas += [{"de": "entrenador", "id": f"r{r.pk}", "texto": voz.a_la_vista(r), "cuando": r.recibido_en,
                "orden": (r.recibido_en, 0, r.pk)} for r in parte.recibidos.all()]
    lineas.sort(key=lambda x: x.pop("orden"))
    return lineas
