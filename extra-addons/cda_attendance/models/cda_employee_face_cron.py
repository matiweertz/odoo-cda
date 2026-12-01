from odoo import api, fields, models

PLAZO_DIAS = 7
RESUMEN = "Vectorizar rostros"


class CdaEmployeeFaceCron(models.Model):
    """Revisión semanal de las fotos que quedaron sin vector."""

    _inherit = "cda.employee.face"

    @api.model
    def _cda_revisar_vectores(self):
        """Deja una actividad por empleado con fotos sin vectorizar.

        El descriptor lo calcula face-api en el navegador, así que un cron no
        puede vectorizar por su cuenta. Lo que sí puede hacer es detectar las
        fotos pendientes y asignarle la tarea a quien las cargó (o al
        responsable del empleado), para que abra Configuración → Vectorizar
        rostros.
        """
        pendientes = self.pendientes_de_vectorizar()
        if not pendientes:
            return 0

        por_empleado = {}
        for item in pendientes:
            por_empleado.setdefault(item["employee_id"], []).append(item["id"])

        tipo = self.env.ref("mail.mail_activity_data_todo")
        creadas = 0

        for employee_id, face_ids in por_empleado.items():
            empleado = self.env["hr.employee"].browse(employee_id).exists()
            if not empleado:
                continue

            usuario = (
                empleado.parent_id.user_id
                or self.browse(face_ids[0]).create_uid
                or self.env.user
            )

            # No duplicar si la tarea de la semana pasada sigue abierta.
            repetida = self.env["mail.activity"].search_count(
                [
                    ("res_model", "=", "hr.employee"),
                    ("res_id", "=", empleado.id),
                    ("summary", "=", RESUMEN),
                    ("user_id", "=", usuario.id),
                ]
            )
            if repetida:
                continue

            empleado.activity_schedule(
                activity_type_id=tipo.id,
                summary=RESUMEN,
                note=(
                    f"{len(face_ids)} foto(s) de referencia sin vector. "
                    "Abrí Asistencia → Configuración → Vectorizar rostros."
                ),
                user_id=usuario.id,
                date_deadline=fields.Date.add(fields.Date.context_today(self), days=PLAZO_DIAS),
            )
            creadas += 1

        return creadas
