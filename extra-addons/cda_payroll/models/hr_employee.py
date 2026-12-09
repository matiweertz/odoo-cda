from odoo import api, fields, models


class HrEmployee(models.Model):
    """Legajo: recibos y licencias dentro de la ficha del empleado."""

    _inherit = "hr.employee"

    payslip_ids = fields.One2many(
        "cda.payslip",
        "employee_id",
        string="Recibos de sueldo",
    )
    payslip_count = fields.Integer(
        string="Recibos cargados",
        compute="_compute_payslip_summary",
    )
    payslip_net_year = fields.Monetary(
        string="Neto del año",
        compute="_compute_payslip_summary",
        currency_field="currency_id",
    )
    payslip_last_period = fields.Char(
        string="Último recibo",
        compute="_compute_payslip_summary",
    )

    leave_taken_days = fields.Float(
        string="Días de licencia tomados (año)",
        compute="_compute_leave_summary",
    )
    leave_available_days = fields.Float(
        string="Días de licencia disponibles",
        compute="_compute_leave_summary",
        help="Asignado menos tomado, sumando las asignaciones validadas.",
    )
    leave_pending_count = fields.Integer(
        string="Licencias pendientes",
        compute="_compute_leave_summary",
    )
    cda_leave_ids = fields.One2many(
        "hr.leave",
        compute="_compute_cda_leaves",
        string="Licencias",
        help="Las últimas 40 licencias del empleado, la más nueva primero.",
    )

    def _compute_cda_leaves(self):
        Leave = self.env["hr.leave"].sudo()
        for empleado in self:
            empleado.cda_leave_ids = Leave.search(
                [("employee_id", "=", empleado.id)],
                order="date_from desc",
                limit=40,
            )

    def _compute_payslip_summary(self):
        hoy = fields.Date.context_today(self)
        for empleado in self:
            recibos = empleado.payslip_ids
            del_anio = recibos.filtered(lambda r: r.period_year == hoy.year)
            empleado.payslip_count = len(recibos)
            empleado.payslip_net_year = sum(del_anio.mapped("neto"))
            ultimo = recibos[:1]
            empleado.payslip_last_period = (
                f"{ultimo.period_month:02d}/{ultimo.period_year}" if ultimo else ""
            )

    def _compute_leave_summary(self):
        hoy = fields.Date.context_today(self)
        inicio = fields.Date.start_of(hoy, "year")
        fin = fields.Date.end_of(hoy, "year")

        Leave = self.env["hr.leave"].sudo()
        Allocation = self.env["hr.leave.allocation"].sudo()

        # El saldo que interesa es el de vacaciones; las licencias por
        # enfermedad o sin goce no descuentan de ese cupo.
        vacaciones = self.env.ref(
            "cda_payroll.leave_type_vacaciones", raise_if_not_found=False
        )

        for empleado in self:
            tomadas = Leave.search(
                [
                    ("employee_id", "=", empleado.id),
                    ("state", "=", "validate"),
                    ("date_from", ">=", inicio),
                    ("date_from", "<=", fin),
                ]
            )
            asignadas = Allocation.search(
                [("employee_id", "=", empleado.id), ("state", "=", "validate")]
            )
            if vacaciones:
                tomadas = tomadas.filtered(
                    lambda l, v=vacaciones: l.holiday_status_id == v
                )
                asignadas = asignadas.filtered(
                    lambda a, v=vacaciones: a.holiday_status_id == v
                )
            empleado.leave_taken_days = sum(tomadas.mapped("number_of_days"))
            empleado.leave_available_days = max(
                0.0, sum(asignadas.mapped("number_of_days")) - empleado.leave_taken_days
            )
            empleado.leave_pending_count = Leave.search_count(
                [
                    ("employee_id", "=", empleado.id),
                    ("state", "in", ("confirm", "validate1")),
                ]
            )

    def action_abrir_recibos(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": f"Recibos de {self.name}",
            "res_model": "cda.payslip",
            "view_mode": "list,form",
            "domain": [("employee_id", "=", self.id)],
            "context": {"default_employee_id": self.id},
        }

    def action_abrir_licencias(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": f"Licencias de {self.name}",
            "res_model": "hr.leave",
            "view_mode": "list,form",
            "domain": [("employee_id", "=", self.id)],
            "context": {"default_employee_id": self.id},
        }
