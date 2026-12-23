from django.http.request import HttpRequest

from .registro import agrupar

SOLO_LEEN = {"GET", "HEAD", "OPTIONS"}


class AsistenciaMiddleware:
    """Lo que una petición cambie de días pasados se lleva al registro de una
    vez, cuando ha terminado, con el nombre de quien la hizo (la API pone al
    usuario en la petición al comprobar su clave)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        if request.method in SOLO_LEEN:
            return self.get_response(request)
        with agrupar(lambda: getattr(request, "user", None)):
            return self.get_response(request)
