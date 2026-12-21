"""El circuito del informe de Competición de tardes (27/10/2026) y, desde el
10/11/2026, también de Alto rendimiento (lo valida dirección y el head coach de
su color). Desde el 17/11/2026 el de Alto rendimiento puede llevar además la
parte física (opcional: manda el tenis). Desde el 01/12/2026, los invitados:
dirección elige el entrenador (tenis) y el preparador (física) de cada uno, y
lo validan dirección y el head coach de ese entrenador.

Tenis y físico se hacen por separado; cada uno queda colgando del informe
abierto de su jugador. Cuando las dos partes están terminadas, el informe pasa
a «pendiente de validar»: se genera el PDF conjunto, se guarda en Drive en la
carpeta «Pendientes de validar» del jugador y se avisa a quien valida. Quien
valida lo aprueba (va a «Validados y enviados») o lo devuelve con una nota a
quien hizo esa parte. El envío por correo a las familias aún no existe: al
aprobar se guardan los destinatarios para cuando lo haya.
"""
import logging
from datetime import timedelta

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.utils import timezone

from academy import envios
from academy.models import Aviso
from academy.permissions import (
    COORDINA_TARDES, FISICO_AR, es_coach, es_coordinador_tardes, es_direccion, usuarios_avisar_validar,
    usuarios_direccion, valida_informes,
)

from .models import (
    AsignacionFisica, AsignacionInforme, Evaluacion, EvaluacionFisica, FisicoExterno, Informe, MiembroTardes,
)

log = logging.getLogger(__name__)

CICLO_PRONTO = 75     # días desde la validación: «toca pronto»
CICLO_VENCIDO = 90    # «vencido»
PRIMERA_TRAS_ALTA = 7  # un jugador nuevo, a la semana de su alta


class InformeError(Exception):
    """Algo que el usuario tiene que saber (se devuelve como 400)."""


def idioma_familia(jugador, defecto="ES"):
    """Idioma del PDF que se envía a la familia (02/11/2026): lo demás va
    siempre en español. Sin dato, `defecto` (el de las evaluaciones de antes,
    cuando lo elegía el entrenador)."""
    try:
        return jugador.datos_informe.idioma
    except ObjectDoesNotExist:
        return defecto


AL_JUGADOR = "Jugador"  # el «quién» del correo del propio jugador


def destinatarios_propuestos(jugador, que=envios.INFORMES, a_todos=False):
    """A qué correos va `que` (informes o calendarios): los de los padres, el
    del jugador o todos, según lo elegido en su ficha (18/12/2026). Si al
    elegido le falta el correo no se manda a otro: sale como que falta.
    `a_todos`: a unos y a otro, diga lo que diga la ficha."""
    datos = getattr(jugador, "datos_informe", None)
    out = []
    if a_todos or envios.a_padres(jugador, que):
        if jugador.email:
            out.append({"email": jugador.email, "quien": (datos.quien_1 if datos else "") or "Familia"})
        if datos and datos.email_2:
            out.append({"email": datos.email_2, "quien": datos.quien_2 or "Familia"})
    suyo = jugador.email_jugador
    if (a_todos or envios.al_jugador(jugador, que)) and suyo and suyo.lower() not in {d["email"].lower() for d in out}:
        out.append({"email": suyo, "quien": AL_JUGADOR})
    return out


def _de_quien(jugador, destinatarios, que):
    """Separa los correos escritos a mano en (los de los padres, el del
    jugador). Es del jugador el que va marcado como suyo, el que ya está en su
    ficha y, si lo elegido es enviarle solo a él, también uno nuevo."""
    datos = getattr(jugador, "datos_informe", None)
    de_padres = {e.lower() for e in (jugador.email, datos.email_2 if datos else "") if e}
    padres, suyos = [], []
    for d in destinatarios or []:
        email = str(d.get("email", "")).strip().lower()
        if not email:
            continue
        suyo = str(d.get("quien", "")).strip().lower() == AL_JUGADOR.lower() or (
            email not in de_padres
            and (email == jugador.email_jugador.lower() or not envios.a_padres(jugador, que)))
        (suyos if suyo else padres).append(d)
    return padres, suyos


def informe_abierto(jugador, crear=True):
    """El informe en curso del jugador (no validado). Si no hay y `crear`, uno nuevo."""
    inf = jugador.informes.exclude(estado=Informe.Estado.VALIDADO).order_by("-creado").first()
    if inf is None and crear:
        inf = Informe.objects.create(jugador=jugador)
    return inf


def validado_sin_fisica(jugador):
    """El informe ya validado al que todavía se le puede sumar la física que
    llega tarde (24/11/2026): el último validado del jugador, sin parte física,
    sin enviar a la familia y de este trimestre (validado hace menos de 75
    días). Si no, la física es para el informe siguiente."""
    ult = ultimo_validado(jugador)
    if ult is None or ult.fisica_id or ult.enviado_en:
        return None
    if (timezone.now() - ult.validado_en).days >= CICLO_PRONTO:
        return None
    return ult


def _reabrir_para_fisica(inf, ev):
    """Vuelve a abrir el informe validado para sumarle la física (24/11/2026).
    Como al reabrirlo para corregir: versión nueva y, al terminar la física,
    otra vez a validar con el PDF completo. Si estaba programado para salir,
    deja de estarlo; se avisa a quien lo aprobó y a quien lo programó."""
    avisar = [inf.validado_por, inf.envio_programado_por if inf.envio_programado else None]
    reabrir(inf, None)
    _avisar(avisar, f"Informe de {inf.jugador.nombre}: se le suma la parte física",
            f"{ev.nombre_evaluador or 'El preparador'} está haciendo la preparación física de este informe, que "
            f"ya estaba aprobado y aún no se había enviado a la familia. Cuando la termine, vuelve a validar "
            f"con el PDF completo{' (se ha cancelado el envío programado)' if avisar[1] else ''}.")


def vincular(ev):
    """Cuelga una evaluación recién creada (de tenis o física) del informe
    abierto de su jugador. Si ese informe ya tiene esa parte, no deja crear
    otra: hay que seguir con la que hay.

    Desde el 10/11/2026 también Alto rendimiento (decisión 12): su informe pasa
    por la misma validación y lo manda la parte de tenis. Desde el 17/11/2026
    la parte física también se cuelga del informe de Alto rendimiento (se suma
    al PDF, sin hacer falta para validarlo). Desde el 24/11/2026, la física que
    llega cuando el tenis ya está validado se suma a ese informe si aún no ha
    salido hacia la familia (antes abría el del trimestre siguiente)."""
    campo = "tenis" if isinstance(ev, Evaluacion) else "fisica"
    with transaction.atomic():
        inf = informe_abierto(ev.jugador, crear=False)
        if inf is None and campo == "fisica":
            inf = validado_sin_fisica(ev.jugador)
            if inf is not None:
                _reabrir_para_fisica(inf, ev)
        if inf is None:
            inf = Informe.objects.create(jugador=ev.jugador)
        actual = getattr(inf, campo)
        if actual is not None and actual.pk != ev.pk:
            raise InformeError(actual.pk)
        setattr(inf, campo, ev)
        inf.save(update_fields=[campo, "actualizado"])
    return inf


def parte_existente(jugador, campo):
    """La evaluación de esa parte que ya está en el informe abierto, si la hay."""
    inf = informe_abierto(jugador, crear=False)
    return getattr(inf, campo) if inf else None


