"""Genera cada día de entreno en su corte (01/10/2026).

A las 19:00 se rehace el día siguiente —el viernes a las 16:30, el sábado—
(si la semana aún está vacía, se genera entera desde ese día hasta el sábado;
si no, también los días de después que no tengan a nadie),
respetando lo puesto a mano. Lo que llegue después ya no cambia el cuadrante
(ver `scheduling.corte`). Si el proceso estaba parado a esa hora, lo hace en
cuanto arranca, mientras ese día no haya empezado.

Corre en su propia máquina de Fly (`programador` en fly.toml): se despierta
cada minuto y mira si toca. Uso:
    python manage.py programador            # en bucle
    python manage.py programador --una-vez  # mira una vez y sale
"""
import time
import traceback

from django.core.management.base import BaseCommand
from django.db import IntegrityError, close_old_connections, transaction
from django.utils import timezone

from academy.models import Aviso
from scheduling.corte import dia_a_generar, lunes_y_dia
from scheduling.festivos import bloques_abiertos, dias_vacios, hay_reparto, texto_festivo
from scheduling.models import Asignacion, Festivo, GeneracionProgramada, Semana

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def generar_dia(fecha):
    """Rehace `fecha` una sola vez. Devuelve la fila, o None si ya se hizo."""
    from engine.service import generate
    from scheduling.avisos_corte import destinatarios_generacion
    from scheduling.historial import que_dias, registrar

    try:
        with transaction.atomic():
            fila = GeneracionProgramada.objects.create(fecha=fecha)
    except IntegrityError:
        return None
    lunes, dia = lunes_y_dia(fecha)
    nombre = f"{DIAS[dia]} {fecha.day}"
    try:
        semana, _ = Semana.objects.get_or_create(fecha_inicio=lunes)
        # Una semana que aún no tiene nada se genera entera, de este día al
        # sábado (21/10/2026): el domingo a las 19:00 salía solo el lunes y la
        # semana, ya creada y publicada, parecía hecha con el resto vacío.
        # Luego cada tarde se rehace el día siguiente, como siempre.
        # Lo puesto a mano en un festivo no cuenta: no es una semana hecha.
        entera = not hay_reparto(semana)
        # Si ya había algo puesto (30/12/2026: el domingo tenían preparado el
        # martes a mano), los días de después que sigan vacíos también se
        # generan; los que tienen a alguien esperan a su corte.
        vacios = [] if entera else dias_vacios(semana, dia + 1)
        dias = list(range(dia, 6)) if entera else [dia] + vacios
        # Copia antes de generar: se puede deshacer, y un Deshacer posterior ya
        # no se la lleva por delante sin avisar (10/11/2026).
        registrar(semana.id, f"Generación de las 19:00 ({que_dias([dia]) if vacios else que_dias(dias)}{" y los días vacíos" if vacios else ""})")
        informe = generate(semana, dias=dias)
        fuera = sum(len(u["jugadores"]) for u in informe.get("unassigned", []))
        fila.ok = True
        fila.detalle = f"{fuera} sin pista" + (" (semana entera)" if entera else "")
        titulo = f"Listo el cuadrante del {nombre}"
        mensaje = ("Generado en el corte, respetando lo puesto a mano. Desde "
                   "ahora los cambios de ese día no lo tocan: llegan como aviso.")
        if entera:
            titulo = f"Lista la semana del {lunes.day}/{lunes.month}"
            mensaje = (f"Generada entera, del {nombre} al sábado. Cada día se "
                       "vuelve a rehacer a las 19:00 del día anterior con las "
                       "faltas que haya entonces. " + mensaje)
        festivo = Festivo.objects.filter(fecha=fecha).first()
        if festivo is not None:
            que = texto_festivo(festivo)
            if not entera and not bloques_abiertos(fecha):
                titulo = f"El {nombre} es festivo"
                mensaje = (f"{que}. No se ha colocado a nadie; lo que hubiera "
                           "puesto a mano se queda.")
            else:
                mensaje += f" El {nombre}: {que[0].lower()}{que[1:]}."
        if vacios:
            mensaje += (f" También se ha generado lo que estaba vacío: "
                        f"{', '.join(DIAS[d] for d in vacios)}. Se vuelve a rehacer "
                        "en su corte.")
        if fuera:
            mensaje += f" {fuera} jugador(es) se han quedado sin pista."
        forzadas = len(informe.get("forzadas", []))
        if forzadas:
            mensaje += (f" {forzadas} jugador(es) se han metido en una pista "
                        "saltándose reglas base para que entrenen: salen marcados "
                        "como «forzada» en el cuadrante.")
        satelites = informe.get("satelites", [])
        if satelites:
            # La de al lado de su entrenador está atendida (26/11/2026).
            sin = sum(1 for s in satelites
                      if not s.get("entrenador") and not s.get("vigilada_por"))
            mensaje += (f" {len(satelites)} jugador(es) no cabían en el Resort y "
                        "van a Satélites"
                        + (f" ({sin} sin entrenador)." if sin else "."))
    except Exception:  # noqa: BLE001 — cualquier fallo se avisa
        fila.detalle = traceback.format_exc()[-4000:]
        titulo = f"Ha fallado la generación del {nombre}"
        mensaje = ("El cuadrante de ese día no se ha rehecho. Hay que generarlo "
                   "a mano desde la semana.")
    fila.terminada_at = timezone.now()
    fila.save()
    for u in destinatarios_generacion():
        Aviso.objects.create(usuario=u, tipo=Aviso.Tipo.GENERACION,
                             titulo=titulo, mensaje=mensaje)
    return fila


