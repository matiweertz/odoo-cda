"""Migración 19.0.1.32.0 de cda_claims.

Los menús de los informes AAU001 y AAU002 salieron del XML, pero los registros
que ya se habían creado en la base quedan: Odoo no borra un menú solo porque
dejó de estar declarado. Acá se eliminan para que no se sigan viendo.
"""

import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

MENUS = ("menu_cda_claim_gen_aau", "menu_cda_claim_gen_aau002")


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    borrados = 0
    for xmlid in MENUS:
        menu = env.ref("cda_claims.%s" % xmlid, raise_if_not_found=False)
        if menu:
            menu.unlink()
            borrados += 1

    _logger.info("cda_claims: %s menús de informes AAU eliminados", borrados)