def _avisar(usuarios, titulo, mensaje):
    vistos = set()
    for u in usuarios:
        if u is None or u.pk in vistos:
            continue
        vistos.add(u.pk)
        Aviso.objects.create(usuario=u, tipo=Aviso.Tipo.GENERAL, titulo=titulo, mensaje=mensaje)


def autores(inf, partes=("tenis", "fisico")):
    out = []
    if "tenis" in partes and inf.tenis and inf.tenis.evaluador:
        out.append(inf.tenis.evaluador)
    if "fisico" in partes and inf.fisica and inf.fisica.evaluador:
        out.append(inf.fisica.evaluador)
    return out


def idioma_pdf(inf):
    """El idioma del PDF que se guarda: en español mientras se revisa; una vez
    validado, el de la familia, que es el que se le envía."""
    if inf.estado != Informe.Estado.VALIDADO:
        return "ES"
    return idioma_familia(inf.jugador, inf.tenis.idioma if inf.tenis else "ES")


def pdf_de(inf, idioma="ES"):
    """(nombre, contenido) del PDF del informe. Tardes lleva tenis y físico;
    Alto rendimiento, el tenis y la página física si ya está terminada, con
    la misma maqueta (foto subida y evolución respecto al último validado)."""
    from . import pdf

    return pdf.nombre_informe(inf, idioma), pdf.generar_informe(inf, idioma)


def puede_validar(user, inf):
    """Quién aprueba, devuelve o reabre este informe. Alto rendimiento
    (12/11/2026): dirección y el head coach de su color. Invitados
    (01/12/2026): dirección y el head coach del entrenador que le ha asignado
    dirección. Tardes: quien tiene «Valida informes»."""
    if inf.circuito == "invitado":
        return es_direccion(user) or any(u.pk == user.pk for u in head_coaches_invitado(inf.jugador))
    if inf.circuito == "alto_rendimiento":
        if es_direccion(user):
            return True
        if not es_coach(user):
            return False
        from academy.models import Jugador
        from academy.scope import jugadores_que_evalua

        return jugadores_que_evalua(user, base=Jugador.objects.all()).filter(pk=inf.jugador_id).exists()
    return valida_informes(user)


def puede_enviar(user, inf):
    """Quién envía este informe a la familia (o programa o cancela su envío):
    dirección, Administración y quien tenga «Envía informes», todos; el head
    coach, desde el 25/11/2026, los de Alto rendimiento que valida (los de su
    color); y quien coordina Competición de tardes, desde el 21/12/2026, los de
    tardes (Alberto Sanz: antes solo los aprobaba)."""
    from academy.permissions import envia_informes

    if envia_informes(user):
        return True
    if inf.circuito == "tardes" and es_coordinador_tardes(user):
        return True
    # El de un invitado, el head coach que lo valida (01/12/2026).
    return inf.circuito in ("alto_rendimiento", "invitado") and es_coach(user) and puede_validar(user, inf)


def head_coaches_de(jugador):
    """Los head coaches del color del jugador: los de los bloques donde está
    quien le gestiona."""
    from academy.models import Coach

    gestores = [jugador.entrenador_responsable_id, *jugador.cogestores.values_list("pk", flat=True)]
    coaches = (Coach.objects.filter(activo=True, entrenadores__in=[g for g in gestores if g],
                                    user__isnull=False, user__is_active=True)
               .select_related("user").distinct())
    return [c.user for c in coaches]


def usuarios_validan(inf):
    """A quién se avisa de que este informe está listo para validar."""
    if inf.circuito == "invitado":
        return usuarios_direccion() + head_coaches_invitado(inf.jugador)
    if inf.circuito == "alto_rendimiento":
        return usuarios_direccion() + head_coaches_de(inf.jugador)
    return usuarios_avisar_validar()


def guardar_en_drive(inf):
    """Genera el PDF del informe y lo deja en la carpeta que toca según el
    estado y el circuito. Devuelve un aviso si Drive o la traducción fallan
    (el informe sigue en la app)."""
    from . import drive, ia, traduccion

    if not (drive.configurado() or drive.ct_configurado()):
        return None
    idioma, aviso = idioma_pdf(inf), None
    if idioma != "ES":
        try:
            traduccion.tenis(inf.tenis, idioma)
            if inf.fisica:
                traduccion.fisica(inf.fisica, idioma)
        except ia.IANoDisponible as e:
            idioma, aviso = "ES", f"No se ha podido traducir el PDF ({e}): en Drive queda en español. Pulsa «Guardar en Drive» para reintentarlo."
    try:
        drive.subir_informe(inf, idioma)
        inf.save(update_fields=["drive_file_id", "drive_url", "drive_carpeta", "actualizado"])
    except drive.DriveNoDisponible as e:
        return f"{e} El informe está en la app; se reintenta al validar."
    # Si la familia lo recibe en otro idioma, en Drive queda también el de
    # quien lo ha hecho, en español (17/11/2026); si ya no hace falta, se quita.
    try:
        if idioma != "ES":
            drive.subir_informe(inf, "ES", copia_es=True)
        elif inf.drive_file_id_es:
            drive.a_la_papelera(inf.drive_file_id_es)
            inf.drive_file_id_es, inf.drive_url_es = "", ""
        inf.save(update_fields=["drive_file_id_es", "drive_url_es", "actualizado"])
    except drive.DriveNoDisponible as e:
        aviso = " ".join(filter(None, [aviso, f"{e} La copia en español no se ha guardado; pulsa «Guardar en Drive» para reintentarlo."]))
    return aviso


def tras_borrar_parte(inf, fisica=False):
    """Después de borrar una evaluación: si su informe se ha quedado sin
    ninguna parte, se borra también, y su PDF va a la papelera de Drive
    (12/11/2026: se borran los de prueba para empezar del 1 al 10). Si se
    borra la física de un informe de Alto rendimiento (o, desde el 03/12/2026,
    de tardes) que se había reabierto para sumársela (24/11/2026), el tenis ya
    terminado vuelve a validar."""
    from . import drive

    if inf is None:
        return
    inf = Informe.objects.filter(pk=inf.pk).first()
    if inf is None:
        return
    if (fisica and inf.tenis_id and inf.estado == Informe.Estado.EN_CURSO
            and inf.fisica_opcional and inf.completo):
        parte_terminada(inf.tenis)
        return
    if inf.tenis_id or inf.fisica_id:
        return
    drive.a_la_papelera(inf.drive_file_id)
    inf.delete()


