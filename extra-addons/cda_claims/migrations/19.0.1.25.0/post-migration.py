"""Deja sin asignar los reclamos que quedaron a nombre del usuario de servicio.

Hasta 19.0.1.24.0, `default_get` autoasignaba `user_id` al usuario que creaba el
reclamo. Como las altas por API y por chatbot corren como el usuario de servicio
(`cda_api.service_user_id`), cientos de reclamos quedaron a su nombre. Con la
regla nueva de "solo lo asignado" eso significa que ningún operador los ve, y en
la ficha aparece un responsable que no corresponde.

Los pasamos a "sin asignar" para que el supervisor los reparta. Es reversible:
solo toca `user_id` de las filas apuntadas a ese usuario.
"""

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute(
        "SELECT value FROM ir_config_parameter WHERE key = %s",
        ("cda_api.service_user_id",),
    )
    row = cr.fetchone()
    if not row or not row[0]:
        _logger.info("cda_claims: sin usuario de servicio configurado, no hay nada que desasignar")
        return

    try:
        service_uid = int(row[0])
    except (TypeError, ValueError):
        _logger.warning("cda_claims: cda_api.service_user_id inválido (%r)", row[0])
        return

    cr.execute("UPDATE cda_claim SET user_id = NULL WHERE user_id = %s", (service_uid,))
    _logger.info(
        "cda_claims: %s reclamos del usuario de servicio (%s) quedaron sin asignar",
        cr.rowcount,
        service_uid,
    )
