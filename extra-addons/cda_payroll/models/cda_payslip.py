import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class CdaPayslip(models.Model):
    """Recibo de sueldo de un empleado en un período."""

    _name = "cda.payslip"
    _description = "Recibo de sueldo"
    _order = "period_year desc, period_month desc, id desc"
    _check_company_auto = True
    _rec_name = "display_name"

    display_name = fields.Char(compute="_compute_display_name", store=True)

    employee_id = fields.Many2one(
        "hr.employee",
        string="Empleado",
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        related="employee_id.company_id",
        store=True,
        index=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        string="Moneda",
        required=True,
        default=lambda self: self.env.company.currency_id,
    )

    period_month = fields.Integer(string="Mes", required=True, index=True)
    period_year = fields.Integer(string="Año", required=True, index=True)
    date = fields.Date(
        string="Fecha del recibo",
        index=True,
        help="La que figura en el recibo (normalmente, la fecha de pago).",
    )

    # Datos del encabezado
    cuil = fields.Char(string="CUIL", index=True)
    legajo = fields.Char(string="Legajo")
    categoria = fields.Char(string="Categoría")
    banco = fields.Char(string="Banco")
    fecha_ingreso = fields.Date(string="Fecha de ingreso")
    fecha_antiguedad = fields.Date(string="Fecha de antigüedad")

    # Importes
    bruto = fields.Monetary(string="Sueldo bruto", currency_field="currency_id")
    remunerativo = fields.Monetary(string="Remunerativo", currency_field="currency_id")
    no_remunerativo = fields.Monetary(string="No remunerativo", currency_field="currency_id")
    descuentos = fields.Monetary(string="Descuentos", currency_field="currency_id")
    neto = fields.Monetary(string="Sueldo neto", currency_field="currency_id")
    contribuciones = fields.Monetary(
        string="Contribuciones del empleador",
        currency_field="currency_id",
    )
    costo_total = fields.Monetary(string="Costo total del empleador", currency_field="currency_id")

    # Trazabilidad
    source = fields.Selection(
        [("manual", "Carga manual"), ("import", "Importado del PDF")],
        string="Origen",
        default="manual",
        required=True,
    )
    import_id = fields.Many2one(
        "cda.payslip.import",
        string="Importación",
        ondelete="set null",
        readonly=True,
    )
    attachment_id = fields.Many2one(
        "ir.attachment",
        string="PDF del recibo",
        ondelete="set null",
        readonly=True,
    )
    line_ids = fields.One2many(
        "cda.payslip.line",
        "payslip_id",
        string="Conceptos",
    )
    note = fields.Text(string="Nota")

    @api.depends("employee_id", "period_month", "period_year")
    def _compute_display_name(self):
        for recibo in self:
            nombre = recibo.employee_id.name or ""
            periodo = (
                f"{recibo.period_month:02d}/{recibo.period_year}"
                if recibo.period_month and recibo.period_year
                else ""
            )
            recibo.display_name = f"{nombre} · {periodo}".strip(" ·")

    def action_abrir_pdf(self):
        self.ensure_one()
        if not self.attachment_id:
            return False
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self.attachment_id.id}?download=true",
            "target": "self",
        }


class CdaPayslipLine(models.Model):
    """Concepto del recibo: haber, descuento o contribución."""

    _name = "cda.payslip.line"
    _description = "Concepto del recibo"
    _order = "kind, sequence, id"

    payslip_id = fields.Many2one(
        "cda.payslip",
        string="Recibo",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="Orden", default=10)
    kind = fields.Selection(
        [
            ("haber", "Haber"),
            ("no_remunerativo", "No remunerativo"),
            ("descuento", "Descuento"),
            ("contribucion", "Contribución"),
        ],
        string="Tipo",
        default="haber",
        required=True,
    )
    concept = fields.Char(string="Concepto", required=True)
    quantity = fields.Float(string="Cantidad", digits=(12, 2))
    unit_value = fields.Monetary(string="Valor unitario", currency_field="currency_id")
    amount = fields.Monetary(string="Importe", currency_field="currency_id")
    rate = fields.Char(string="Alícuota")
    base = fields.Monetary(string="Base de cálculo", currency_field="currency_id")
    currency_id = fields.Many2one(
        "res.currency",
        string="Moneda",
        related="payslip_id.currency_id",
        store=True,
    )
