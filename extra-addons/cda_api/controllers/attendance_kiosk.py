from odoo import http
from odoo.http import request

from odoo.addons.cda_attendance.models.attendance_api import AttendanceApiError

API = "/api/v1/attendance"
SESION_HEADER = "X-Session-Token"


def _error(exc: AttendanceApiError):
    return request.make_json_response(
        {"detail": exc.detail, "code": exc.code}, status=exc.status
    )


def _api():
    return request.env["cda.attendance.api"]


def _device():
    """Terminal dueña del token de sesión, o error 401."""
    return _api()._device_por_sesion(request.httprequest.headers.get(SESION_HEADER))


class CdaAttendanceKiosk(http.Controller):
    """Endpoints de la tablet.

    La terminal no usa usuario de Odoo: se identifica con su token y abre sesión
    con el PIN. Todo lo que decide está en `cda.attendance.api`.
    """

    @http.route(
        f"{API}/session",
        type="json2",
        auth="public",
        methods=["POST"],
    )
    def session(self, **payload):
        """Abre la sesión del operador.

        La terminal se identifica por su código (`device_code`, el que está en
        la ficha de la terminal) y el operador pone el PIN. `device_token` se
        sigue aceptando para las terminales que ya lo tienen.
        """
        try:
            result = _api().abrir_sesion(
                token=payload.get("device_token"),
                pin=payload.get("pin"),
                codigo=payload.get("device_code"),
            )
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/session",
        type="http",
        auth="public",
        methods=["DELETE"],
        csrf=False,
    )
    def session_close(self, **params):
        try:
            device = _device()
            result = _api().cerrar_sesion(device)
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/lookup",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def lookup(self, dni=None, **params):
        """Empleado + vectores para comparar en la tablet."""
        try:
            _device()
            result = _api().buscar(dni)
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/mark",
        type="json2",
        auth="public",
        methods=["POST"],
    )
    def mark(self, **payload):
        """Registra la marcación y devuelve el código de resultado."""
        try:
            device = _device()
            result = _api().marcar(device, payload)
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/enroll",
        type="json2",
        auth="public",
        methods=["POST"],
        csrf=False,
    )
    def enroll(self, **payload):
        """Enrola al empleado desde la tablet, con la sesión del operador.

        Se usa cuando el DNI no tiene fotos: la tablet las saca en el momento y
        las manda con su vector ya calculado.
        """
        try:
            _device()
            result = _api().enrolar(
                payload.get("employee_id"),
                payload.get("faces"),
                reemplazar=False,
            )
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/faces/sync",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def faces_sync(self, since=None, **params):
        try:
            device = _device()
            result = _api().sincronizar(device, since)
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/day",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def day(self, **params):
        """Marcaciones del día para la pantalla de asistencias del kiosco."""
        try:
            device = _device()
            result = _api().dia_kiosk(device)
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/health",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def health(self, **params):
        try:
            device = _device()
            result = _api().estado(device)
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)