def parte_terminada(ev):
    """Se llama al terminar (o volver a terminar) una parte. Si con ella el
    informe queda completo, pasa a pendiente de validar."""
    inf = getattr(ev, "informe", None)
    if inf is None and isinstance(ev, Evaluacion) and parte_existente(ev.jugador, "tenis") is None:
        # Una de Alto rendimiento empezada antes de que entrara en el circuito
        # (10/11/2026): al terminarla se cuelga de su informe como las nuevas.
        inf = vincular(ev)
    if inf is None:
        return None
    inf.refresh_from_db()
    if not inf.completo:
        return inf
    # La física opcional (Alto rendimiento y, desde el 03/12/2026, tardes) puede
    # llegar después de que el tenis haya pasado a validar.
    fisica_de_ar = isinstance(ev, EvaluacionFisica) and inf.fisica_opcional
    if fisica_de_ar and inf.estado == Informe.Estado.DEVUELTO and "fisico" not in inf.devuelto_partes:
        # La física no era lo devuelto: no se da por corregido el tenis.
        return inf
    if inf.estado == Informe.Estado.PENDIENTE:
        # Ya estaba pendiente y se ha retocado: se rehace el PDF, sin avisar otra vez.
        inf.save(update_fields=["actualizado"])
        guardar_en_drive(inf)
        if fisica_de_ar:
            # Física opcional: llega después del tenis; quien valida tiene que
            # saber que el PDF ya la lleva.
            _avisar(usuarios_validan(inf), f"Informe de {inf.jugador.nombre}: parte física terminada",
                    f"{inf.fisica.nombre_evaluador} ha terminado la preparación física. "
                    f"Ya está en el PDF del informe, que sigue pendiente de validar.")
        return inf
    corregido = inf.estado == Informe.Estado.VALIDADO
    if corregido:
        inf.version += 1
    inf.estado = Informe.Estado.PENDIENTE
    inf.devuelto_partes = []
    inf.save()
    guardar_en_drive(inf)
    nombre = inf.jugador.nombre
    # Tardes: se avisa a quien coordina (decisión 11). Alto rendimiento, a
    # dirección, que es quien lo valida (12/11/2026).
    if fisica_de_ar:
        # La física que se suma a un informe reabierto para ella (24/11/2026).
        partes = (f"{inf.fisica.nombre_evaluador} ha terminado la preparación física; el tenis "
                  f"({inf.tenis.nombre_evaluador}) ya estaba. El PDF ya lleva las dos partes.")
    elif inf.circuito == "alto_rendimiento":
        partes = f"{inf.tenis.nombre_evaluador} ha terminado la evaluación de tenis."
    elif inf.fisica_opcional and not (inf.fisica and inf.fisica.estado == EvaluacionFisica.Estado.TERMINADA):
        # Tardes sin física (03/12/2026): se puede validar ya; si el preparador
        # la termina antes de enviarlo, se suma al PDF.
        partes = f"{inf.tenis.nombre_evaluador} ha terminado la evaluación de tenis. No lleva preparación física: "
        partes += ("la hace por su cuenta (externo)." if inf.jugador_id in externos()
                   else "si el preparador la termina antes de enviarlo, se suma al PDF.")
    else:
        partes = "Tenis y preparación física están terminados."
    _avisar(usuarios_validan(inf),
            f"Informe de {nombre} {'corregido, ' if corregido else ''}listo para validar",
            f"{partes} Revísalo en Rendimiento → Informes y apruébalo o devuélvelo con una nota.")
    return inf


def aprobar(inf, usuario, destinatarios):
    if inf.estado != Informe.Estado.PENDIENTE:
        raise InformeError("Solo se aprueban informes pendientes de validar.")
    if inf.fisica_opcional and inf.fisica and inf.fisica.estado != EvaluacionFisica.Estado.TERMINADA:
        # En Alto rendimiento y en tardes la física es opcional, pero si se ha
        # empezado no se deja a medias en un informe aprobado (que ya no se toca).
        raise InformeError("La parte física está empezada y sin terminar: que se termine antes de aprobar el "
                           "informe (o se borra, si no va a llevarla).")
    inf.estado = Informe.Estado.VALIDADO
    inf.validado_por = usuario
    inf.validado_en = timezone.now()
    inf.destinatarios = destinatarios
    inf.save()
    guardar_correos_en_ficha(inf.jugador, destinatarios)
    aviso_drive = guardar_en_drive(inf)
    siguiente = "" if inf.circuito == "invitado" else " El siguiente toca en unos 90 días."
    # Reunión con el jugador (02/12/2026): la hace el entrenador de tenis y, si
    # el jugador ha cambiado de entrenador desde entonces, también el de ahora.
    reunion = [u for u in (entrenador_reunion(inf), responsable_reunion(inf)) if u is not None] \
        if inf.falta_reunion else []
    otros = [u for u in autores(inf) if all(u.pk != r.pk for r in reunion)]
    _avisar(otros, f"Informe de {inf.jugador.nombre} validado",
            f"Ya está validado y en la carpeta «Validados» de Drive.{siguiente}")
    if reunion:
        _avisar(reunion, f"Informe de {inf.jugador.nombre} validado: fija la reunión",
                f"Ya está validado. Ahora te toca reunirte con {inf.jugador.nombre} para comentárselo: pon el día "
                f"y la hora en Rendimiento → Evaluaciones y, cuando la hayas hecho, confirma que está hecha. "
                f"Después se envía a la familia.{siguiente}")
    return aviso_drive


def para_familia(inf):
    """A quién va el informe: los correos que se pusieron al aprobarlo y, si
    no se puso ninguno y aún no ha salido, los de la ficha del jugador
    (14/12/2026): así basta con añadir el correo en la ficha, cuando sea."""
    if inf.destinatarios:
        return inf.destinatarios
    if inf.estado == Informe.Estado.VALIDADO and not inf.enviado_en:
        return destinatarios_propuestos(inf.jugador)
    return []


def _limpia_destinatarios(destinatarios):
    from django.core.exceptions import ValidationError as ErrorDjango
    from django.core.validators import validate_email

    out = []
    for d in destinatarios or []:
        if not isinstance(d, dict):
            continue
        email = str(d.get("email", "")).strip()
        if not email:
            continue
        try:
            validate_email(email)
        except ErrorDjango:
            raise InformeError(f"«{email}» no es un correo válido.")
        if email.lower() in {x["email"].lower() for x in out}:
            continue
        out.append({"email": email, "quien": str(d.get("quien", "")).strip()[:40] or "Familia"})
    return out


def poner_correos_en_ficha(jugador, destinatarios):
    """Deja en la ficha del jugador los correos de la familia tal cual
    (14/12/2026): el primero en su correo y el segundo, si lo hay, en el
    segundo correo. A diferencia de `guardar_correos_en_ficha`, cambia lo que
    hubiera: se usa cuando alguien corrige el correo a propósito. El del
    jugador va a su sitio; si no viene ninguno de los padres (o ninguno suyo),
    los que hubiera no se tocan."""
    from .models import DatosInforme

    padres, suyos = _de_quien(jugador, destinatarios, envios.INFORMES)
    if suyos and jugador.email_jugador != suyos[0]["email"]:
        jugador.email_jugador = suyos[0]["email"]
        jugador.save(update_fields=["email_jugador"])
    if not padres:
        return
    primero = padres[0]
    segundo = padres[1] if len(padres) > 1 else {"email": "", "quien": ""}
    quien = lambda d: "" if d["quien"].lower() == "familia" else d["quien"]  # noqa: E731
    if jugador.email != primero["email"]:
        jugador.email = primero["email"]
        jugador.save(update_fields=["email"])
    datos = DatosInforme.objects.filter(jugador=jugador).first()
    if datos is None:
        datos = DatosInforme(jugador=jugador, idioma=idioma_familia(jugador))
    datos.quien_1, datos.email_2, datos.quien_2 = quien(primero), segundo["email"], quien(segundo)
    datos.save()


