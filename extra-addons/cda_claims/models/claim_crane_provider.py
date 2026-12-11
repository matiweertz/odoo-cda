from odoo import fields, models


class CdaClaimCraneProvider(models.Model):
    """Prestador de gruas y remolques, con los datos contractuales.

    El cuadro 2-6 del AAU002 es un registro contractual (convenio, tramo de
    cobertura, orden de compra, estado de pago). Los servicios se siguen
    registrando en el reclamo, en el campo libre "Transportista", porque es lo
    que trae la planilla de campo.

    El informe agrupa por ese texto normalizado y completa cada fila con la
    ficha de este registro cuando el nombre coincide.
    """

    _name = "cda.claim.crane.provider"
    _description = "Prestador de gruas y remolques"
    _order = "name"

    name = fields.Char(string="Nombre del prestador", required=True, index=True)
    crane_type_id = fields.Many2one(
        "cda.claim.crane.type",
        string="Tipo de grua",
        ondelete="restrict",
    )
    tipo_servicio = fields.Char(
        string="Tipo de servicio",
        default="Gruas o Remolques para despeje de calzadas",
    )
    ruta = fields.Char(string="Ruta")
    tramo_desde = fields.Char(string="Tramo desde (km)")
    tramo_hasta = fields.Char(string="Tramo hasta (km)")
    convenio_desde = fields.Date(string="Convenio desde")
    convenio_hasta = fields.Date(string="Convenio hasta")
    fecha_contrato = fields.Date(string="Fecha de contrato")
    orden_compra = fields.Char(string="N de orden de compra")
    estado_pago = fields.Char(string="Estado de pago")
    active = fields.Boolean(default=True)

    _name_uniq = models.Constraint(
        "UNIQUE (name)",
        "Ya existe un prestador con ese nombre.",
    )

RELLENO_PRESTADOR = (
    "transportadora",
    "transportes",
    "transporte",
    "servicio",
    "servicios",
    "gruas",
    "grua",
    "s.a.",
    "sa",
    "srl",
)


def normalizar_prestador(nombre):
    """Normaliza el nombre de un prestador para poder agruparlo.

    Devuelve el nombre "lindo" para mostrar (Title Case, sin palabras de
    relleno) o la cadena vacia si no hay nombre.
    """
    if not nombre:
        return ""
    limpio = " ".join(str(nombre).replace(",", " ").split())
    if not limpio:
        return ""
    sin_acentos = (
        limpio.replace("á", "a").replace("é", "e").replace("í", "i")
        .replace("ó", "o").replace("ú", "u").replace("Á", "A")
        .replace("É", "E").replace("Í", "I").replace("Ó", "O")
        .replace("Ú", "U").replace("ü", "u")
    )
    palabras = [
        p for p in sin_acentos.split()
        if p.lower().strip(".") not in RELLENO_PRESTADOR
    ]
    if not palabras:
        palabras = sin_acentos.split()
    return " ".join(p.capitalize() if p.isupper() or p.islower() else p for p in palabras)
