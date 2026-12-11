"""Migración 19.0.1.27.0 de cda_claims.

La planilla del siniestro dejó de tener "Vehículo 1" en campos sueltos del
reclamo: ahora todos los vehículos son líneas de sin_vehiculo_ids, cada una con
su conductor y sus acompañantes. Acá se copia lo que había en los campos
viejos a la primera línea, para no perder los datos ya cargados.
"""

import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

CAMPOS = (
    ("sin_dominio", "dominio"),
    ("sin_marca_modelo", "marca_modelo"),
    ("sin_color", "color"),
    ("sin_vehiculo_tipo", "tipo"),
    ("sin_conductor_nombre", "nombre_conductor"),
    ("sin_conductor_domicilio", "domicilio"),
    ("sin_conductor_telefono", "telefono"),
    ("sin_titular", "titular"),
    ("sin_aseguradora", "aseguradora"),
    ("sin_poliza", "poliza"),
    ("sin_transportista", "transportista"),
    ("sin_carga", "carga"),
    ("sin_carga_peligrosa", "carga_peligrosa"),
)


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    dominio = [
        "|",
        "|",
        "|",
        "|",
        "|",
        ("sin_dominio", "!=", False),
        ("sin_marca_modelo", "!=", False),
        ("sin_conductor_nombre", "!=", False),
        ("sin_titular", "!=", False),
        ("sin_aseguradora", "!=", False),
        ("sin_poliza", "!=", False),
    ]
    claims = env["cda.claim"].search(dominio)
    Vehiculo = env["cda.claim.siniestro.vehiculo"]

    creados = 0
    for claim in claims:
        if claim.sin_vehiculo_ids:
            continue
        vals = {"claim_id": claim.id, "numero": 1}
        for origen, destino in CAMPOS:
            if claim[origen]:
                vals[destino] = claim[origen]
        Vehiculo.create(vals)
        creados += 1

    if creados:
        _logger.info(
            "cda_claims: %s reclamos con vehículo 1 migrados a la lista de "
            "vehículos",
            creados,
        )
