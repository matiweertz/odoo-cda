from odoo import http
from odoo.http import request

from odoo.addons.cda_api.controllers.auth import api_user

from ..models.attendance_api import AttendanceApiError

API = "/api/v1/attendance"


def _error(exc: AttendanceApiError):
    return request.make_json_response(
        {"detail": exc.detail, "code": exc.code}, status=exc.status
    )


class CdaAttendanceBackoffice(http.Controller):
    """Endpoints para la web de gestión (Bearer de cda_api)."""

    @http.route(
        f"{API}/enroll/<int:employee_id>",
        type="json2",
        auth="public",
        methods=["POST"],
    )
    def enroll(self, employee_id, **payload):
        """Carga las fotos y vectores calculados en el navegador."""
        api_user()
        try:
            result = request.env["cda.attendance.api"].enrolar(
                employee_id, payload.get("faces")
            )
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)

    @http.route(
        f"{API}/report",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
    )
    def report(self, **params):
        """Marcaciones del rango, para reportes del backoffice.

        La ruta es `/report` y no `/day` a propósito: `/day` es del kiosco y
        comparte path, y Odoo se queda con una sola de las dos.
        """
        api_user()
        try:
            result = request.env["cda.attendance.api"].dia(
                params.get("from"), params.get("to")
            )
        except AttendanceApiError as exc:
            return _error(exc)
        return request.make_json_response(result)