class Command(BaseCommand):
    help = "Genera cada día de entreno a la hora de su corte."

    def add_arguments(self, parser):
        parser.add_argument("--una-vez", action="store_true")

    def handle(self, *args, una_vez=False, **opts):
        self.stdout.write("Programador en marcha.")
        ultima_revision = ultimo_registro = repasado = None
        while True:
            close_old_connections()
            # Recordatorios de informes de Competición de tardes (27/10/2026):
            # una vez por hora como mucho, a partir de las 8; cada uno se da
            # una sola vez, así que repetir no duplica nada.
            ahora = timezone.localtime()
            if ahora.hour >= 8 and (ultima_revision is None or (ahora - ultima_revision).total_seconds() >= 3600):
                ultima_revision = ahora
                try:
                    from evaluaciones.recordatorios import revisar, revisar_reuniones
                    n = revisar()
                    if n:
                        self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} recordatorios de informes: {n} jugadores")
                    # Reunión del entrenador con el jugador (02/12/2026).
                    n = revisar_reuniones()
                    if n:
                        self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} recordatorios de reunión: {n}")
                except Exception:  # noqa: BLE001 — que un fallo aquí no pare la generación
                    self.stdout.write(traceback.format_exc()[-2000:])
                # Correos de torneos del día 1 a las familias (25/11/2026): el
                # día 1 se preparan; repetir no duplica.
                try:
                    from torneos.mensual import revisar as correos_torneos
                    n = correos_torneos(ahora)
                    if n:
                        self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} correos de torneos preparados: {n}")
                except Exception:  # noqa: BLE001
                    self.stdout.write(traceback.format_exc()[-2000:])
            # Registro de asistencia (18/12/2026): a las 21:00 se guarda cómo
            # quedó el día y se repasan los últimos, por lo corregido.
            if ultimo_registro is None or (ahora - ultimo_registro).total_seconds() >= 600:
                ultimo_registro = ahora
                try:
                    from asistencia.registro import guardar_pendientes, repasar, terminado
                    dias = guardar_pendientes(ahora)
                    if dias:
                        self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} días de asistencia guardados: "
                                          + ", ".join(f"{d:%d/%m}" for d in dias))
                    if terminado(ahora.date(), ahora) and repasado != ahora.date():
                        repasado = ahora.date()
                        n = repasar(ahora)
                        if n:
                            self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} días de asistencia corregidos: {n}")
                except Exception:  # noqa: BLE001
                    self.stdout.write(traceback.format_exc()[-2000:])
            # Correos de torneos ya validados: salen en el minuto siguiente.
            try:
                from torneos.mensual import enviar_validados
                n = enviar_validados()
                if n:
                    self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} correos de torneos enviados: {n}")
            except Exception:  # noqa: BLE001
                self.stdout.write(traceback.format_exc()[-2000:])
            # Informes programados para salir por correo (19/11/2026, 8:30).
            try:
                from evaluaciones.informes import enviar_programados
                n = enviar_programados()
                if n:
                    self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} informes enviados por correo: {n}")
            except Exception:  # noqa: BLE001
                self.stdout.write(traceback.format_exc()[-2000:])
            # WhatsApp a los entrenadores (15/12/2026): antes del cierre de cada
            # día se les pregunta quién falta, y lo que se quedó a medias.
            try:
                from whatsapp.partes import atender_pendientes, preguntar
                n = preguntar()
                if n:
                    self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} entrenadores a los que se pregunta por las faltas: {n}")
                atender_pendientes()
            except Exception:  # noqa: BLE001
                self.stdout.write(traceback.format_exc()[-2000:])
            # WhatsApp (15/12/2026): lo que acaba de salir por correo y, por
            # correo, lo que han contestado las familias.
            try:
                from whatsapp.servicio import despachar_pendientes, reenviar_recibidos
                n = despachar_pendientes()
                if n:
                    self.stdout.write(f"{ahora:%Y-%m-%d %H:%M} mensajes de WhatsApp enviados: {n}")
                reenviar_recibidos()
            except Exception:  # noqa: BLE001
                self.stdout.write(traceback.format_exc()[-2000:])
            fecha = dia_a_generar()
            if fecha is not None:
                fila = generar_dia(fecha)
                if fila is not None:
                    self.stdout.write(
                        f"{timezone.localtime():%Y-%m-%d %H:%M} {fecha}: "
                        f"{'ok' if fila.ok else 'FALLO'} {fila.detalle[:200]}")
            if una_vez:
                return
            time.sleep(60)
