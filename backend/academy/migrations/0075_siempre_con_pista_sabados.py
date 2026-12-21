"""Alberto Sanz y Jorge Milla, los sábados en el cuadrante (21/12/2026).

Los dos son de Competición de tardes, pero los sábados entrenan en el
cuadrante que hace el motor, en los dos turnos (M1 de 8:30 a 10:00 y M2 de
10:00 a 11:30).

1. Casilla nueva en la ficha del entrenador, «Siempre con pista»: en cada
   franja que trabaja, el motor le da pista antes que a los demás.

2. Alberto Sanz: su ficha de entrenador vuelve a estar activa (0065 la apagó
   porque no entrenaba en Alto Rendimiento), sin «Solo a mano», con «Siempre
   con pista» y con jornada de solo el sábado por la mañana, para que de lunes
   a viernes no salga como disponible. Su usuario no se toca: sigue
   coordinando tardes.

3. Jorge Milla: ya tenía la jornada de solo sábado por la mañana (0065). Se le
   quita «Solo a mano» y se le marca «Siempre con pista»; la jornada se
   vuelve a escribir por si alguien la cambió.

Se buscan por nombre y, si no se encuentra exactamente uno, esa parte no hace
nada. Lo que cambia y lo que crea queda en el archivo de migraciones:
deshacerla lo deja como estaba (la casilla nueva se quita después)."""
import unicodedata

from django.db import migrations, models

from users import archivo_migraciones as archivo

NOMBRE = "academy.0075_siempre_con_pista_sabados"

DE_LOS_SABADOS = ("alberto sanz", "jorge milla")
SABADO = 5


def _clave(nombre):
    plano = unicodedata.normalize("NFKD", nombre or "")
    return " ".join("".join(c for c in plano if not unicodedata.combining(c)).lower().split())


def _uno(qs, clave):
    candidatos = [o for o in qs if _clave(o.nombre) == clave]
    return candidatos[0] if len(candidatos) == 1 else None


def aplicar(apps, schema_editor):
    Entrenador = apps.get_model("academy", "Entrenador")
    HorarioEntrenador = apps.get_model("academy", "HorarioEntrenador")

    for clave in DE_LOS_SABADOS:
        ent = _uno(Entrenador.objects.all(), clave)
        if ent is None:
            continue
        nuevo = dict(activo=True, solo_manual=False, reserva=False, siempre_con_pista=True)
        if any(getattr(ent, k) != v for k, v in nuevo.items()):
            archivo.guardar(apps, NOMBRE, "cambiado", ent, campos=list(nuevo))
            Entrenador.objects.filter(pk=ent.pk).update(**nuevo)
        # Jornada: solo el sábado por la mañana (el sábado no hay tarde).
        for dia in range(6):
            manana, tarde = dia == SABADO, False
            fila = HorarioEntrenador.objects.filter(entrenador=ent, dia=dia).first()
            if fila is None:
                fila = HorarioEntrenador.objects.create(
                    entrenador=ent, dia=dia, manana=manana, tarde=tarde)
                archivo.guardar(apps, NOMBRE, "creado", fila)
            elif (fila.manana, fila.tarde) != (manana, tarde):
                archivo.guardar(apps, NOMBRE, "cambiado", fila, campos=["manana", "tarde"])
                HorarioEntrenador.objects.filter(pk=fila.pk).update(manana=manana, tarde=tarde)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [
        ("academy", "0074_segundo_telefono_padres"),
        ("users", "0011_vista_del_cuadrante_y_fisio"),
    ]

    operations = [
        migrations.AddField(
            model_name="entrenador",
            name="siempre_con_pista",
            field=models.BooleanField(
                default=False,
                help_text="Cuando trabaja, el motor le da pista antes que a los demás entrenadores.",
                verbose_name="Siempre con pista",
            ),
        ),
        migrations.RunPython(aplicar, deshacer),
    ]
