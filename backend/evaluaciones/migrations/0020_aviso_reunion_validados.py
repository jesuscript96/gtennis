"""Reunión con el jugador (02/12/2026): los informes ya validados y sin enviar.

Desde hoy, con el informe validado el entrenador de tenis se reúne con el
jugador antes de que el informe salga hacia la familia. Los que ya estaban
validados y sin enviar entran en ese paso: a cada entrenador le llega un aviso
con sus jugadores (el que habría recibido al validarse). Para los validados
hace una semana o más, el recordatorio de los 7 días se da por dado, así no le
llegan dos avisos el mismo día. Los invitados no pasan por reunión.

Todo queda en el archivo de migraciones: deshacerla (`migrate evaluaciones
0019`) quita los avisos y los recordatorios que creó.
"""
from django.db import migrations
from django.utils import timezone

from users import archivo_migraciones as archivo

NOMBRE = "evaluaciones.0020_aviso_reunion_validados"
REUNION_SIN_FECHA = 7


def aplicar(apps, schema_editor):
    Informe = apps.get_model("evaluaciones", "Informe")
    Recordatorio = apps.get_model("evaluaciones", "RecordatorioReunion")
    Aviso = apps.get_model("academy", "Aviso")
    hoy = timezone.localdate()
    por_entrenador = {}
    for inf in (Informe.objects.filter(estado="VALIDADO", enviado_en__isnull=True, validado_en__isnull=False)
                .select_related("jugador__escuela", "tenis__evaluador").order_by("validado_en")):
        j = inf.jugador
        es_tardes = bool(j.escuela_id and j.escuela.solo_informes)
        if not es_tardes and j.invitaciones.exists():
            continue  # invitado: sin reunión
        validado = timezone.localtime(inf.validado_en).date()
        if (hoy - validado).days >= REUNION_SIN_FECHA:
            r = Recordatorio.objects.create(informe=inf, etapa="D7", referencia=validado)
            archivo.guardar(apps, NOMBRE, "creado", r)
        ent = inf.tenis.evaluador if inf.tenis_id else None
        if ent is not None and ent.is_active:
            por_entrenador.setdefault(ent.pk, []).append(j.nombre)
    for uid, nombres in por_entrenador.items():
        a = Aviso.objects.create(
            usuario_id=uid, tipo="GENERAL",
            titulo="Informes validados: fija la reunión" if len(nombres) > 1 else
            f"Informe de {nombres[0]} validado: fija la reunión",
            mensaje=("Desde hoy, con el informe validado te reúnes con el jugador para comentárselo antes de "
                     "enviarlo a la familia. Pon el día y la hora en Rendimiento → Evaluaciones y, cuando la "
                     f"hayas hecho, confirma que está hecha. Te toca con: {', '.join(nombres)}."))
        archivo.guardar(apps, NOMBRE, "creado", a)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [
        ("evaluaciones", "0019_reunion_con_el_jugador"),
        ("academy", "0068_pareja_sin_tope"),
        ("users", "0007_funciones_preparacion_fisica"),
    ]

    operations = [migrations.RunPython(aplicar, deshacer)]
