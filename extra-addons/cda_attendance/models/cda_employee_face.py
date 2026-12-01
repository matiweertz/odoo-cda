import json
import logging

from odoo import api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

MODELO_FACIAL = "face-api/tiny-face-detector+facenet"
VERSION_FACIAL = "1.0"


class CdaEmployeeFace(models.Model):
    """Foto de referencia de un empleado y su descriptor facial.

    El descriptor se calcula en el kiosco (TensorFlow en el navegador) y acá
    solo se guarda como JSON. La versión del modelo viaja con cada vector: si
    algún día cambia el modelo, se sabe qué fotos hay que volver a enrolar.
    """

    _name = "cda.employee.face"
    _description = "Foto de referencia facial"
    _order = "employee_id, sequence, id"

    _sequence_uniq = models.Constraint(
        "UNIQUE (employee_id, sequence)",
        "Ese orden de foto ya está usado para este empleado.",
    )

    employee_id = fields.Many2one(
        "hr.employee",
        string="Empleado",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="Orden", default=10, required=True)
    image = fields.Image(
        string="Foto",
        max_width=512,
        max_height=512,
        attachment=True,
        help="Recorte de la cara, sin gorra y con luz pareja.",
    )
    vector = fields.Text(
        string="Vector",
        help="Descriptor facial serializado (JSON). Lo calcula el kiosco.",
    )
    model = fields.Char(string="Modelo", default=MODELO_FACIAL, readonly=True)
    model_version = fields.Char(
        string="Versión del modelo",
        default=VERSION_FACIAL,
        readonly=True,
    )
    quality = fields.Float(
        string="Calidad",
        digits=(3, 2),
        help="0 a 1. La informa el kiosco al enrolar.",
    )
    quality_note = fields.Char(string="Observación")
    active = fields.Boolean(string="Activa", default=True)
    company_id = fields.Many2one(
        related="employee_id.company_id",
        store=True,
        index=True,
    )

    # ------------------------------------------------------------------ ORM
    @api.model
    def pendientes_de_vectorizar(self):
        """Fotos cargadas a las que les falta el vector (o quedaron viejas).

        Devuelve sólo lo necesario para que el navegador las procese: el
        descriptor lo calcula face-api en el cliente, no Odoo.
        """
        caras = self.search(
            [
                "|",
                ("vector", "=", False),
                ("model_version", "!=", VERSION_FACIAL),
            ]
        )
        caras = caras.filtered(lambda cara: cara.image)

        return [
            {
                "id": cara.id,
                "employee_id": cara.employee_id.id,
                "employee": cara.employee_id.name or "",
                "sequence": cara.sequence,
                "image_url": f"/web/image/cda.employee.face/{cara.id}/image",
                "model_version": cara.model_version or "",
            }
            for cara in caras
        ]

    @api.model
    def guardar_vectores(self, items):
        """Guarda los descriptores calculados en el navegador.

        `items` es una lista de {face_id, vector, quality, note}. Se valida
        cada vector antes de escribir para no dejar basura en la base.
        """
        guardadas = 0
        con_error = []

        for item in items or []:
            cara = self.browse(int(item.get("face_id") or 0)).exists()
            if not cara:
                con_error.append({"face_id": item.get("face_id"), "error": "no_existe"})
                continue

            vector = item.get("vector")
            if not isinstance(vector, list) or len(vector) < 32:
                con_error.append({"face_id": cara.id, "error": "vector_invalido"})
                continue

            try:
                valores = [float(valor) for valor in vector]
            except (TypeError, ValueError):
                con_error.append({"face_id": cara.id, "error": "vector_invalido"})
                continue

            cara.write(
                {
                    "vector": json.dumps(valores),
                    "model_version": VERSION_FACIAL,
                    "quality": float(item.get("quality") or 0.0),
                    "quality_note": item.get("note") or False,
                }
            )
            guardadas += 1

        # Si el empleado ya tiene todas sus fotos con vector, deja de estar
        # marcado para re-enrolar.
        for empleado in self.search([("vector", "=", False)]).employee_id:
            empleado.face_recompute = True
        for empleado in self.search([("vector", "!=", False)]).employee_id:
            if not self.search_count(
                [("employee_id", "=", empleado.id), ("vector", "=", False)]
            ):
                empleado.face_recompute = False

        return {"guardadas": guardadas, "errores": con_error}

    def _vector_lista(self):
        """Descriptor como lista de floats, o None si no sirve."""
        self.ensure_one()
        if not self.vector:
            return None
        try:
            valores = json.loads(self.vector)
        except (TypeError, ValueError):
            _logger.warning("Vector ilegible en %s", self.display_name)
            return None
        if not isinstance(valores, list) or len(valores) < 32:
            return None
        return [float(valor) for valor in valores]

    @api.constrains("vector")
    def _check_vector(self):
        for face in self:
            if not face.vector:
                continue
            if face._vector_lista() is None:
                raise ValidationError(
                    "El vector facial no es válido. Volvé a enrolar la foto."
                )
