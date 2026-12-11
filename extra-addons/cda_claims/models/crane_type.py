from odoo import fields, models


class CdaClaimCraneType(models.Model):
    _name = "cda.claim.crane.type"
    _description = "Tipo de grúa"
    _order = "sequence, id"

    name = fields.Char(string="Nombre", required=True)
    code = fields.Char(
        string="Código",
        index=True,
        copy=False,
        help="LIV para liviana (km recorridos), PES para pesada (horas "
        "trabajadas), PAR para particular. El formulario usa el código para "
        "mostrar los campos de cada tipo.",
    )
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