def cambiar_correo_familia(inf, usuario, destinatarios):
    """Pone o cambia el correo de la familia de un informe ya aprobado
    (14/12/2026): antes, si se aprobaba sin correo, no había manera de
    enviarlo. Lo hace quien puede enviarlo, y queda también en la ficha."""
    if inf.estado != Informe.Estado.VALIDADO:
        raise InformeError("El correo de un informe sin aprobar se pone al aprobarlo.")
    if not puede_enviar(usuario, inf):
        raise InformeError("Cambia el correo quien puede enviar este informe.")
    limpios = _limpia_destinatarios(destinatarios)
    if not limpios:
        raise InformeError(f"Pon al menos un {envios.falta_correo(inf.jugador, envios.INFORMES)}.")
    inf.destinatarios = limpios
    inf.save(update_fields=["destinatarios", "actualizado"])
    poner_correos_en_ficha(inf.jugador, limpios)
    ficha_a_informes(inf.jugador, excepto=inf.pk)
    return inf


def ficha_a_informes(jugador, excepto=None):
    """Cuando cambian los correos de la ficha (14/12/2026) o a quién se le
    envían los informes (18/12/2026), los del jugador ya aprobados y sin enviar
    pasan a ir a esos correos: la ficha es donde se cambian. Conserva el
    «quién» que ya tuviera cada correo de los padres."""
    from academy.models import Jugador

    jugador = Jugador.objects.select_related("datos_informe").get(pk=jugador.pk)
    nuevos = destinatarios_propuestos(jugador)
    pendientes = Informe.objects.filter(jugador=jugador, estado=Informe.Estado.VALIDADO, enviado_en__isnull=True)
    for inf in pendientes.exclude(pk=excepto) if excepto else pendientes:
        quien = {d.get("email", "").lower(): d.get("quien") for d in inf.destinatarios or []
                 if d.get("quien") != AL_JUGADOR}
        para = [d if d["quien"] == AL_JUGADOR else {**d, "quien": quien.get(d["email"].lower()) or d["quien"]}
                for d in nuevos]
        if para != inf.destinatarios:
            inf.destinatarios = para
            inf.save(update_fields=["destinatarios", "actualizado"])


def guardar_email_2(jugador, email_2, quien_2=None):
    """El segundo correo de la familia, que vive en DatosInforme (la ficha
    tiene uno solo). Vacío lo borra."""
    from .models import DatosInforme

    datos = DatosInforme.objects.filter(jugador=jugador).first()
    if datos is None:
        if not email_2:
            return
        datos = DatosInforme(jugador=jugador, idioma=idioma_familia(jugador))
    datos.email_2 = email_2 or ""
    if quien_2 is not None or not email_2:
        datos.quien_2 = (quien_2 or "") if email_2 else ""
    datos.save()


def guardar_correos_en_ficha(jugador, destinatarios, que=envios.INFORMES):
    """Los correos que quien aprueba escribe a mano se quedan en la ficha del
    jugador (24/11/2026), para que el siguiente informe ya los proponga. Solo
    rellena lo que estaba vacío (el primer correo de los padres, luego el
    segundo, o el del jugador): nunca cambia ni quita uno que ya hubiera.
    Devuelve cuántos ha guardado."""
    from django.core.exceptions import ValidationError as ErrorDjango
    from django.core.validators import validate_email

    from .models import DatosInforme

    datos = DatosInforme.objects.filter(jugador=jugador).first()
    ya = {e.lower() for e in (jugador.email, datos.email_2 if datos else "") if e}
    guardados = 0
    padres, suyos = _de_quien(jugador, destinatarios, que)
    for d in suyos[:1]:
        email = str(d.get("email", "")).strip()
        if not email or jugador.email_jugador:
            continue
        try:
            validate_email(email)
        except ErrorDjango:
            continue
        jugador.email_jugador = email
        jugador.save(update_fields=["email_jugador"])
        guardados += 1
    for d in padres:
        email = str(d.get("email", "")).strip()
        quien = str(d.get("quien", "")).strip()
        quien = "" if quien.lower() == "familia" else quien[:40]
        if not email or email.lower() in ya:
            continue
        try:
            validate_email(email)
        except ErrorDjango:
            continue
        if not jugador.email:
            jugador.email = email
            jugador.save(update_fields=["email"])
            if datos is not None and quien and not datos.quien_1:
                datos.quien_1 = quien
                datos.save(update_fields=["quien_1"])
        elif datos is None or not datos.email_2:
            if datos is None:
                datos = DatosInforme.objects.create(jugador=jugador, idioma=idioma_familia(jugador))
            datos.email_2, datos.quien_2 = email, quien
            datos.save(update_fields=["email_2", "quien_2"])
        else:
            break
        ya.add(email.lower())
        guardados += 1
    return guardados


def usuarios_envian(inf=None):
    """Quien envía los informes a las familias: dirección, Administración y
    quien tenga la función «Envía informes»; los de tardes, también quien
    coordina Competición de tardes (21/12/2026)."""
    from django.db.models import Q

    from academy.permissions import ENVIA_INFORMES

    q = Q(role="SUPERADMIN") | Q(is_superuser=True) | Q(role="ADMINISTRACION") | Q(funciones__codigo=ENVIA_INFORMES)
    if inf is not None and inf.circuito == "tardes":
        q |= Q(funciones__codigo=COORDINA_TARDES)
    return _usuarios(q)


def _sin_donde_enviar(inf):
    """El «ojo» de los avisos de «listo para enviar»: sin correo ni WhatsApp
    no se puede enviar. Con uno de los dos, nada que decir."""
    if para_familia(inf):
        return ""
    from whatsapp.servicio import no_sale_por_whatsapp

    if not no_sale_por_whatsapp(inf.jugador, "INFORME"):
        return ""
    return (f" Ojo: no tiene {envios.falta_correo(inf.jugador, envios.INFORMES)} ni WhatsApp, así que aún no se "
            f"puede enviar.")


def avisar_para_enviar(inf, usuario):
    """Si lo aprueba quien no puede enviarlo (el coordinador de tardes), se
    avisa a quien envía de que hay uno listo (24/11/2026): antes se quedaba en
    «Validados» sin que nadie lo supiera. El head coach envía los suyos desde
    el 25/11/2026, así que al aprobar no avisa a nadie. Si aún falta la
    reunión con el jugador (02/12/2026), el aviso sale al confirmarla."""
    if puede_enviar(usuario, inf) or inf.falta_reunion:
        return
    quien = usuario.get_full_name() or usuario.username
    falta = _sin_donde_enviar(inf)
    _avisar([u for u in usuarios_envian(inf) if u.pk != usuario.pk],
            f"Informe de {inf.jugador.nombre} aprobado: listo para enviar",
            f"Lo ha aprobado {quien}. Envíalo a la familia desde Rendimiento → Informes, en «Por enviar» "
            f"(ahora o mañana a las 8:30).{falta}")


def reabrir(inf, usuario):
    """Para corregir un informe ya aprobado, primero se reabre (10/11/2026):
    vuelve a «a medias» con una versión nueva y, al terminar otra vez la parte
    corregida, pasa de nuevo a validar. Hasta entonces nadie puede cambiarlo."""
    if inf.estado != Informe.Estado.VALIDADO:
        raise InformeError("Solo se reabren informes ya aprobados.")
    inf.estado = Informe.Estado.EN_CURSO
    inf.version += 1
    inf.validado_por = None
    inf.validado_en = None
    inf.envio_programado = None
    inf.envio_programado_por = None
    inf.save()
    return inf


