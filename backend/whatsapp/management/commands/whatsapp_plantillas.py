"""Los mensajes de WhatsApp que tiene que aprobar Meta.

    python manage.py whatsapp_plantillas            # los textos y cómo va su revisión
    python manage.py whatsapp_plantillas --enviar   # manda a revisar los que falten
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from whatsapp import meta, plantillas
from whatsapp.servicio import pdf_de_muestra


class Command(BaseCommand):
    help = "Enseña las plantillas de WhatsApp y, con --enviar, las manda a revisar a Meta."

    def add_arguments(self, parser):
        parser.add_argument("--enviar", action="store_true")

    def handle(self, *args, enviar=False, **opts):
        if enviar and not (settings.WHATSAPP_TOKEN and settings.WHATSAPP_CUENTA_ID and settings.WHATSAPP_APP_ID):
            raise CommandError("Faltan WHATSAPP_TOKEN, WHATSAPP_CUENTA_ID o WHATSAPP_APP_ID.")
        try:
            hay = meta.plantillas()
        except meta.MetaError as e:
            raise CommandError(str(e))
        ejemplo = None
        for p in plantillas.TODAS.values():
            for idioma in p.cuerpo:
                codigo = plantillas.IDIOMA_META[idioma]
                ya = hay.get((p.nombre, codigo))
                self.stdout.write(f"\n{p.nombre} · {codigo} · {ya['status'] if ya else 'sin mandar'}")
                self.stdout.write(p.cuerpo[idioma])
                self.stdout.write(f"({p.pie[idioma]})")
                if ya or not enviar:
                    continue
                try:
                    if p.documento and ejemplo is None:
                        ejemplo = meta.subir_ejemplo(*pdf_de_muestra())
                    r = meta.crear_plantilla(p.nombre, codigo, p.categoria,
                                             plantillas.componentes(p, idioma, ejemplo))
                except meta.MetaError as e:
                    self.stderr.write(f"  No se ha podido mandar: {e}")
                    continue
                self.stdout.write(f"  Mandada a revisar: {r.get('status', '')}")
