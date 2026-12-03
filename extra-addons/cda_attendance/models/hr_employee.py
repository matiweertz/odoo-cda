from datetime import timedelta

import pytz

from odoo import api, fields, models

ZONA_POR_DEFECTO = "America/Argentina/Buenos_Aires"


class HrEmployee(models.Model):
    """Solapas de asistencia y rostro en la ficha del empleado."""

    _inherit = "hr.employee"

    face_ids = fields.One2many(
        "cda.employee.face",
        "employee_id",
        string="Fotos de referencia",
    )
    cda_front_ids = fields.Many2many(
        "cda.work.front",
        "cda_work_front_employee_rel",
        "employee_id",
        "front_id",
        string="Cuadrillas",
        readonly=True,
    )
    face_recompute = fields.Boolean(
        string="Re-enrolar",
        help="Marca las fotos para que la terminal vuelva a calcular el vector.",
    )
    face_state = fields.Selection(
        [
            ("sin_fotos", "Sin fotos"),
            ("sin_vector", "Sin vector"),
            ("listo", "Listo para marcar"),
            ("re_enrolar", "Re-enrolar"),
        ],
        string="Estado del rostro",
        compute="_compute_face_state",
    )
    face_model_version = fields.Char(
        string="Versión del modelo",
        compute="_compute_face_state",
    )

    attendance_recent_ids = fields.One2many(
        "hr.attendance",
        compute="_compute_attendance_recent",
        string="Últimas marcaciones",
        help="Las últimas 40 marcaciones del empleado, la más nueva primero.",
    )
    attendance_today_ids = fields.One2many(
        "hr.attendance",
        compute="_compute_attendance_today",
        string="Marcaciones de hoy",
    )
    attendance_today = fields.Char(
        string="Hoy",
        compute="_compute_attendance_today",
        help="Primera entrada y última salida del día.",
    )
    hours_today = fields.Float(
        string="Horas hoy",
        compute="_compute_hours",
        digits=(5, 2),
    )
    hours_week = fields.Float(
        string="Horas semana",
        compute="_compute_hours",
        digits=(6, 2),
    )
    hours_month = fields.Float(
        string="Horas mes",
        compute="_compute_hours",
        digits=(6, 2),
    )

    # --------------------------------------------------------------- rostro
    @api.depends("face_ids.vector", "face_ids.active", "face_recompute")
    def _compute_face_state(self):
        for empleado in self:
            activas = empleado.face_ids.filtered("active")
            con_vector = activas.filtered(lambda f: f.vector)

            if empleado.face_recompute:
                estado = "re_enrolar"
            elif not activas:
                estado = "sin_fotos"
            elif not con_vector:
                estado = "sin_vector"
            else:
                estado = "listo"

            empleado.face_state = estado
            empleado.face_model_version = con_vector[:1].model_version or False

    def action_invalidar_vectores(self):
        """Deja las fotos pero borra los vectores: la terminal debe re-enrolar."""
        for empleado in self:
            empleado.face_ids.write({"vector": False})
            empleado.face_recompute = True

    # ----------------------------------------------------------- asistencia
    def _zona(self):
        return pytz.timezone(self.env.user.tz or ZONA_POR_DEFECTO)

    def _a_local(self, valor):
        """Datetime UTC naive de Odoo → hora del usuario."""
        if not valor:
            return None
        return pytz.utc.localize(valor).astimezone(self._zona())

    def _rango_dia(self):
        """Inicio y fin del día del usuario, en UTC naive (como Odoo)."""
        zona = self._zona()
        ahora = pytz.utc.localize(fields.Datetime.now()).astimezone(zona)
        inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
        fin = inicio + timedelta(days=1)
        return (
            inicio.astimezone(pytz.utc).replace(tzinfo=None),
            fin.astimezone(pytz.utc).replace(tzinfo=None),
        )

    def _horas_entre(self, desde, hasta):
        """Horas trabajadas en el rango, contando la marcación abierta."""
        self.ensure_one()
        total = 0.0
        for marcacion in self.attendance_ids:
            if not marcacion.check_in or marcacion.check_in < desde:
                continue
            if marcacion.check_in >= hasta:
                continue
            fin = marcacion.check_out or fields.Datetime.now()
            fin = min(fin, hasta)
            if fin > marcacion.check_in:
                total += (fin - marcacion.check_in).total_seconds() / 3600
        return round(total, 2)

    @api.depends(
        "attendance_ids.check_in",
        "attendance_ids.check_out",
    )
    def _compute_attendance_recent(self):
        for empleado in self:
            empleado.attendance_recent_ids = self.env["hr.attendance"].search(
                [("employee_id", "=", empleado.id)],
                order="check_in desc",
                limit=40,
            )

    def _compute_attendance_today(self):
        hoy_inicio, hoy_fin = self._rango_dia()
        for empleado in self:
            del_dia = empleado.attendance_ids.filtered(
                lambda m: m.check_in and hoy_inicio <= m.check_in < hoy_fin
            ).sorted("check_in")

            empleado.attendance_today_ids = del_dia

            if not del_dia:
                empleado.attendance_today = "Sin marcaciones"
                continue

            entrada = empleado._a_local(del_dia[0].check_in)
            salidas = del_dia.filtered("check_out")
            salida = empleado._a_local(salidas[-1].check_out) if salidas else False
            formato = "%H:%M"
            texto = entrada.strftime(formato)
            texto += " → " + (salida.strftime(formato) if salida else "abierta")
            empleado.attendance_today = texto

    @api.depends(
        "attendance_ids.check_in",
        "attendance_ids.check_out",
    )
    def _compute_hours(self):
        hoy_inicio, hoy_fin = self._rango_dia()
        semana_inicio = hoy_inicio - timedelta(days=hoy_inicio.weekday())
        mes_inicio = hoy_inicio.replace(day=1)

        for empleado in self:
            empleado.hours_today = empleado._horas_entre(hoy_inicio, hoy_fin)
            empleado.hours_week = empleado._horas_entre(semana_inicio, hoy_fin)
            empleado.hours_month = empleado._horas_entre(mes_inicio, hoy_fin)

    def action_open_attendance(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": f"Marcaciones de {self.name}",
            "res_model": "hr.attendance",
            "view_mode": "list,form",
            "domain": [("employee_id", "=", self.id)],
            "context": {"default_employee_id": self.id},
        }
