from django.utils import timezone
from rest_framework import serializers

from scheduling.models import AusenciaJugador

from . import lesiones as L
from .calculo import tiempo_a_segundos, vam
from .models import (EstructuraLesion, ItemMovilidad, Lesion, Medicion, PruebaFisica, SesionTests, TestMovilidad,
                     TipoLesion, ValoracionMovilidad, ZonaLesion)


def _nombre(user):
    return (user.get_full_name() or user.username) if user else None


def resumen_lesion(lesion, hoy=None):
    """Lo que se enseña de una lesión en una lista."""
    hoy = hoy or timezone.localdate()
    faltas = list(lesion.faltas.all())
    return {
        "id": lesion.id,
        "jugador": {"id": lesion.jugador_id, "nombre": lesion.jugador.nombre},
        "estado": lesion.estado, "estado_display": lesion.get_estado_display(),
        "origen": lesion.origen,
        "fecha_inicio": lesion.fecha_inicio, "fecha_alta": lesion.fecha_alta, "abierta": lesion.abierta,
        "descripcion": lesion.descripcion(),
        "dias_sin_entrenar": L.dias_sin_entrenar(lesion, hoy),
        "duracion": L.duracion(lesion, hoy),
        "faltas": len(faltas),
        "ultima_falta": max((f.fecha_fin for f in faltas), default=None),
        "creada_por": _nombre(lesion.creada_por),
        "especificada_por": _nombre(lesion.especificada_por),
    }


class LesionSerializer(serializers.ModelSerializer):
    """Especificar una lesión: zona → tejido → estructura (o «otra»), lado,
    tipo, cómo se hizo y dónde."""

    class Meta:
        model = Lesion
        fields = ["id", "jugador", "fecha_inicio", "fecha_alta", "zona", "lado", "tejido", "estructura",
                  "estructura_otra", "tipo", "mecanismo", "donde", "recaida", "nota"]
        extra_kwargs = {"jugador": {"required": False}}

    def validate(self, data):
        g = lambda k: data[k] if k in data else getattr(self.instance, k, None)  # noqa: E731
        if self.instance is None and not data.get("jugador"):
            raise serializers.ValidationError({"jugador": "Elige el jugador."})
        if self.instance is not None and "jugador" in data and data["jugador"] != self.instance.jugador:
            raise serializers.ValidationError({"jugador": "No se cambia el jugador de una lesión."})
        zona, tejido, estructura, tipo = g("zona"), g("tejido"), g("estructura"), g("tipo")
        if estructura and (estructura.zona_id != getattr(zona, "id", None) or estructura.tejido != tejido):
            raise serializers.ValidationError({"estructura": "Esa estructura no es de esa zona y tejido."})
        if tipo and tipo.tejido != tejido:
            raise serializers.ValidationError({"tipo": "Ese tipo no es de ese tejido."})
        if g("lado") and zona and not zona.con_lado:
            data["lado"] = ""
        ini, alta = g("fecha_inicio"), g("fecha_alta")
        if ini and alta and alta < ini:
            raise serializers.ValidationError({"fecha_alta": "La vuelta no puede ser antes del inicio."})
        return data

    def save(self, **kwargs):
        lesion = super().save(**kwargs)
        especificada = bool(lesion.zona_id and lesion.tejido and (lesion.estructura_id or lesion.estructura_otra))
        req = self.context.get("request")
        if especificada:
            if lesion.estado != Lesion.Estado.ESPECIFICADA or not lesion.especificada_por_id:
                lesion.especificada_por = req.user if req else None
                lesion.especificada_en = timezone.now()
            lesion.estado = Lesion.Estado.ESPECIFICADA
        else:
            lesion.estado = Lesion.Estado.POR_ESPECIFICAR
        lesion.save(update_fields=["estado", "especificada_por", "especificada_en", "actualizada"])
        return lesion


def detalle_lesion(lesion, user):
    from academy.permissions import equipo_fisico

    d = resumen_lesion(lesion)
    d.update({k: getattr(lesion, k) for k in ("lado", "tejido", "estructura_otra", "mecanismo", "donde",
                                              "recaida", "nota")})
    d.update({"zona": lesion.zona_id, "estructura": lesion.estructura_id, "tipo": lesion.tipo_id,
              "alta_por": _nombre(lesion.alta_por), "especificada_en": lesion.especificada_en})
    d["lista_faltas"] = [
        {"id": f.id, "fecha_inicio": f.fecha_inicio, "fecha_fin": f.fecha_fin,
         "ambito": f.get_ambito_display(), "nota": f.nota,
         "apuntada_por": _nombre(f.creada_por) or (f.declarada_por.nombre if f.declarada_por_id else None)}
        for f in AusenciaJugador.objects.filter(lesion=lesion).select_related("creada_por", "declarada_por")
        .order_by("fecha_inicio")
    ]
    previa = L.posible_recaida(lesion)
    d["posible_recaida"] = ({"id": previa.id, "descripcion": previa.descripcion(), "fecha_alta": previa.fecha_alta}
                            if previa else None)
    equipo = equipo_fisico(user)
    d["puede_especificar"] = equipo
    d["puede_dar_alta"] = True  # quien la ve es el equipo físico o lleva al jugador
    d["puede_borrar"] = equipo
    return d


