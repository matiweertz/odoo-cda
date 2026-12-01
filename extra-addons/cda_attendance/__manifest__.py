{
    "name": "CDA Asistencias",
    "version": "19.0.1.0.0",
    "summary": "Control de asistencia con reconocimiento facial",
    "description": """
Asistencias de Caminos del Aconcagua.

Suma a la ficha del empleado las solapas **Asistencia**, **Rostro** y
**Cuadrillas**, y extiende `hr.attendance` con el método de marcación, la
distancia del reconocimiento y el frente de trabajo.

La terminal (tablet) no es un usuario de Odoo: se identifica con un token de
equipo y un PIN, y marca contra `/api/v1/attendance`. Los vectores faciales se
calculan en el navegador del kiosco; acá solo se guardan y se comparan.

Depende de `hr` y `hr_attendance` de Community, y de `cda_api` para reusar la
autenticación Bearer del backoffice.
""",
    "author": "Watson",
    "license": "AGPL-3",
    "category": "Human Resources/Attendances",
    "depends": ["hr", "hr_attendance", "cda_api"],
    "data": [
        "security/groups.xml",
        "security/ir_rules.xml",
        "security/ir.model.access.csv",
        "data/cda_attendance_data.xml",
        "views/hr_employee_views.xml",
        "views/hr_employee_hide_views.xml",
        "views/hr_attendance_views.xml",
        "views/attendance_device_views.xml",
        "views/work_front_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cda_attendance/static/src/css/vectorizar.scss",
            "cda_attendance/static/src/js/vectorizar_action.js",
        ],
    },
    "installable": True,
    "application": False,
}