def correo_configurado():
    from django.conf import settings

    from . import gmail

    return (gmail.configurado() or bool(getattr(settings, "EMAIL_HOST", ""))
            or settings.EMAIL_BACKEND.endswith("console.EmailBackend"))


def _correo_de_la_cuenta():
    """La dirección que envía (gestion@), sin el nombre que la acompaña."""
    from email.utils import parseaddr

    from django.conf import settings

    return getattr(settings, "CORREO_GMAIL", "") or parseaddr(settings.DEFAULT_FROM_EMAIL)[1]


def head_coaches(inf):
    """Quién atiende a la familia si responde (19/11/2026): en tardes, quien
    coordina Competición de tardes; en Alto rendimiento, el head coach del
    color de su entrenador responsable; en un invitado, el head coach del
    entrenador que le evalúa."""
    from academy.scope import coaches_del_entrenador

    if inf.circuito == "invitado":
        return head_coaches_invitado(inf.jugador)
    if inf.circuito == "alto_rendimiento":
        return [u for u in coaches_del_entrenador(inf.jugador.entrenador_responsable) if u.is_active]
    return coordinadores()


def responder_a(inf):
    """Las respuestas de la familia, a gestion@ y a su head coach (lo pidió
    Sergio el 20/10; 19/11/2026). Solo los que tienen correo en Club ›
    Personas y funciones."""
    lista = [_correo_de_la_cuenta()] + [u.email for u in head_coaches(inf) if u.email]
    vistos, out = set(), []
    for e in lista:
        if e and e.lower() not in vistos:
            vistos.add(e.lower())
            out.append(e)
    return out


def _sin_reunion_no(inf, usuario):
    """Primero, la reunión con el jugador (02/12/2026); dirección y el head
    coach que lo valida pueden enviarlo antes."""
    if inf.falta_reunion and not (usuario is not None and puede_saltar_reunion(usuario, inf)):
        quien = inf.tenis.nombre_evaluador if inf.tenis_id and inf.tenis.nombre_evaluador else "el entrenador"
        raise InformeError(f"Falta la reunión con el jugador: se podrá enviar cuando {quien} confirme que la ha "
                           f"hecho. Dirección y el head coach pueden enviarlo antes.")


def _listo_para_enviar(inf, usuario=None):
    if inf.estado != Informe.Estado.VALIDADO:
        raise InformeError("Solo se envían informes aprobados.")
    destinatarios = para_familia(inf)
    para = [d["email"] for d in destinatarios if d.get("email")]
    if not para:
        raise InformeError(f"Este informe no tiene a quién enviarse: añade el "
                           f"{envios.falta_correo(inf.jugador, envios.INFORMES)} (en el informe o en la ficha del "
                           f"jugador).")
    if not correo_configurado():
        raise InformeError("El envío por correo aún no está configurado en el servidor.")
    _sin_reunion_no(inf, usuario)
    if not inf.destinatarios:
        # Sale con los correos de la ficha: quedan apuntados en el informe.
        inf.destinatarios = destinatarios
        inf.save(update_fields=["destinatarios"])
    return para


def _mensaje(inf, para):
    """El correo del informe tal y como lo recibe la familia: su asunto y su
    texto, el PDF en su idioma y las respuestas a gestion@ y su head coach."""
    from django.conf import settings
    from django.core.mail import EmailMessage

    from .correo import correo

    idioma = idioma_pdf(inf)
    con_fisica = bool(inf.fisica_id and inf.fisica.estado == EvaluacionFisica.Estado.TERMINADA)
    nombre_pdf, contenido = pdf_de(inf, idioma)
    asunto, texto = correo(inf.jugador.nombre, idioma, inf.circuito, con_fisica)
    mensaje = EmailMessage(asunto, texto, settings.DEFAULT_FROM_EMAIL, para, reply_to=responder_a(inf))
    mensaje.attach(nombre_pdf, contenido, "application/pdf")
    return mensaje


def enviar_prueba(inf, email):
    """Manda a `email` (y a nadie más) el mismo correo que recibiría la familia,
    para verlo antes (25/11/2026). No cuenta como enviado: el informe no cambia."""
    from django.core.exceptions import ValidationError as ErrorDeCorreo
    from django.core.validators import validate_email

    if inf.estado != Informe.Estado.VALIDADO:
        raise InformeError("Solo se prueban informes aprobados.")
    email = (email or "").strip()
    try:
        validate_email(email)
    except ErrorDeCorreo:
        raise InformeError("Ese correo no es válido.")
    if not correo_configurado():
        raise InformeError("El envío por correo aún no está configurado en el servidor.")
    try:
        _mensaje(inf, [email]).send(fail_silently=False)
    except Exception as e:  # noqa: BLE001
        raise InformeError(f"No se ha podido enviar la prueba: {e}")
    log.info("Prueba del informe %s enviada a %s", inf.pk, email)
    return email


def enviar(inf, usuario):
    """Envía el informe aprobado a la familia por correo, con el PDF en su
    idioma (10/11/2026, decisión 13). Deja constancia de cuándo y quién."""
    para = _listo_para_enviar(inf, usuario)
    sin_reunion = inf.falta_reunion
    try:
        _mensaje(inf, para).send(fail_silently=False)
    except Exception as e:  # noqa: BLE001 — se guarda el motivo y se dice
        inf.envio_error = str(e)[:300]
        inf.save(update_fields=["envio_error", "actualizado"])
        raise InformeError(f"No se ha podido enviar: {e}")
    inf.enviado_en = timezone.now()
    inf.enviado_por = usuario
    inf.enviado_canal = Informe.Canal.CORREO
    inf.envio_error = ""
    inf.envio_programado = None
    inf.envio_programado_por = None
    # Queda constancia de que salió antes de la reunión (02/12/2026); un
    # reenvío después no lo borra.
    inf.enviado_sin_reunion = inf.enviado_sin_reunion or sin_reunion
    inf.save(update_fields=["enviado_en", "enviado_por", "enviado_canal", "envio_error", "envio_programado",
                            "envio_programado_por", "enviado_sin_reunion", "actualizado"])
    # Y por WhatsApp a quien haya dado permiso, en el minuto siguiente (15/12/2026).
    from whatsapp.servicio import informe_enviado
    informe_enviado(inf, usuario)
    return inf


def enviar_por_whatsapp(inf, usuario):
    """«Enviar por WhatsApp» (21/12/2026): el informe aprobado sale desde el
    número de G Tennis, con el PDF en su idioma, a los móviles con permiso de
    quien lo recibe (padres, jugador o los dos, como diga su ficha). No hace
    falta el correo. Nunca de noche: de 22:00 a 8:00 espera a las 8:00.

    Sin haber salido antes, o si la última vez salió solo por WhatsApp, cuenta
    como el envío del informe; si ya salió por correo, va además."""
    from whatsapp.servicio import WhatsAppError, informe_por_whatsapp

    if inf.estado != Informe.Estado.VALIDADO:
        raise InformeError("Solo se envían informes aprobados.")
    _sin_reunion_no(inf, usuario)
    sin_reunion = inf.falta_reunion
    try:
        informe_por_whatsapp(inf, usuario)
    except WhatsAppError as e:
        raise InformeError(str(e))
    if inf.enviado_en is None or inf.enviado_canal == Informe.Canal.WHATSAPP:
        inf.enviado_en = timezone.now()
        inf.enviado_por = usuario
        inf.enviado_canal = Informe.Canal.WHATSAPP
        inf.envio_error = ""
        inf.enviado_sin_reunion = inf.enviado_sin_reunion or sin_reunion
        inf.save(update_fields=["enviado_en", "enviado_por", "enviado_canal", "envio_error", "enviado_sin_reunion",
                                "actualizado"])
    return inf


