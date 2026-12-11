"""Migración 19.0.1.26.0 de cda_claims.

Los tipos de grúa van con noupdate="1", así que agregar el código en el XML no
toca los registros que ya existen. Acá se completa LIV / PES para que el
formulario sepa cuándo mostrar "Km recorridos" y cuándo "Horas trabajadas".
El tipo Particular lo crea el XML en esta misma actualización.
"""

import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

CODIGOS = {
    "Liviana": "LIV",
    "Pesada": "PES",
    "Particular": "PAR",
}


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    CraneType = env["cda.claim.crane.type"]

    for nombre, codigo in CODIGOS.items():
        tipo = CraneType.search([("name", "=", nombre)], limit=1)
        if not tipo:
            tipo = CraneType.search([("name", "ilike", nombre)], limit=1)
        if tipo and not tipo.code:
            tipo.write({"code": codigo})
            _logger.info(
                "cda_claims: tipo de grúa '%s' con código %s", nombre, codigo
            )
