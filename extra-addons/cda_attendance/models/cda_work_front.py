from odoo import fields, models


class CdaWorkFront(models.Model):
    """Cuadrilla o frente de trabajo.

    El código es corto y se comparte con el jefe de cuadrilla: la tablet queda
    fija en ese frente hasta que se cierra la jornada.
    """

    _name = "cda.work.front"
    _description = "Frente de trabajo"
    _order = "name"

    _code_uniq = models.Constraint(
        "UNIQUE (code)",
        "Ya existe una cuadrilla con ese código.",
    )

    name = fields.Char(string="Nombre", required=True)
    code = fields.Char(
        string="Código",
        required=True,
        index=True,
        help="Código corto que se comparte con el jefe de cuadrilla: CV-204.",
    )
    vehicle = fields.Char(string="Vehículo")
    destination = fields.Char(string="Destino")
    employee_ids = fields.Many2many(
        "hr.employee",
        "cda_work_front_employee_rel",
        "front_id",
        "employee_id",
        string="Integrantes",
    )
    device_ids = fields.One2many(
        "cda.attendance.device",
        "front_id",
        string="Terminales",
    )
    active = fields.Boolean(string="Activa", default=True)
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        default=lambda self: self.env.company,
        required=True,
        index=True,
    )

    employee_count = fields.Integer(
        string="Cantidad de integrantes",
        compute="_compute_employee_count",
    )

    def _compute_employee_count(self):
        for front in self:
            front.employee_count = len(front.employee_ids)
