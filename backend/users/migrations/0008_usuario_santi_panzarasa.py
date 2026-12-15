"""El usuario de Santi Panzarasa estaba mal escrito: «santi.panzarassa», con
doble ese (15/12/2026).

Solo cambia el nombre con el que entra. Es la misma cuenta: contraseña, sesión
abierta, grupo, permisos, torneos e informes no se tocan. Va en el mismo
despliegue que `torneos/orden.py`, que lo busca por el nombre de usuario.

Si la cuenta no existe (base nueva, pruebas), se salta. Si ya hubiera otra con
el nombre bueno, se para el despliegue en vez de dejar las dos a medias.
"""
from django.db import migrations

from users import archivo_migraciones as archivo

NOMBRE = "users.0008_usuario_santi_panzarasa"
MAL = "santi.panzarassa"
BIEN = "santi.panzarasa"


def aplicar(apps, schema_editor):
    User = apps.get_model("users", "User")
    u = User.objects.filter(username=MAL).first()
    if u is None:
        return
    if User.objects.filter(username=BIEN).exists():
        raise RuntimeError(f"Ya hay otra cuenta «{BIEN}»: no se renombra «{MAL}».")
    archivo.guardar(apps, NOMBRE, "cambiado", u, campos=["username"])
    User.objects.filter(pk=u.pk).update(username=BIEN)


def deshacer(apps, schema_editor):
    archivo.deshacer(apps, NOMBRE)


class Migration(migrations.Migration):

    dependencies = [("users", "0007_funciones_preparacion_fisica")]

    operations = [migrations.RunPython(aplicar, deshacer)]