HORA_ENVIO = (8, 30)  # 19/11/2026: lo programado sale a las 8:30 de la mañana siguiente


def proxima_salida(ahora=None):
    from datetime import datetime, time

    ahora = timezone.localtime(ahora or timezone.now())
    dia = ahora.date() + timedelta(days=1)
    return timezone.make_aware(datetime.combine(dia, time(*HORA_ENVIO)))


def programar(inf, usuario, cuando=None):
    """Deja el informe para que salga solo a las 8:30 de mañana (o a `cuando`)."""
    _listo_para_enviar(inf, usuario)
    inf.envio_programado = cuando or proxima_salida()
    inf.envio_programado_por = usuario
    inf.envio_error = ""
    inf.save(update_fields=["envio_programado", "envio_programado_por", "envio_error", "actualizado"])
    return inf


def cancelar_envio(inf):
    inf.envio_programado = None
    inf.envio_programado_por = None
    inf.save(update_fields=["envio_programado", "envio_programado_por", "actualizado"])
    return inf


def enviar_programados(ahora=None):
    """Lo llama el programador cada minuto: manda los que ya tocan. Si uno
    falla, no se reintenta solo: queda el motivo y se avisa a quien lo programó."""
    ahora = ahora or timezone.now()
    enviados = 0
    for inf in (Informe.objects.filter(estado=Informe.Estado.VALIDADO, envio_programado__lte=ahora)
                .select_related("jugador", "envio_programado_por")):
        quien = inf.envio_programado_por
        try:
            enviar(inf, quien)
            enviados += 1
        except InformeError as e:
            inf.envio_programado = None
            inf.envio_programado_por = None
            inf.save(update_fields=["envio_programado", "envio_programado_por", "actualizado"])
            if quien is not None:
                _avisar([quien], f"No se ha enviado el informe de {inf.jugador.nombre}",
                        f"{e} Puedes volver a enviarlo desde Informes.")
    return enviados


def devolver(inf, usuario, partes, nota):
    if inf.estado != Informe.Estado.PENDIENTE:
        raise InformeError("Solo se devuelven informes pendientes de validar.")
    partes = [p for p in partes if p in ("tenis", "fisico")]
    if not partes:
        raise InformeError("Indica qué parte hay que corregir: tenis, físico o las dos.")
    if not nota.strip():
        raise InformeError("Escribe qué hay que corregir.")
    inf.estado = Informe.Estado.DEVUELTO
    inf.devuelto_partes = partes
    inf.nota_devolucion = nota.strip()
    inf.devuelto_por = usuario
    inf.devuelto_en = timezone.now()
    inf.save()
    que = " y ".join({"tenis": "tenis", "fisico": "preparación física"}[p] for p in partes)
    destinatarios = autores(inf, partes)
    _avisar(destinatarios, f"Informe de {inf.jugador.nombre} devuelto: {que}",
            f"{usuario.get_full_name() or usuario.username}: {inf.nota_devolucion}")


# --- Reunión con el jugador (02/12/2026) ---------------------------------------
# Con el informe validado, el entrenador que hizo el tenis se reúne con el
# jugador para comentárselo: pone el día y la hora y, cuando la ha hecho, lo
# confirma. Hasta entonces el informe no sale hacia la familia, salvo que lo
# envíe dirección o el head coach que lo valida. Los invitados no pasan por
# reunión, y corregir el informe después no obliga a repetirla.
# Desde el 21/12/2026 también se reúne el entrenador que lleva hoy al jugador
# (su responsable o quien comparte la gestión): si el jugador ha cambiado de
# entrenador después de la evaluación, la reunión la puede hacer el nuevo.

def entrenador_reunion(inf):
    """Quien se reúne con el jugador: el entrenador que hizo la parte de tenis."""
    return inf.tenis.evaluador if inf.tenis_id and inf.tenis.evaluador_id else None


def gestiona_jugador(user, jugador):
    """`user` lleva hoy al jugador: es su entrenador responsable o comparte su gestión."""
    ent = getattr(user, "entrenador", None) if user is not None else None
    if ent is None or not ent.activo:
        return False
    return jugador.entrenador_responsable_id == ent.pk or jugador.cogestores.filter(pk=ent.pk).exists()


def responsable_reunion(inf):
    """El entrenador responsable de hoy, cuando el jugador ha cambiado de manos
    desde la evaluación: quien hizo el tenis ya no le lleva (ni comparte su
    gestión). A él también le llegan los avisos de la reunión. None si no hay
    cambio o si no tiene usuario activo."""
    resp = inf.jugador.entrenador_responsable
    if resp is None or not resp.activo or resp.user_id is None or not resp.user.is_active:
        return None
    evaluador = entrenador_reunion(inf)
    if evaluador is not None and (evaluador.pk == resp.user_id or gestiona_jugador(evaluador, inf.jugador)):
        return None
    return resp.user


def puede_reunirse(user, inf):
    """Fija y confirma la reunión el entrenador de tenis del informe, el que
    lleva hoy al jugador (21/12/2026) y, en su nombre, quien lo valida
    (dirección y el head coach)."""
    if not inf.reunion_necesaria:
        return False
    ent = entrenador_reunion(inf)
    return ((ent is not None and ent.pk == user.pk) or gestiona_jugador(user, inf.jugador)
            or puede_validar(user, inf))


def puede_saltar_reunion(user, inf):
    """Envían sin esperar a la reunión dirección y el head coach que valida ese informe."""
    return es_direccion(user) or (es_coach(user) and puede_validar(user, inf))


def datos_reunion(inf, user=None):
    """Lo que la web necesita de la reunión de un informe (None si no la lleva)."""
    if not inf.reunion_necesaria:
        return None
    local = lambda dt: timezone.localtime(dt).isoformat() if dt else None  # noqa: E731
    hecha_por = inf.reunion_hecha_por
    ent = entrenador_reunion(inf)
    # Los permisos solo cuentan con el informe validado (y así la lista de
    # evaluaciones no los calcula para los que están a medias).
    if inf.estado != Informe.Estado.VALIDADO:
        user = None
    evaluo = bool(user and ent and ent.pk == user.pk)
    # Le toca porque lleva hoy al jugador y quien hizo el tenis ya no (21/12/2026).
    # Si quien evaluó sigue llevándole, la reunión es suya: a quien comparte la
    # gestión no se le apunta como pendiente (aunque también puede fijarla).
    por_gestion = bool(user and not evaluo and gestiona_jugador(user, inf.jugador)
                       and not (ent is not None and gestiona_jugador(ent, inf.jugador)))
    return {
        "prevista": local(inf.reunion_prevista),
        "hecha_en": local(inf.reunion_hecha_en),
        "hecha_por": (hecha_por.get_full_name() or hecha_por.username) if hecha_por else None,
        "nota": inf.reunion_nota,
        "entrenador": (inf.tenis.nombre_evaluador or None) if inf.tenis_id else None,
        "es_mia": evaluo or por_gestion,
        "por_gestion": por_gestion,
        "puede": bool(user and puede_reunirse(user, inf)),
        "puede_enviar_antes": bool(user and puede_saltar_reunion(user, inf)),
    }


