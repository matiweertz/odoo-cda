"""Migración 19.0.1.28.0 de cda_claims.

La actualización anterior (19.0.1.27.0) incluyó los informes AAU, el tablero y
el asistente de reportes, que no formaban parte del pedido. En esta versión se
sacan del módulo: los archivos ya no existen y el manifest no los declara.

Como el servidor pudo haberlos cargado en la actualización anterior, acá se
borran los registros que quedaron: menús, acciones, vistas, el formato de papel
y el modelo del asistente. Si la actualización anterior no llegó a correr, no
hay nada que borrar y la migración no hace nada.
"""

import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

# Orden: primero lo que cuelga de los menús, después las acciones, las vistas
# y al final el formato de papel y el modelo del asistente.
MENUS = (
    "menu_cda_claim_dashboard",
    "menu_cda_claim_graph_mes",
    "menu_cda_claim_graph_tipo",
    "menu_cda_claim_graph_estacion",
    "menu_cda_claim_graph_etapa",
    "menu_cda_claim_pivot",
    "menu_cda_claim_gen_aau",
    "menu_cda_claim_gen_aau002",
    "menu_cda_claim_aau",
    "menu_cda_claim_sla",
    "menu_cda_claim_crane_provider",
)

ACCIONES = (
    "action_cda_claim_dashboard",
    "action_cda_claim_graph_mes",
    "action_cda_claim_graph_tipo",
    "action_cda_claim_graph_estacion",
    "action_cda_claim_graph_etapa",
    "action_cda_claim_pivot",
    "action_cda_claim_aau",
    "action_cda_claim_report_wizard",
    "action_cda_claim_wizard_aau001",
    "action_cda_claim_wizard_aau002",
    "action_cda_claim_sla",
    "action_cda_claim_crane_provider",
    "action_report_cda_claim_aau001",
    "action_report_cda_claim_aau002",
    "action_report_cda_claim_aau",
)

VISTAS = (
    "view_cda_claim_aau_pivot",
    "view_cda_claim_aau_graph",
    "view_cda_claim_report_wizard_form",
    "view_cda_claim_sla_list",
    "view_cda_claim_sla_form",
    "view_cda_claim_crane_provider_list",
    "view_cda_claim_crane_provider_form",
    "view_cda_claim_graph_mes",
    "view_cda_claim_graph_tipo",
    "view_cda_claim_graph_estacion",
    "view_cda_claim_graph_etapa",
    "view_cda_claim_pivot",
    "aau_hoja",
    "report_aau_documento",
)

FORMATOS = ("paperformat_cda_aau",)


def _borrar(env, xmlid):
    registro = env.ref("cda_claims.%s" % xmlid, raise_if_not_found=False)
    if not registro:
        return 0
    try:
        registro.unlink()
        return 1
    except Exception as error:  # noqa: BLE001 - se registra y se sigue
        _logger.warning("cda_claims: no se pudo borrar %s: %s", xmlid, error)
        return 0


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    borrados = 0

    for grupo in (MENUS, ACCIONES, VISTAS, FORMATOS):
        for xmlid in grupo:
            borrados += _borrar(env, xmlid)

    modelo = env["ir.model"].search([("model", "=", "cda.claim.report.wizard")])
    if modelo:
        try:
            modelo.unlink()
            borrados += 1
        except Exception as error:  # noqa: BLE001 - no debe frenar la versión
            _logger.info(
                "cda_claims: el modelo cda.claim.report.wizard quedó registrado "
                "pero ya no se usa (%s)",
                error,
            )

    if borrados:
        _logger.info(
            "cda_claims: %s registros de informes y tablero eliminados", borrados
        )
    else:
        _logger.info(
            "cda_claims: no había registros de informes para eliminar en esta base"
        )
