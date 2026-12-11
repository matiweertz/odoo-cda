from odoo import api, fields, models


class CdaClaimSla(models.Model):
    """Tiempo maximo de respuesta comprometido para cada medio de entrada.

    El instructivo AAU001 calcula el "cumplimiento" comparando el tiempo de
    respuesta de cada contacto contra el plazo del pliego. Ese plazo no existe
    en la base: se deja como configuracion para que lo cargue el negocio.

    Mientras un medio no tenga SLA (o lo tenga en cero) el informe muestra el
    cuadro con la leyenda "sin datos suficientes": no se asume ningun valor.
    """

    _name = "cda.claim.sla"
    _description = "Plazo de respuesta por medio de entrada"
    _order = "entry_code_id"

    _entry_code_uniq = models.Constraint(
        "UNIQUE (entry_code_id)",
        "Ya hay un plazo cargado para ese medio de entrada.",
    )

    name = fields.Char(compute="_compute_name", store=True)
    entry_code_id = fields.Many2one(
        "cda.claim.entry.code",
        string="Medio de entrada",
        required=True,
        ondelete="cascade",
        index=True,
    )
    horas = fields.Float(
        string="Horas comprometidas",
        digits=(16, 2),
        help="Tiempo maximo de respuesta que exige el pliego para este medio. "
        "Un contacto cumple cuando la primera respuesta llega dentro de este "
        "plazo.",
    )
    active = fields.Boolean(default=True)

    @api.depends("entry_code_id", "horas")
    def _compute_name(self):
        for sla in self:
            medio = sla.entry_code_id.display_name or ""
            sla.name = f"{medio} - {sla.horas:g} h" if medio else "Plazo"
