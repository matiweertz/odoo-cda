{
    "name": "CDA Reclamos",
    "version": "19.0.1.31.0",
    "summary": "Reclamos de Caminos del Aconcagua",
    "description": """
GestiÃ³n de reclamos de Caminos del Aconcagua.

Modelo propio cda.claim con clasificaciÃ³n en tipo, subtipo y detalle, medio de
entrada con los 17 cÃ³digos y formulario de reclamo. NumeraciÃ³n
MEDIO-TIPO-SUBTIPO-NUMERO.

Informes mensuales AAU001 (Contactos) y AAU002 (Intervenciones) en PDF, con
selector de mes y aÃ±o, portada, Ã­ndice y los cuadros del instructivo.

La API REST vive en el mÃ³dulo cda_api, que autentica con API keys de res.users.
""",
    "author": "Watson",
    "license": "AGPL-3",
    "category": "Services/Helpdesk",
    "depends": ["mail"],
    "assets": {
        "web.assets_web": ["cda_claims/static/src/dashboard/dashboard.js","cda_claims/static/src/dashboard/dashboard.xml","cda_claims/static/src/dashboard/dashboard.scss"],
        "web.assets_backend": ["cda_claims/static/src/dashboard/dashboard.js","cda_claims/static/src/dashboard/dashboard.xml","cda_claims/static/src/dashboard/dashboard.scss"],
    },
    "data": [
        "security/groups.xml",
        "security/ir_rules.xml",
        "security/ir.model.access.csv",
        "data/claim_data.xml",
        "data/claim_type_data.xml",
        "data/claim_taxonomy_data.xml",
        "data/crane_type_data.xml",
        "data/mail_cron_data.xml",
        "views/claim_views.xml",
        "views/claim_frm_views.xml",
        "views/claim_siniestro_views.xml",
        "views/entry_code_views.xml",
        "views/claim_type_views.xml",
        "views/claim_taxonomy_views.xml",
        "views/crane_type_views.xml",
        "views/claim_merge_wizard_views.xml",
        "views/claim_dashboard_views.xml",
        "views/claim_report_wizard_views.xml",
        "report/claim_aau_report.xml",
        "views/claim_aau_views.xml",
        "views/claim_report_views.xml",
        "views/claim_menus.xml",
        "views/claim_report_config_views.xml",
    ],
    "installable": True,
}