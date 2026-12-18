"""Migración 19.0.1.34.0 de cda_claims.

Corrige la fecha de los reclamos creados de noche por usuarios sin zona
horaria (el usuario de servicio de la API): el default caía a UTC y quedaban
con la fecha del día siguiente. Se ajustan solo los casos en que `claim_date`
es igual a la fecha UTC de `create_date` y distinta de la fecha local argentina.
"""

import logging

_logger = logging.getLogger(__name__)

ZONA = "America/Argentina/Buenos_Aires"


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE cda_claim
           SET claim_date = (create_date AT TIME ZONE 'UTC' AT TIME ZONE %s)::date
         WHERE claim_date = (create_date AT TIME ZONE 'UTC' AT TIME ZONE 'UTC')::date
           AND claim_date <> (create_date AT TIME ZONE 'UTC' AT TIME ZONE %s)::date
        """,
        (ZONA, ZONA),
    )
    _logger.info(
        "cda_claims: %s reclamos con fecha corrida por UTC corregidos",
        cr.rowcount,
    )
