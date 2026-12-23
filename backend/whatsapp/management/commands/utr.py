"""La lista de inscritos de un torneo UTR (`whatsapp/utr.py`). La da G Tennis.

    python manage.py utr cargar 2027-01-17 lista.csv --responsable "Ana=600112233"   # enseña qué cambiaría
    ... --guardar                                                                    # y lo guarda
    python manage.py utr ver 2027-01-17
    python manage.py utr avisar 2027-01-17 bienvenida        # o «horario»: enseña qué saldría
    ... --enviar                                             # y lo pone en la cola

El fichero (o «-» para la entrada estándar) es un CSV con cabecera: nombre y
telefono (o movil); y si se saben, grupo, hora, pista e idioma. Se puede volver a
cargar: actualiza a cada uno por su nombre. Quien ya no salga en la lista no se
borra salvo con --quitar."""
import csv
import io
import sys
from datetime import date, time

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from whatsapp import servicio, utr
from whatsapp.models import InscritoUTR, TorneoUTR
from whatsapp.telefonos import TelefonoMalo, bonito, normalizar

COLUMNAS = {"NOMBRE": "nombre", "JUGADOR": "nombre", "NAME": "nombre", "TELEFONO": "telefono", "MOVIL": "telefono",
            "PHONE": "telefono", "GRUPO": "grupo", "HORA": "hora", "PISTA": "pista", "IDIOMA": "idioma"}


def leer(texto):
    """[{nombre, telefono, …}], [errores]. Solo las columnas que trae el fichero."""
    texto = texto.lstrip("\ufeff")
    primera = texto.partition("\n")[0]
    filas, errores, vistos = [], [], set()
    tabla = csv.DictReader(io.StringIO(texto), delimiter=max(",;\t", key=primera.count))
    cols = {c: COLUMNAS[servicio._clave(c)] for c in tabla.fieldnames or [] if servicio._clave(c) in COLUMNAS}
    if not {"nombre", "telefono"} <= set(cols.values()):
        raise CommandError("Hacen falta las columnas «nombre» y «telefono».")
    for n, cruda in enumerate(tabla, 2):
        f = {cols[c]: " ".join((v or "").split()) for c, v in cruda.items() if c in cols}
        if not any(f.values()):
            continue
        try:
            f["telefono"] = normalizar(f["telefono"])
            if not f["nombre"]:
                raise ValueError("no tiene nombre")
            if servicio._clave(f["nombre"]) in vistos:
                raise ValueError("está repetido")
            if "hora" in f:
                f["hora"] = time(*map(int, f["hora"].replace(".", ":").split(":")[:2])) if f["hora"] else None
            if "idioma" in f:
                f["idioma"] = "EN" if f["idioma"][:2].upper() in ("EN", "IN") else "ES"
        except (TelefonoMalo, ValueError, TypeError) as e:
            errores.append(f"Fila {n}, {f.get('nombre') or 'sin nombre'}: {e}")
            continue
        vistos.add(servicio._clave(f["nombre"]))
        filas.append(f)
    return filas, errores


class Command(BaseCommand):
    help = "Carga y enseña los inscritos de un torneo UTR y les manda la bienvenida o el horario."

    def add_arguments(self, parser):
        parser.add_argument("que", choices=["cargar", "ver", "avisar"])
        parser.add_argument("fecha", type=date.fromisoformat)
        parser.add_argument("cual", nargs="?", default="")
        parser.add_argument("--responsable", action="append", default=[], help="«Nombre=móvil»; se puede repetir.")
        parser.add_argument("--guardar", action="store_true")
        parser.add_argument("--quitar", action="store_true", help="Borra a quien ya no sale en la lista.")
        parser.add_argument("--enviar", action="store_true")

    def handle(self, *args, que, fecha, cual, **opts):
        getattr(self, que)(fecha, cual, opts)

    def _torneo(self, fecha):
        t = TorneoUTR.objects.filter(fecha=fecha).first()
        if t is None:
            raise CommandError(f"No hay ningún torneo UTR el {fecha:%d/%m/%Y}: cárgalo primero.")
        return t

    @transaction.atomic
    def cargar(self, fecha, cual, opts):
        try:
            responsables = [{"nombre": n.strip(), "telefono": normalizar(t)}
                            for n, _, t in (x.partition("=") for x in opts["responsable"])]
        except TelefonoMalo as e:
            raise CommandError(f"Responsable: {e}")
        filas, errores = [], []
        if cual:
            filas, errores = leer(sys.stdin.read() if cual == "-" else open(cual, encoding="utf-8").read())
        t, _ = TorneoUTR.objects.get_or_create(fecha=fecha)
        if responsables:
            t.responsables = responsables
            t.save()
        hay = {servicio._clave(i.nombre): i for i in t.inscritos.all()}
        for f in filas:
            i = hay.pop(servicio._clave(f["nombre"]), None)
            self.stdout.write(f"{'  =' if i else '  +'} {f['nombre']} · {bonito(f['telefono'])}"
                              + "".join(f" · {k} {f[k]}" for k in ("grupo", "hora", "pista") if f.get(k)))
            i = i or InscritoUTR(torneo=t)
            for k, v in f.items():
                setattr(i, k, v)
            i.save()
        for i in hay.values() if cual else ():
            self.stdout.write(f"  {'-' if opts['quitar'] else '?'} {i.nombre} ya no está en la lista")
            if opts["quitar"]:
                i.delete()
        for e in errores:
            self.stderr.write(f"  ! {e}")
        self.stdout.write(f"{t}: {len(filas)} en la lista, {len(errores)} con problemas. "
                          f"Responsables: {', '.join(x['nombre'] for x in t.responsables) or 'ninguno'}.")
        if not opts["guardar"]:
            transaction.set_rollback(True)
            self.stdout.write("No se ha guardado nada: repítelo con --guardar.")

    def ver(self, fecha, cual, opts):
        t = self._torneo(fecha)
        for i in t.inscritos.order_by("grupo", "pk"):
            self.stdout.write(f"{i.nombre} · {bonito(i.telefono)} · grupo {i.grupo or '—'} · {i.hora or '—'} · pista {i.pista or '—'}"
                              + (" · no quiere mensajes" if i.baja_en else ""))
        self.stdout.write(f"{t}: {t.inscritos.count()} inscritos. Responsables: "
                          f"{', '.join(x['nombre'] for x in t.responsables) or 'ninguno'}.")

    def avisar(self, fecha, cual, opts):
        if cual not in ("bienvenida", "horario"):
            raise CommandError("Di qué se manda: «bienvenida» u «horario».")
        n = 0
        for i, m, motivo in utr.a_los_inscritos(self._torneo(fecha), cual):
            self.stdout.write(f"  {i.nombre}: {m.texto if m else f'NO, {motivo}'}")
            if m and opts["enviar"]:
                m.save()
            n += bool(m)
        self.stdout.write(f"{n} mensajes " + ("en la cola." if opts["enviar"] else "que saldrían. Repítelo con --enviar."))
