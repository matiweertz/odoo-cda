import logging
from datetime import timedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

HORAS_JORNADA = 8.0
GRACIA_MINUTOS = 15


class HrAttendance(models.Model):
    """Marcación con su contexto: cómo se validó y desde dónde."""

    _inherit = "hr.attendance"

    method = fields.Selection(
        [
            ("face", "Reconocimiento facial"),
            ("dni", "DNI"),
            ("pin", "PIN"),
            ("manual", "Manual"),
        ],
        string="Método",
        default="face",
        required=True,
        index=True,
    )
    score = fields.Float(
        string="Distancia",
        digits=(4, 3),
        help="Distancia euclidiana mínima contra las fotos de referencia.",
    )
    device_id = fields.Many2one(
        "cda.attendance.device",
        string="Terminal",
        ondelete="set null",
        index=True,
    )
    front_id = fields.Many2one(
        "cda.work.front",
        string="Cuadrilla",
        ondelete="set null",
        index=True,
    )
    out_of_front = fields.Boolean(
        string="Fuera de cuadrilla",
        help="El empleado marcó en un frente que no es el suyo.",
    )
    auto_closed = fields.Boolean(
        string="Cierre automático",
        help="La jornada la cerró el cron, no una marcación real.",
    )
    auto_close_reason = fields.Char(string="Motivo del cierre")
    face_id = fields.Many2one(
        "cda.employee.face",
        string="Foto usada",
        ondelete="set null",
    )

    # ------------------------------------------------------------- cierre
    @api.model
    def _cda_cerrar_jornadas(self):
        """Cierre nocturno de las jornadas que quedaron sin salida.

        Corre una vez por día. A cada marcación abierta se le pone como salida
        `check_in + jornada` (8 h por defecto): quien entró a las 9 sale a las
        17. Si esa hora todavía no llegó —alguien que entró hace un rato— se
        cierra con lo trabajado hasta ahora, para no dejar una salida en el
        futuro.

        La jornada se puede cambiar en Ajustes → Técnico → Parámetros del
        sistema: `cda_attendance.auto_close_hours`.
        """
        horas = float(
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("cda_attendance.auto_close_hours", HORAS_JORNADA)
        )
        ahora = fields.Datetime.now()

        abiertas = self.search(
            [("check_out", "=", False), ("check_in", "<", ahora)],
            limit=500,
        )

        cerradas = 0
        for marcacion in abiertas:
            cierre = marcacion.check_in + timedelta(hours=horas)
            recortada = cierre > ahora
            if recortada:
                cierre = ahora

            marcacion.write(
                {
                    "check_out": cierre,
                    "auto_closed": True,
                    "auto_close_reason": (
                        f"Sin salida: cerrada a las {horas:g} h de jornada"
                        if not recortada
                        else f"Sin salida: cerrada con lo trabajado (no llegó a {horas:g} h)"
                    ),
                }
            )
            cerradas += 1

        if cerradas:
            _logger.info("Asistencias: %s jornadas cerradas automáticamente", cerradas)
        return cerradas
