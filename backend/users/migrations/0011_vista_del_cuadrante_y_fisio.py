"""Quién mira el cuadrante y la cuenta del fisio (18/12/2026).

  * josep.mari y alex.ante: «Ve el cuadrante» (solo mirar).
  * jose.morera (José Morera): fisioterapeuta. Especifica las lesiones y hace
    la movilidad en Físico.

La cuenta nueva lleva la contraseña inicial de las altas del club
(`setup_usuarios_prod`), que se cambia en «Mi cuenta». Si ya existe, no se toca.

Solo en la base del club (donde está josep.mari): en una base nueva o en las
pruebas no hace nada. Lo que crea queda en el archivo de migraciones y al
deshacerla se quita exactamente eso.
"""
from django.contrib.auth.hashers import make_password
from django.db import migrations

from users import archivo_migraciones as archivo

NOMBRE = "users.0011_vista_del_cuadrante_y_fisio"
VEN_CUADRANTE = ["josep.mari", "alex.ante"]


def aplicar(apps, schema_editor):
    from academy.management.commands.setup_usuarios_prod import PASSWORD_DEFAULT

    User = apps.get_model("users", "User")
    Funcion = apps.get_model("users", "Funcion")
    if not User.objects.filter(username="josep.mari").exists():
        return
    for u in User.objects.filter(username__in=VEN_CUADRANTE):
        f, creada = Funcion.objects.get_or_create(usuario=u, codigo="VE_CUADRANTE")
        if creada:
            archivo.guardar(apps, NOMBRE, "creado", f)
    if not User.objects.filter(username="jose.morera").exists():
        u = User.objects.create(username="jose.morera", first_name="José", last_name="Morera", role="FISIO",
                                is_active=True, password=make_password(PASSWORD_DEFAULT))
        archivo.guardar(apps, NOMBRE, "creado", u)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [("users", "0010_funcion_ve_cuadrante")]

    operations = [migrations.RunPython(aplicar, deshacer)]