# --- Catálogo ------------------------------------------------------------

def catalogo():
    from .catalogo import TEJIDOS

    estructuras = {}
    for e in EstructuraLesion.objects.filter(activa=True, zona__activa=True):
        estructuras.setdefault(e.zona_id, {}).setdefault(e.tejido, []).append({"id": e.id, "nombre": e.nombre})
    zonas = [{"id": z.id, "codigo": z.codigo, "nombre": z.nombre, "con_lado": z.con_lado,
              "tejidos": estructuras.get(z.id, {})}
             for z in ZonaLesion.objects.filter(activa=True)]
    tipos = {}
    for t in TipoLesion.objects.filter(activo=True):
        tipos.setdefault(t.tejido, []).append({"id": t.id, "nombre": t.nombre})
    return {
        "zonas": zonas,
        "tejidos": [{"valor": c, "nombre": n} for c, n in TEJIDOS],
        "tipos": tipos,
        "lados": [{"valor": c, "nombre": n} for c, n in Lesion.Lado.choices],
        "mecanismos": [{"valor": c, "nombre": n} for c, n in Lesion.Mecanismo.choices],
        "donde": [{"valor": c, "nombre": n} for c, n in Lesion.Donde.choices],
        "pruebas": pruebas(),
        "movilidad": catalogo_movilidad(),
        "fases": [{"valor": c, "nombre": n} for c, n in SesionTests.Fase.choices],
    }


def pruebas(solo_activas=True):
    qs = PruebaFisica.objects.filter(activa=True) if solo_activas else PruebaFisica.objects.all()
    return [{"id": p.id, "codigo": p.codigo, "nombre": p.nombre, "bloque": p.bloque,
             "bloque_nombre": p.get_bloque_display(), "unidad": p.unidad, "por_lado": p.por_lado,
             "mejor": p.mejor, "tipo": p.tipo, "ajustes": p.ajustes, "ayuda": p.ayuda, "activa": p.activa}
            for p in qs]


def catalogo_movilidad():
    """Tests activos con sus ítems activos: con esto se marca y se calcula."""
    items = {}
    for i in ItemMovilidad.objects.filter(activo=True):
        items.setdefault(i.test_id, []).append(
            {"codigo": i.codigo, "texto": i.texto, "peso": i.peso, "por_lado": i.por_lado})
    return [{"codigo": t.codigo, "nombre": t.nombre, "descripcion": t.descripcion, "peso": t.peso,
             "items": items.get(t.id, [])}
            for t in TestMovilidad.objects.filter(activo=True)]


# --- Tests físicos -------------------------------------------------------

class MedicionEntrada(serializers.Serializer):
    prueba = serializers.SlugRelatedField(slug_field="codigo", queryset=PruebaFisica.objects.all())
    lado = serializers.ChoiceField(choices=Medicion.Lado.choices, required=False, allow_blank=True, default="")
    valor = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True)
    # VAM: velocidad de salida y tiempo aguantado («10:31»).
    velocidad_inicial = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, allow_null=True)
    tiempo = serializers.CharField(required=False, allow_blank=True)

    def validate(self, d):
        p = d["prueba"]
        if p.tipo == PruebaFisica.Tipo.VAM:
            if d.get("velocidad_inicial") is None or not d.get("tiempo"):
                raise serializers.ValidationError(f"{p.nombre}: pon la velocidad de salida y el tiempo.")
            try:
                t = tiempo_a_segundos(d["tiempo"])
            except ValueError as e:
                raise serializers.ValidationError(f"{p.nombre}: {e}")
            aj = p.ajustes or {}
            v = vam(d["velocidad_inicial"], t, aj.get("incremento", 1), aj.get("etapa_s", 60))
            if v is None:
                raise serializers.ValidationError(f"{p.nombre}: el tiempo no puede ser 0.")
            d["valor"] = v
            d["datos"] = {"velocidad_inicial": float(d["velocidad_inicial"]), "tiempo_s": t}
        elif d.get("valor") is None:
            raise serializers.ValidationError(f"{p.nombre}: falta el valor.")
        if p.por_lado and d.get("lado") not in ("I", "D"):
            raise serializers.ValidationError(f"{p.nombre}: di de qué lado es.")
        if not p.por_lado:
            d["lado"] = ""
        return d


