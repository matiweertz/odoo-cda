{
    "name": "CDA Legajo y Recibos",
    "version": "19.0.1.8.0",
    "summary": "Legajo del empleado: licencias, vacaciones y recibos de sueldo con importación de PDF",
    "description": """
Complementa la ficha del empleado con la solapa **Legajo**:

- Licencias y vacaciones (sobre `hr_holidays`): asignadas, tomadas y disponibles.
- **Recibos de sueldo** con sus conceptos, importes y totales.

Los recibos se pueden cargar a mano o **importar en lote desde los PDF** de la
liquidación: el sistema lee período, CUIL, legajo, haberes, descuentos, neto y
contribuciones, busca al empleado por DNI y deja el PDF adjunto.
""",
    "author": "Watson",
    "license": "AGPL-3",
    "category": "Human Resources/Employees",
    "depends": ["hr", "hr_holidays", "cda_attendance"],
    "data": [
        "security/ir.model.access.csv",
        "security/ir_rules.xml",
        "data/hr_leave_types.xml",
        "views/cda_payslip_views.xml",
        "views/cda_payslip_import_views.xml",
        "views/hr_employee_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
}