def _reunion_abierta(inf):
    if not inf.reunion_necesaria:
        raise InformeError("Este informe no pasa por reunión con el jugador.")
    if inf.estado != Informe.Estado.VALIDADO:
        raise InformeError("La reunión es con el informe ya validado.")


def fijar_reunion(inf, usuario, cuando):
    """Pone (o, con None, quita) el día y la hora de la reunión."""
    _reunion_abierta(inf)
    if inf.reunion_hecha_en:
        raise InformeError("La reunión ya está hecha.")
    inf.reunion_prevista = cuando
    inf.save(update_fields=["reunion_prevista", "actualizado"])
    return inf


def confirmar_reunion(inf, usuario, nota=""):
    """El entrenador confirma que se ha reunido con el jugador: desde ahora se
    puede enviar el informe, y se avisa a quien lo envía."""
    _reunion_abierta(inf)
    if inf.reunion_hecha_en:
        raise InformeError("La reunión ya estaba confirmada.")
    inf.reunion_hecha_en = timezone.now()
    inf.reunion_hecha_por = usuario
    inf.reunion_nota = (nota or "").strip()[:300]
    inf.save(update_fields=["reunion_hecha_en", "reunion_hecha_por", "reunion_nota", "actualizado"])
    _avisar_reunion_hecha(inf, usuario)
    return inf


def deshacer_reunion(inf, usuario):
    """Por si se marcó sin querer: vuelve a «reunión pendiente» con la fecha
    que tuviera. No se puede si el informe ya ha salido después de la reunión o
    está programado para salir."""
    if inf.reunion_hecha_en is None:
        raise InformeError("La reunión no estaba confirmada.")
    if inf.enviado_en and not inf.enviado_sin_reunion:
        raise InformeError("El informe ya se ha enviado a la familia: la reunión se queda como hecha.")
    if inf.envio_programado:
        raise InformeError("El informe está programado para enviarse: primero cancela el envío.")
    inf.reunion_hecha_en = None
    inf.reunion_hecha_por = None
    inf.reunion_nota = ""
    inf.save(update_fields=["reunion_hecha_en", "reunion_hecha_por", "reunion_nota", "actualizado"])
    return inf


def _avisar_reunion_hecha(inf, usuario):
    """Reunión hecha: aviso a quien envía el informe. Si lo aprobó alguien que
    también lo envía (dirección o el head coach), a esa persona; si no (el
    coordinador de tardes), a dirección, Administración y «Envía informes».
    Nadie si ya se envió o si quien confirma puede enviarlo él mismo."""
    if inf.enviado_en or puede_enviar(usuario, inf):
        return
    if inf.validado_por is not None and puede_enviar(inf.validado_por, inf):
        destinatarios = [inf.validado_por]
    else:
        destinatarios = usuarios_envian(inf)
    quien = usuario.get_full_name() or usuario.username
    if getattr(usuario, "entrenador", None) is not None:
        quien = usuario.entrenador.nombre
    falta = _sin_donde_enviar(inf)
    _avisar([u for u in destinatarios if u.pk != usuario.pk],
            f"Informe de {inf.jugador.nombre}: reunión hecha, listo para enviar",
            f"{quien} ya se ha reunido con {inf.jugador.nombre}. Envíalo a la familia desde Rendimiento → "
            f"Informes, en «Por enviar» (ahora o mañana a las 8:30).{falta}")


# --- Ciclo de cada jugador ------------------------------------------------------

def ultimo_validado(jugador):
    return (jugador.informes.filter(estado=Informe.Estado.VALIDADO, validado_en__isnull=False)
            .order_by("-validado_en").first())


def ciclo(jugador, hoy=None):
    """Dónde está el jugador en su ciclo trimestral:
    `{"estado": nuevo|primera|al_dia|pronto|vencido, "proxima": fecha, "desde": fecha}`.
    «nuevo»: aún no toca (menos de una semana desde el alta); «primera»: le toca
    su primer informe; el resto cuenta desde la validación del último."""
    hoy = hoy or timezone.localdate()
    ult = ultimo_validado(jugador)
    if ult is None:
        desde = jugador.fecha_alta
        proxima = (desde + timedelta(days=PRIMERA_TRAS_ALTA)) if desde else hoy
        return {"estado": "nuevo" if hoy < proxima else "primera", "proxima": proxima, "desde": desde}
    desde = timezone.localtime(ult.validado_en).date()
    dias = (hoy - desde).days
    estado = "al_dia" if dias < CICLO_PRONTO else "pronto" if dias < CICLO_VENCIDO else "vencido"
    return {"estado": estado, "proxima": desde + timedelta(days=CICLO_VENCIDO), "desde": desde}


def _usuarios(*q, **filtro):
    from django.contrib.auth import get_user_model

    return list(get_user_model().objects.filter(*q, is_active=True, **filtro).select_related("entrenador")
                .distinct().order_by("first_name", "username"))


def evaluadores_tenis_por_defecto():
    """Los entrenadores de tenis de Competición de tardes (el equipo y el
    coordinador): entre ellos reparte el coordinador."""
    from django.db.models import Q

    return _usuarios(Q(tardes__funcion=MiembroTardes.Funcion.TENIS) | Q(funciones__codigo=COORDINA_TARDES))


def coordinadores():
    return _usuarios(funciones__codigo=COORDINA_TARDES)


def preparadores():
    """Quien hace la física de Competición de tardes; sin él, todos los preparadores."""
    return _usuarios(tardes__funcion=MiembroTardes.Funcion.FISICO) or _usuarios(role="PREPARADOR")


def circuito_de(jugador):
    """«tardes» (escuela solo informes), «invitado» o «alto_rendimiento»."""
    from .models import circuito_de as _circuito

    return _circuito(jugador)


def evaluadores_fisico(circuito):
    """Entre quiénes se reparte la parte física (19/11/2026): en tardes, el
    equipo de física de tardes; en Alto rendimiento, quien tenga marcada
    «Evalúa física de Alto rendimiento». Sin nadie marcado, los preparadores."""
    if circuito == "tardes":
        return preparadores()
    if circuito == "invitado":
        return preparadores_invitados()
    return _usuarios(funciones__codigo=FISICO_AR) or _usuarios(role="PREPARADOR")


def _asignar(Modelo, jugadores, evaluador, por):
    """Da (o quita, con `evaluador=None`) esos jugadores a `evaluador`.
    Devuelve los nombres de los que le llegan nuevos."""
    nuevos = []
    for j in jugadores:
        if evaluador is None:
            Modelo.objects.filter(jugador=j).delete()
            continue
        a, creada = Modelo.objects.get_or_create(jugador=j, defaults={"evaluador": evaluador, "asignado_por": por})
        if not creada and a.evaluador_id != evaluador.pk:
            a.evaluador, a.asignado_por = evaluador, por
            a.save()
            creada = True
        if creada:
            nuevos.append(j.nombre)
    return nuevos