class SesionSerializer(serializers.ModelSerializer):
    mediciones = MedicionEntrada(many=True, write_only=True)

    class Meta:
        model = SesionTests
        fields = ["id", "jugador", "fecha", "fase", "notas", "mediciones"]

    def validate(self, data):
        jugador = data.get("jugador") or getattr(self.instance, "jugador", None)
        fecha = data.get("fecha") or getattr(self.instance, "fecha", None)
        otra = SesionTests.objects.filter(jugador=jugador, fecha=fecha)
        if self.instance is not None:
            otra = otra.exclude(pk=self.instance.pk)
            if "jugador" in data and data["jugador"] != self.instance.jugador:
                raise serializers.ValidationError({"jugador": "No se cambia el jugador."})
        if otra.exists():
            raise serializers.ValidationError({"fecha": "Ya hay tests de ese día: ábrelos y cámbialos."})
        vistas = set()
        for m in data.get("mediciones", []):
            clave = (m["prueba"].pk, m["lado"])
            if clave in vistas:
                raise serializers.ValidationError({"mediciones": f"{m['prueba'].nombre} está repetida."})
            vistas.add(clave)
        return data

    def _guardar_mediciones(self, sesion, mediciones):
        sesion.mediciones.all().delete()
        Medicion.objects.bulk_create([
            Medicion(sesion=sesion, prueba=m["prueba"], lado=m["lado"], valor=m["valor"], datos=m.get("datos", {}))
            for m in mediciones])

    def create(self, data):
        mediciones = data.pop("mediciones", [])
        sesion = super().create(data)
        self._guardar_mediciones(sesion, mediciones)
        return sesion

    def update(self, sesion, data):
        mediciones = data.pop("mediciones", None)
        sesion = super().update(sesion, data)
        if mediciones is not None:
            self._guardar_mediciones(sesion, mediciones)
        return sesion


DIAS_PESO = 30


def sesiones_a_dicts(sesiones):
    """Las sesiones por orden de fecha. Los tests de una ronda se reparten en
    varios días (peso y saltos, fuerza, carrera): la altura es la última medida
    y, para la fuerza respecto al peso, vale el peso de los 30 días de antes."""
    out, altura, peso, dia_peso = [], None, None, None
    for s in sesiones:
        if peso is not None and (s.fecha - dia_peso).days > DIAS_PESO:
            peso = None
        d = sesion_a_dict(s, altura=altura, peso=peso)
        suyo = lambda c: d["valores"].get(c, {}).get("-", {}).get("valor")
        altura = suyo("altura") or altura
        if suyo("peso"):
            peso, dia_peso = suyo("peso"), s.fecha
        out.append(d)
    return out


def sesion_a_dict(s, altura=None, peso=None):
    """`altura` y `peso`: los últimos de antes, por si este día no se midieron."""
    from .calculo import imc

    valores = {}
    for m in s.mediciones.all():
        v = {"valor": float(m.valor), **({"datos": m.datos} if m.datos else {})}
        valores.setdefault(m.prueba.codigo, {})[m.lado or "-"] = v
    peso_hoy = valores.get("peso", {}).get("-", {}).get("valor")
    altura = valores.get("altura", {}).get("-", {}).get("valor") or altura
    return {"id": s.id, "fecha": s.fecha, "fase": s.fase, "fase_display": s.get_fase_display() if s.fase else "",
            "notas": s.notas, "autor": s.nombre_autor, "valores": valores, "imc": imc(peso_hoy, altura),
            "peso_ref": peso_hoy or peso}


# --- Movilidad -----------------------------------------------------------

class ValoracionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ValoracionMovilidad
        fields = ["id", "jugador", "fecha", "marcas", "notas", "observaciones"]

    def validate_marcas(self, marcas):
        if not isinstance(marcas, dict):
            raise serializers.ValidationError("Formato no válido.")
        tests = {t["codigo"]: t for t in catalogo_movilidad()}
        limpio = {}
        for codigo, por_item in marcas.items():
            t = tests.get(codigo)
            if t is None or not isinstance(por_item, dict):
                raise serializers.ValidationError(f"Test desconocido: {codigo}.")
            items = {i["codigo"]: i for i in t["items"]}
            limpio[codigo] = {}
            for icod, valor in por_item.items():
                item = items.get(icod)
                if item is None:
                    raise serializers.ValidationError(f"{t['nombre']}: ítem desconocido ({icod}).")
                if item["por_lado"]:
                    if not isinstance(valor, dict) or any(k not in ("I", "D") or v not in (0, 1, 2)
                                                          for k, v in valor.items()):
                        raise serializers.ValidationError(f"{t['nombre']}: «{item['texto']}» va por lado.")
                    limpio[codigo][icod] = {k: v for k, v in valor.items() if v}
                else:
                    if valor not in (0, 1, 2):
                        raise serializers.ValidationError(f"{t['nombre']}: marca no válida.")
                    if valor:
                        limpio[codigo][icod] = valor
        return limpio

    def validate_notas(self, notas):
        if not isinstance(notas, dict):
            raise serializers.ValidationError("Formato no válido.")
        return {k: str(v)[:1000] for k, v in notas.items() if str(v).strip()}

    def validate(self, data):
        if self.instance is not None and "jugador" in data and data["jugador"] != self.instance.jugador:
            raise serializers.ValidationError({"jugador": "No se cambia el jugador."})
        return data


def valoracion_a_dict(v, cat=None):
    from .calculo import notas_valoracion

    cat = cat if cat is not None else catalogo_movilidad()
    return {"id": v.id, "fecha": v.fecha, "evaluador": v.nombre_evaluador, "marcas": v.marcas, "notas": v.notas,
            "observaciones": v.observaciones, "resultado": notas_valoracion(cat, v.marcas)}
