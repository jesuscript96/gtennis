"""Asistencia: lo que pasó cada día, para consultarlo y para contabilidad.
Dirección y Administración. Solo se lee, salvo marcar que un día no se entrenó."""
from datetime import date
from io import BytesIO

from django.http import HttpResponse
from django.utils.http import content_disposition_header
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from academy.permissions import ve_asistencia

from . import informe, persona, registro
from .models import DiaGuardado, SesionEntrenador, SesionJugador

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAXIMO = 400  # días de una consulta: un curso entero y algo más


class VeAsistencia(BasePermission):
    message = "La asistencia la ven dirección y Administración."

    def has_permission(self, request, view):
        return ve_asistencia(request.user)


def _fecha(valor, campo):
    try:
        return date.fromisoformat(str(valor))
    except ValueError:
        raise ValidationError({campo: "Fecha no válida (AAAA-MM-DD)."})


def _periodo(request):
    desde = _fecha(request.query_params.get("desde"), "desde")
    hasta = _fecha(request.query_params.get("hasta"), "hasta")
    if hasta < desde:
        raise ValidationError({"hasta": "La fecha final no puede ser anterior a la inicial."})
    if (hasta - desde).days > MAXIMO:
        raise ValidationError({"hasta": "Como mucho, un año de una vez."})
    return desde, hasta


class AsistenciaView(APIView):
    permission_classes = [VeAsistencia]


class ResumenView(AsistenciaView):
    """Cada jugador y cada entrenador con sus totales entre dos fechas."""

    def get(self, request):
        desde, hasta = _periodo(request)
        dias = informe.dias_guardados(desde, hasta)
        return Response({
            "desde": desde, "hasta": hasta, "primer_dia": informe.primer_dia(),
            "dias": [informe.estado_dia(d) for d in dias],
            "sin_guardar": informe.dias_sin_guardar(desde, hasta),
            "festivos": informe.festivos(desde, hasta),
            "jugadores": informe.jugadores(dias), "entrenadores": informe.entrenadores(dias),
        })


class DetalleView(AsistenciaView):
    """Las sesiones de una persona: `?jugador=` o `?entrenador=` (su id), o
    `&nombre=` si su ficha ya se borró."""

    def get(self, request):
        desde, hasta = _periodo(request)
        dias = informe.dias_guardados(desde, hasta)
        p = request.query_params
        if "jugador" in p:
            modelo, a_dict, campo = SesionJugador, informe.sesion_jugador, "jugador"
        else:
            modelo, a_dict, campo = SesionEntrenador, informe.sesion_entrenador, "entrenador"
        pk = p.get(campo) or ""
        filtro = ({f"{campo}_id": int(pk)} if pk.isdigit()
                  else {f"{campo}__isnull": True, "nombre": p.get("nombre", "")})
        return Response(informe.detalle(modelo, a_dict, dias, **filtro))


class PersonasView(AsistenciaView):
    def get(self, request):
        return Response(persona.personas())


def _persona(request):
    desde, hasta = _periodo(request)
    p = request.query_params
    tipo = "entrenador" if "entrenador" in p else "jugador"
    pk, nombre = p.get(tipo) or "", p.get("nombre", "")
    if not pk.isdigit() and not nombre:
        raise ValidationError({"error": "Elige a un jugador o a un entrenador."})
    ficha = persona.ficha(tipo, int(pk) if pk.isdigit() else None, nombre, desde, hasta)
    if ficha is None:
        raise NotFound("Esa ficha ya no existe.")
    return ficha


class PersonaView(AsistenciaView):
    """Los entrenos y los torneos de una persona: `?jugador=` o `?entrenador=`
    (su id), o el parámetro vacío y `&nombre=` si su ficha ya se borró."""

    def get(self, request):
        return Response(_persona(request))


class PersonaExcelView(AsistenciaView):
    def get(self, request):
        f = _persona(request)
        r = HttpResponse(persona.excel(f), content_type=XLSX)
        r["Content-Disposition"] = content_disposition_header(
            True, f"Asistencia {f['nombre']} {f['desde']:%d-%m-%Y} a {f['hasta']:%d-%m-%Y}.xlsx")
        return r


class DiaView(AsistenciaView):
    """Un día entero: las pistas de cada franja, quién faltó y qué se corrigió."""

    def get(self, request):
        fecha = _fecha(request.query_params.get("fecha"), "fecha")
        guardados = DiaGuardado.objects.values_list("fecha", flat=True)
        base = {
            "fecha": fecha, "primer_dia": informe.primer_dia(),
            "anterior": guardados.filter(fecha__lt=fecha).order_by("-fecha").first(),
            "siguiente": guardados.filter(fecha__gt=fecha).order_by("fecha").first(),
        }
        dia = DiaGuardado.objects.filter(fecha=fecha).first()
        if dia is None:
            return Response({**base, "guardado": False, "terminado": registro.terminado(fecha)})
        # Aquí se enseña todo, también lo que no cuenta por no haber entreno.
        js, es = list(dia.jugadores.all()), list(dia.entrenadores.all())
        for r in js + es:
            r.dia = dia
        return Response({
            **base, "guardado": True, "guardado_at": dia.guardado_at, **informe.estado_dia(dia),
            "jugadores": [informe.sesion_jugador(r) for r in js],
            "entrenadores": [informe.sesion_entrenador(r) for r in es],
            "cambios": [{"id": c.id, "creado_at": c.creado_at, "quien": c.quien, "texto": c.texto}
                        for c in dia.cambios.all()],
        })

    def post(self, request):
        """«Ese día no se entrenó» (festivo, lluvia): `que` = DIA, MANANA,
        TARDE, o vacío para deshacerlo."""
        dia = DiaGuardado.objects.filter(
            fecha=_fecha(request.data.get("fecha"), "fecha")).first()
        if dia is None:
            raise ValidationError({"fecha": "Ese día todavía no está guardado."})
        que = request.data.get("que") or ""
        if que not in ("", *DiaGuardado.SinEntreno.values):
            raise ValidationError({"que": "Todo el día, la mañana o la tarde."})
        motivo = (str(request.data.get("motivo") or "").strip())[:120] if que else ""
        if (que, motivo) != (dia.sin_entreno, dia.sin_entreno_motivo):
            dia.sin_entreno, dia.sin_entreno_motivo = que, motivo
            dia.save(update_fields=["sin_entreno", "sin_entreno_motivo"])
            registro.apuntar(dia, [
                f"Marcado que no se entrenó {dia.get_sin_entreno_display().lower()}"
                + (f": {motivo}" if motivo else "") if que
                else "Vuelve a contar como día de entreno"], request.user)
        return Response(informe.estado_dia(dia))


class ExcelView(AsistenciaView):
    def get(self, request):
        desde, hasta = _periodo(request)
        salida = BytesIO()
        informe.excel(desde, hasta).save(salida)
        r = HttpResponse(salida.getvalue(), content_type=XLSX)
        r["Content-Disposition"] = (
            f'attachment; filename="Asistencia {desde:%d-%m-%Y} a {hasta:%d-%m-%Y}.xlsx"')
        return r