def _lista(nombres, maximo=40):
    return ", ".join(nombres[:maximo]) + (f" y {len(nombres) - maximo} más" if len(nombres) > maximo else "")


def asignar(jugadores, evaluador, por):
    """El coordinador da (o quita, con `evaluador=None`) los informes de tenis
    de esos jugadores a un entrenador, que recibe un aviso con los nuevos."""
    nuevos = _asignar(AsignacionInforme, jugadores, evaluador, por)
    if nuevos and evaluador.pk != por.pk:
        n = len(nuevos)
        _avisar([evaluador], f"Te han asignado {n} jugador{'es' if n != 1 else ''} para los informes",
                f"Te toca hacer el informe de tenis de: {', '.join(nuevos)}. Los tienes en Informes, "
                f"en «Asignados a mí».")
    return nuevos


def asignar_fisico(jugadores, evaluador, por):
    """Quien coordina la preparación física da (o quita) la parte física de
    esos jugadores a un preparador, que recibe un aviso con los nuevos."""
    # Con preparador, o sin asignar, deja de ser externo.
    FisicoExterno.objects.filter(jugador__in=jugadores).delete()
    nuevos = _asignar(AsignacionFisica, jugadores, evaluador, por)
    if nuevos and evaluador.pk != por.pk:
        n = len(nuevos)
        _avisar([evaluador], f"Te han asignado {n} jugador{'es' if n != 1 else ''} para la evaluación física",
                f"Te toca la parte física del informe de: {_lista(nuevos)}. Los tienes en Evaluaciones "
                f"físicas › Jugadores, en «Asignados a mí».")
    return nuevos


def externos():
    """Los jugadores (ids) que hacen la parte física por su cuenta."""
    return set(FisicoExterno.objects.values_list("jugador_id", flat=True))


def poner_externos(jugadores, por):
    """Quien coordina la preparación física marca que esos jugadores la hacen
    por separado (18/12/2026): se quedan sin preparador asignado y no salen
    como pendientes."""
    for j in jugadores:
        AsignacionFisica.objects.filter(jugador=j).delete()
        FisicoExterno.objects.get_or_create(jugador=j, defaults={"puesto_por": por})


# --- Invitados (01/12/2026) -----------------------------------------------------
# Dirección decide, cuando quiere, que se evalúe a un invitado: le asigna el
# entrenador que hace el tenis (cualquiera) y el preparador que hace la física.
# El informe lleva las dos partes, como el de tardes, y lo validan dirección y
# el head coach de ese entrenador. Sin ciclo de 90 días: si se le vuelve a
# evaluar, se abre un informe nuevo.

def jugadores_invitados(base=None):
    """Los jugadores que son invitados (con ficha de Invitado), activos o no."""
    from academy.models import Jugador

    qs = base if base is not None else Jugador.objects.all()
    return qs.filter(invitaciones__isnull=False).exclude(escuela__solo_informes=True).distinct()


def entrenadores_invitados():
    """A quién puede dar dirección el tenis de un invitado: cualquier
    entrenador o head coach en activo y quien evalúa el tenis de Competición
    de tardes (Alberto coordina sin ficha de entrenador activa)."""
    from django.db.models import Q

    return _usuarios(Q(entrenador__activo=True) | Q(coach__activo=True)
                     | Q(tardes__funcion=MiembroTardes.Funcion.TENIS) | Q(funciones__codigo=COORDINA_TARDES),
                     ~Q(role="PREPARADOR"))


def preparadores_invitados():
    """A quién puede dar dirección la física de un invitado: los preparadores
    y quien está en el equipo de física de tardes o de Alto rendimiento."""
    from django.db.models import Q

    return _usuarios(Q(role="PREPARADOR") | Q(tardes__funcion=MiembroTardes.Funcion.FISICO)
                     | Q(funciones__codigo=FISICO_AR))


def evaluador_invitado(jugador):
    """El entrenador (usuario) al que dirección ha dado el tenis del invitado."""
    a = AsignacionInforme.objects.filter(jugador=jugador).select_related("evaluador").first()
    return a.evaluador if a else None


def head_coaches_invitado(jugador):
    """Los head coaches del entrenador que evalúa al invitado: validan su
    informe con dirección y les llegan las respuestas de la familia. Si ese
    entrenador es él mismo head coach, también él."""
    from academy.scope import coaches_del_entrenador

    u = evaluador_invitado(jugador)
    if u is None:
        return []
    out = [u] if es_coach(u) else []
    out += [c for c in coaches_del_entrenador(getattr(u, "entrenador", None)) if c.is_active]
    vistos, unicos = set(), []
    for c in out:
        if c.pk not in vistos:
            vistos.add(c.pk)
            unicos.append(c)
    return unicos


def invitados_en_evaluacion():
    """Los invitados a los que dirección ha mandado evaluar (con entrenador o
    preparador asignado) o que ya tienen algún informe."""
    from django.db.models import Q

    return jugadores_invitados().filter(Q(asignacion_informe__isnull=False) | Q(asignacion_fisica__isnull=False)
                                        | Q(informes__isnull=False)).distinct()


def invitados_tenis_de(user):
    """Los invitados cuyo tenis puede hacer `user`: el entrenador asignado y,
    de todos los que se están evaluando, dirección."""
    if es_direccion(user):
        return invitados_en_evaluacion()
    return jugadores_invitados().filter(asignacion_informe__evaluador=user)


def invitados_fisica_de(user):
    """Los invitados cuya física puede hacer `user`: el preparador asignado y,
    de todos los que se están evaluando, dirección."""
    if es_direccion(user):
        return invitados_en_evaluacion()
    return jugadores_invitados().filter(asignacion_fisica__evaluador=user)


def invitados_que_valida(user):
    """Los invitados cuyos informes valida `user` como head coach: los que
    evalúa un entrenador de su bloque (o él mismo). Dirección, todos."""
    from django.db.models import Q

    if es_direccion(user):
        return jugadores_invitados()
    if not es_coach(user):
        return jugadores_invitados().none()
    ents = user.coach.entrenadores.all()
    return jugadores_invitados().filter(Q(asignacion_informe__evaluador__entrenador__in=ents)
                                        | Q(asignacion_informe__evaluador=user)).distinct()


def asignar_invitado(jugador, por, **partes):
    """Dirección da (o quita, con None) el tenis (`entrenador`) y/o la física
    (`preparador`) de un invitado. Al nuevo le llega un aviso. Solo cambia las
    partes que se pasan."""
    if "entrenador" in partes:
        u = partes["entrenador"]
        nuevos = _asignar(AsignacionInforme, [jugador], u, por)
        if nuevos and u.pk != por.pk:
            _avisar([u], f"Evaluación del invitado {jugador.nombre}",
                    f"Dirección te ha pedido la evaluación de tenis de {jugador.nombre}, que está con nosotros "
                    f"como invitado. Lo tienes en Rendimiento → Evaluaciones, en «Nueva evaluación».")
    if "preparador" in partes:
        u = partes["preparador"]
        nuevos = _asignar(AsignacionFisica, [jugador], u, por)
        if nuevos and u.pk != por.pk:
            _avisar([u], f"Evaluación física del invitado {jugador.nombre}",
                    f"Dirección te ha pedido la evaluación física de {jugador.nombre}, que está con nosotros "
                    f"como invitado. Lo tienes en Evaluaciones físicas › Jugadores, en «Asignados a mí».")
