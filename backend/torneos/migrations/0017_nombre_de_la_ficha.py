"""Las inscripciones a torneos pasan a llevar el nombre de la ficha del
jugador (10/12/2026). Se copiaba al apuntarle, o venía del Excel, y no
cambiaba al corregir la ficha. Lo que cambia queda en el archivo de
migraciones: deshacerla devuelve los nombres de antes. La lógica es una copia
de `torneos/nombres.py` de ese día, para que la migración no cambie si ese
fichero cambia."""
from django.db import migrations

from users import archivo_migraciones as archivo

NOMBRE = "torneos.0017_nombre_de_la_ficha"


def poner_al_dia(apps, schema_editor):
    Participante = apps.get_model("torneos", "Participante")
    largo = Participante._meta.get_field("nombre").max_length
    ocupados = set(Participante.objects.values_list("torneo_id", "nombre"))
    for p in (Participante.objects.exclude(jugador=None).select_related("jugador")
              .order_by("torneo_id", "id")):
        nombre = p.jugador.nombre[:largo]
        # Si en el torneo ya hay otra fila con ese nombre, se queda como está:
        # el nombre no puede repetirse dentro de un torneo.
        if p.nombre == nombre or (p.torneo_id, nombre) in ocupados:
            continue
        archivo.guardar(apps, NOMBRE, "cambiado", p, campos=["nombre"])
        Participante.objects.filter(pk=p.pk).update(nombre=nombre)
        ocupados.discard((p.torneo_id, p.nombre))
        ocupados.add((p.torneo_id, nombre))


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [("torneos", "0016_participante_aunque_de_baja"), ("users", "0005_archivo_migraciones")]

    operations = [migrations.RunPython(poner_al_dia, deshacer)]
