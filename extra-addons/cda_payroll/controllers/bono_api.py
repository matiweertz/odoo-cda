import base64
import json
import logging

from odoo import http
from odoo.http import request
from werkzeug.exceptions import Unauthorized

from odoo.addons.cda_api.controllers.auth import api_user

_logger = logging.getLogger(__name__)

API = "/api/v1/bono"


class BonoApiError(Exception):
    """Error que se devuelve como JSON con su código HTTP."""

    def __init__(self, status, code, detail, extra=None):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.extra = extra or {}


def _json(datos, status=200):
    return request.make_json_response(datos, status=status)


def _error(status, code, detail, extra=None):
    cuerpo = {"detail": detail, "code": code}
    cuerpo.update(extra or {})
    return _json(cuerpo, status=status)


def _autenticar():
    """Valida el Bearer del sitio.

    El navegador nunca habla con Odoo: el front llama con su API key, así que
    estas rutas son auth="public" y la validación es la misma de cda_api.
    """
    try:
        api_user()
    except Unauthorized as error:
        raise BonoApiError(401, "sin_autorizacion", str(error.description)) from error


def _cuerpo():
    crudo = request.httprequest.get_data(cache=True) or b"{}"
    try:
        datos = json.loads(crudo)
    except (TypeError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _cabecera(nombre):
    return (request.httprequest.headers.get(nombre) or "").strip()


def _ip():
    """IP del empleado, no la del front.

    El sitio pasa la IP real en X-Client-IP; si no viene, se usa el primer
    salto de X-Forwarded-For y, como último recurso, la conexión.
    """
    return (
        _cabecera("X-Client-IP")
        or _cabecera("X-Forwarded-For").split(",")[0].strip()
        or request.httprequest.remote_addr
        or ""
    )[:64]


def _navegador():
    return (_cabecera("X-Client-UA") or _cabecera("User-Agent") or "")[:200]


def _bono(token):
    """Busca el bono del link, sin permisos de empleado de por medio."""
    if not token or len(token) > 120:
        raise BonoApiError(404, "no_encontrado", "El link no es válido.")
    bono = (
        request.env["cda.payslip"]
        .sudo()
        .search([("token", "=", token)], limit=1)
    )
    if not bono:
        raise BonoApiError(404, "no_encontrado", "El link no es válido o venció.")
    if bono.token_expira and bono.token_expira < _ahora():
        raise BonoApiError(
            410,
            "vencido",
            "El link venció. Pedile a RRHH que te lo envíen de nuevo.",
        )
    return bono


def _ahora():
    from odoo import fields

    return fields.Datetime.now()


def _ticket_recibido():
    """El ticket viaja en el header para el PDF y en el cuerpo para firmar."""
    return _cabecera("X-Bono-Ticket") or (
        request.httprequest.args.get("ticket") or ""
    ).strip()


def _exigir_ticket(bono, ticket=None):
    if not bono._ticket_valido(_ticket_recibido() if ticket is None else ticket):
        raise BonoApiError(
            401,
            "sesion",
            "La sesión venció. Volvé a ingresar los últimos 4 dígitos de tu DNI.",
        )


class CdaBonoApi(http.Controller):
    # ------------------------------------------------------------------ estado
    @http.route(
        f"{API}/<string:token>",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def estado(self, token, **params):
        try:
            _autenticar()
            bono = _bono(token)
            return _json(bono._estado_portal())
        except BonoApiError as error:
            return _error(error.status, error.code, error.detail, error.extra)

    # -------------------------------------------------------------- verificar
    @http.route(
        f"{API}/<string:token>/verificar",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
    )
    def verificar(self, token, **params):
        try:
            _autenticar()
            bono = _bono(token)
            cuerpo = _cuerpo()
            resultado = bono._verificar_dni(cuerpo.get("dni"))
            if resultado.get("error") == "bloqueado":
                return _error(
                    429,
                    "bloqueado",
                    "Demasiados intentos. Probá de nuevo más tarde.",
                    {"reintentar_en": resultado["reintentar_en"]},
                )
            if resultado.get("error") == "dni":
                restantes = resultado.get("intentos_restantes", 0)
                return _error(
                    401,
                    "dni",
                    "El DNI no coincide."
                    if restantes
                    else "El link quedó bloqueado por intentos fallidos.",
                    {"intentos_restantes": restantes},
                )
            if resultado.get("error") == "sin_dni":
                return _error(
                    409,
                    "sin_dni",
                    "El legajo no tiene el DNI cargado. Avisá a RRHH.",
                )
            bono._registrar_acceso(_ip(), _navegador())
            return _json(
                {
                    "ticket": resultado["ticket"],
                    "minutos": resultado["minutos"],
                    "bono": bono._estado_portal(),
                }
            )
        except BonoApiError as error:
            return _error(error.status, error.code, error.detail, error.extra)

    # --------------------------------------------------------------------- pdf
    @http.route(
        f"{API}/<string:token>/pdf",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def pdf(self, token, **params):
        try:
            _autenticar()
            bono = _bono(token)
            _exigir_ticket(bono)

            tipo = (params.get("tipo") or "original").strip().lower()
            if tipo == "firmado":
                adjunto = bono.pdf_firmado_id
                if not adjunto:
                    return _error(
                        404,
                        "sin_firmado",
                        "Este bono todavía no tiene el PDF firmado.",
                    )
            else:
                adjunto = bono.attachment_id
                if not adjunto:
                    return _error(404, "sin_pdf", "El bono no tiene el PDF original.")

            datos = adjunto.datas
            contenido = base64.b64decode(datos or b"")
            nombre = adjunto.name or "bono.pdf"
            return request.make_response(
                contenido,
                headers=[
                    ("Content-Type", "application/pdf"),
                    ("Content-Length", str(len(contenido))),
                    ("Content-Disposition", f'inline; filename="{nombre}"'),
                    ("Cache-Control", "no-store"),
                ],
            )
        except BonoApiError as error:
            return _error(error.status, error.code, error.detail, error.extra)

    # ------------------------------------------------------------------ firmar
    @http.route(
        f"{API}/<string:token>/firmar",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
    )
    def firmar(self, token, **params):
        try:
            _autenticar()
            bono = _bono(token)
            cuerpo = _cuerpo()
            _exigir_ticket(bono, (cuerpo.get("ticket") or "").strip())

            resultado = bono._firmar(
                firma=cuerpo.get("firma"),
                modo=(cuerpo.get("modo") or "conforme").strip().lower(),
                nota=cuerpo.get("nota"),
                ip=_ip(),
                navegador=_navegador(),
            )

            if resultado.get("error") == "firmado":
                return _error(
                    409,
                    "firmado",
                    "Este bono ya está firmado.",
                    {"bono": bono._estado_portal()},
                )
            if resultado.get("error") == "vencido":
                return _error(410, "vencido", "El link venció.")
            if resultado.get("error") == "firma":
                return _error(
                    400,
                    "firma",
                    "No se recibió la firma. Probá de nuevo dibujándola en el recuadro.",
                )
            if resultado.get("error") == "nota":
                return _error(
                    400,
                    "nota",
                    "Contá el motivo del reclamo (al menos 10 caracteres).",
                )
            if resultado.get("error") == "sin_pdf":
                return _error(
                    409,
                    "sin_pdf",
                    "El bono no tiene el PDF original. Avisá a RRHH.",
                )

            return _json(
                {
                    "ok": True,
                    "estado": resultado["estado"],
                    "pdf_firmado": resultado["pdf_firmado"],
                    "bono": bono._estado_portal(),
                },
                status=201,
            )
        except BonoApiError as error:
            return _error(error.status, error.code, error.detail, error.extra)
