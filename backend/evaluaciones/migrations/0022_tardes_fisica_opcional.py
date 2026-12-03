"""Competición de tardes: la física pasa a ser opcional (03/12/2026).

Como en Alto rendimiento, con el tenis terminado el informe ya pasa a validar;
si el preparador termina la física antes de enviarlo, se suma al PDF. Los
informes de tardes que estaban a medias con el tenis terminado pasan hoy a
«Por validar», y a quien coordina Competición de tardes (o, si no hay nadie, a
quien valida) le llega un aviso con la lista. El PDF de Drive se guarda al
validarlo, como cuando Drive falla.

Todo queda en el archivo de migraciones: deshacerla (`migrate evaluaciones
0021`) devuelve esos informes a «a medias» y quita el aviso.
"""
from django.db import migrations
from django.db.models import Q

from users import archivo_migraciones as archivo

NOMBRE = "evaluaciones.0022_tardes_fisica_opcional"


def _a_quien(apps):
    User = apps.get_model("users", "User")
    coordinan = list(User.objects.filter(is_active=True, funciones__codigo="COORDINA_TARDES").distinct())
    if coordinan:
        return coordinan
    return list(User.objects.filter(is_active=True).filter(
        Q(funciones__codigo="VALIDA_INFORMES") | Q(role="SUPERADMIN") | Q(is_superuser=True)).distinct())


def aplicar(apps, schema_editor):
    Informe = apps.get_model("evaluaciones", "Informe")
    Aviso = apps.get_model("academy", "Aviso")
    nombres = []
    for inf in (Informe.objects.filter(estado="EN_CURSO", jugador__escuela__solo_informes=True,
                                       tenis__estado="TERMINADA")
                .select_related("jugador").order_by("jugador__nombre")):
        archivo.guardar(apps, NOMBRE, "cambiado", inf, ["estado", "devuelto_partes"])
        inf.estado = "PENDIENTE"
        inf.devuelto_partes = []
        inf.save(update_fields=["estado", "devuelto_partes", "actualizado"])
        nombres.append(inf.jugador.nombre)
    if not nombres:
        return
    titulo = (f"{len(nombres)} informes de tardes listos para validar" if len(nombres) > 1
              else f"Informe de {nombres[0]} listo para validar")
    mensaje = ("Desde hoy, en Competición de tardes la preparación física es opcional, como en Alto "
               "rendimiento: con el tenis terminado, el informe pasa a validar. Si el preparador termina la "
               "física antes de enviarlo, se suma al PDF; si la ha empezado, hay que terminarla antes de "
               f"aprobarlo. Pasan a validar: {', '.join(nombres)}. Revísalos en Rendimiento → Informes.")
    for u in _a_quien(apps):
        a = Aviso.objects.create(usuario=u, tipo="GENERAL", titulo=titulo, mensaje=mensaje)
        archivo.guardar(apps, NOMBRE, "creado", a)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [
        ("evaluaciones", "0021_informe_texto"),
        ("academy", "0070_amarillo_informe_texto"),
        ("users", "0007_funciones_preparacion_fisica"),
    ]

    operations = [migrations.RunPython(aplicar, deshacer)]
