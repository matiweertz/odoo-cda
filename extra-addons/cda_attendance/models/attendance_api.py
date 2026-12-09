import json
import logging
import re
from datetime import timedelta

import pytz

import base64

from odoo import api, fields, models
from odoo.tools.image import image_process

_logger = logging.getLogger(__name__)

DUPLICADO_SEGUNDOS = 120
DNI_VALIDO = re.compile(r"^\d{8}$")
VERSION_MODELO = "1.0"


class AttendanceApiError(Exception):
    """Error de negocio con el formato que espera el kiosco."""

    def __init__(self, detail: str, status: int = 422, code: str = "validation_error") -> None:
        super().__init__(detail)
        self.detail = detail
        self.status = status
        self.code = code


class CdaAttendanceApi(models.AbstractModel):
    """Lógica de la API de asistencias.

    Los controladores solo traducen HTTP; todo lo que decide (quién es la
    terminal, si corresponde entrada o salida, si está duplicado) vive acá para
    poder probarlo sin levantar el servidor.
    """

    _name = "cda.attendance.api"
    _description = "Servicio de la API de asistencias"

    # ------------------------------------------------------------- terminal
    @api.model
    def _device_por_codigo(self, codigo):
        """Terminal por su código visible (el de la ficha), sin secreto."""
        device = self.env["cda.attendance.device"]._por_codigo(codigo or "")
        if not device:
            raise AttendanceApiError(
                "La terminal no está identificada. Revisá el código en la tablet.",
                status=401,
                code="device_token_invalido",
            )
        return device

    @api.model
    def _device_por_token(self, token):
        device = self.env["cda.attendance.device"]._por_token(token or "")
        if not device:
            raise AttendanceApiError(
                "La terminal no está identificada. Revisá el código en la tablet.",
                status=401,
                code="device_token_invalido",
            )
        return device

    @api.model
    def _device_por_sesion(self, token):
        device = self.env["cda.attendance.device"]._por_sesion(token or "")
        if not device:
            raise AttendanceApiError(
                "La sesión no es válida o venció. Volvé a ingresar el PIN.",
                status=401,
                code="sesion_invalida",
            )
        return device

    # -------------------------------------------------------------- sesión
    @api.model
    def abrir_sesion(self, token=None, pin=None, codigo=None):
        """Abre la sesión del kiosco.

        La terminal se identifica por su código (000999), que no es secreto; el
        PIN es lo que autentica al operador. El token de equipo se sigue
        aceptando para las terminales que ya lo tienen configurado.
        """
        device = self._device_por_codigo(codigo) if codigo else self._device_por_token(token)

        if device._pin_bloqueado():
            restante = int((device.pin_blocked_until - fields.Datetime.now()).total_seconds())
            raise AttendanceApiError(
                f"Terminal bloqueada. Probá de nuevo en {max(restante, 1)} s.",
                status=429,
                code="pin_bloqueado",
            )

        if not pin or not device._verificar_pin(str(pin)):
            device._registrar_intento_fallido()
            raise AttendanceApiError(
                "PIN incorrecto.", status=401, code="pin_invalido"
            )

        session = device._abrir_sesion()
        _logger.info("Terminal %s: sesión abierta", device.code)

        return {
            "session_token": session,
            "expires_at": fields.Datetime.to_string(device.session_expires),
            "device": {
                "id": device.id,
                "code": device.code,
                "name": device.name,
                "threshold": device.score_threshold,
            },
            "front": self._front_payload(device.front_id),
        }

    @api.model
    def cerrar_sesion(self, device):
        device._cerrar_sesion()
        return {"code": "OK"}

    # ------------------------------------------------------------- consulta
    @api.model
    def buscar(self, dni):
        """Empleado por DNI, con sus vectores para comparar en la terminal."""
        dni = (dni or "").strip()
        if not DNI_VALIDO.match(dni):
            raise AttendanceApiError(
                "El DNI debe tener 8 dígitos.", code="dni_invalido"
            )

        empleado = (
            self.env["hr.employee"]
            .sudo()
            .search([("identification_id", "=", dni)], limit=1)
        )
        if not empleado:
            raise AttendanceApiError(
                "No hay un empleado con ese DNI.",
                status=404,
                code="empleado_no_encontrado",
            )

        return self._empleado_payload(empleado)

    @api.model
    def sincronizar(self, device, desde=None):
        """Vectores nuevos o modificados, para que la terminal cachee."""
        dominio = [("vector", "!=", False), ("active", "=", True)]
        if device.front_id:
            dominio += [("employee_id", "in", device.front_id.employee_ids.ids)]
        if desde:
            dominio += [("write_date", ">", desde)]

        caras = self.env["cda.employee.face"].sudo().search(dominio)
        empleados = caras.employee_id

        return {
            "since": fields.Datetime.to_string(fields.Datetime.now()),
            "model_version": VERSION_MODELO,
            "employees": [self._empleado_payload(emp) for emp in empleados],
        }

    @api.model
    def estado(self, device):
        device.sudo().write({"last_seen": fields.Datetime.now()})
        return {
            "ok": True,
            "server_time": fields.Datetime.to_string(fields.Datetime.now()),
            "device": device.code,
            "model_version": VERSION_MODELO,
            "threshold": device.score_threshold,
        }

    # ------------------------------------------------------------ marcación
    @api.model
    def marcar(self, device, payload):
        """Registra entrada o salida y devuelve el código de resultado."""
        empleado = self._empleado_de_payload(payload)
        ahora = fields.Datetime.now()
        Asistencia = self.env["hr.attendance"].sudo()

        abierta = Asistencia.search(
            [("employee_id", "=", empleado.id), ("check_out", "=", False)],
            order="check_in desc",
            limit=1,
        )
        ultima = Asistencia.search(
            [("employee_id", "=", empleado.id)],
            order="check_in desc",
            limit=1,
        )

        referencia = False
        if abierta:
            referencia = abierta.check_in
        elif ultima:
            referencia = ultima.check_out or ultima.check_in

        if referencia and (ahora - referencia).total_seconds() < DUPLICADO_SEGUNDOS:
            minutos = max(1, int((ahora - referencia).total_seconds() // 60))
            raise AttendanceApiError(
                f"Ya registraste una marcación hace {minutos} min.",
                status=409,
                code="duplicado",
            )

        frente = device.front_id
        fuera = bool(frente and empleado not in frente.employee_ids)

        metodo = payload.get("method") or "face"
        if metodo not in ("face", "dni", "pin", "manual"):
            metodo = "face"

        try:
            score = float(payload.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0

        cara = self.env["cda.employee.face"].sudo()
        if payload.get("face_id"):
            cara = cara.browse(int(payload["face_id"])).exists()
            if cara.employee_id != empleado:
                cara = self.env["cda.employee.face"].sudo()

        valores = {
            "method": metodo,
            "score": score,
            "device_id": device.id,
            "front_id": frente.id or False,
            "out_of_front": fuera,
            "face_id": cara.id or False,
        }

        if abierta:
            abierta.write(dict(valores, check_out=ahora))
            marcacion = abierta
            tipo = "salida"
        else:
            marcacion = Asistencia.create(
                dict(valores, employee_id=empleado.id, check_in=ahora)
            )
            tipo = "entrada"

        device.sudo().write({"last_seen": ahora})

        return {
            "code": "OK_MARCADO",
            "type": tipo,
            "attendance": self._marcacion_payload(marcacion),
        }

    # ------------------------------------------------------------ backoffice
    @api.model
    def enrolar(self, employee_id, caras, reemplazar=True):
        """Carga las fotos de referencia de un empleado.

        `reemplazar=False` se usa desde el kiosco: agrega fotos sin borrar las
        que ya tenga, para no perder el enrolamiento anterior por un error.
        """
        empleado = self.env["hr.employee"].sudo().browse(int(employee_id)).exists()
        if not empleado:
            raise AttendanceApiError(
                "El empleado no existe.", status=404, code="empleado_no_encontrado"
            )
        if not caras:
            raise AttendanceApiError("Falta la lista de fotos.", code="sin_fotos")

        Face = self.env["cda.employee.face"].sudo()
        if reemplazar:
            Face.search([("employee_id", "=", empleado.id)]).unlink()
        siguiente = max(Face.search([("employee_id", "=", empleado.id)]).mapped("sequence") or [0])

        creadas = Face
        for indice, cara in enumerate(caras, start=1):
            vector = cara.get("vector")
            if not isinstance(vector, list) or len(vector) < 32:
                raise AttendanceApiError(
                    f"La foto {indice} no tiene un vector válido.",
                    code="vector_invalido",
                )
            creadas |= Face.create(
                {
                    "employee_id": empleado.id,
                    "sequence": siguiente + indice * 10,
                    "vector": json.dumps([float(v) for v in vector]),
                    "image": cara.get("image"),
                    "quality": float(cara.get("quality") or 0.0),
                    "quality_note": cara.get("quality_note") or False,
                    "model_version": cara.get("model_version") or VERSION_MODELO,
                }
            )

        empleado.face_recompute = False
        return {
            "code": "OK_ENROLADO",
            "faces": len(creadas),
            "employee": self._empleado_payload(empleado),
        }

    @api.model
    def dia(self, desde=None, hasta=None):
        """Marcaciones del rango, para la vista general del backoffice."""
        desde = fields.Datetime.to_datetime(desde) if desde else fields.Datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        hasta = fields.Datetime.to_datetime(hasta) if hasta else desde + timedelta(days=1)

        marcaciones = self.env["hr.attendance"].sudo().search(
            [("check_in", ">=", desde), ("check_in", "<", hasta)],
            order="check_in",
        )
        return {
            "from": fields.Datetime.to_string(desde),
            "to": fields.Datetime.to_string(hasta),
            "attendances": [self._marcacion_payload(m) for m in marcaciones],
        }

    # --------------------------------------------------------------- helpers
    @api.model
    def _rango_dia(self):
        """Inicio y fin del día del usuario, en UTC naive (como Odoo)."""
        zona = pytz.timezone(self.env.user.tz or "America/Argentina/Buenos_Aires")
        ahora = pytz.utc.localize(fields.Datetime.now()).astimezone(zona)
        inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
        return (
            inicio.astimezone(pytz.utc).replace(tzinfo=None),
            (inicio + timedelta(days=1)).astimezone(pytz.utc).replace(tzinfo=None),
        )

    @api.model
    def dia_kiosk(self, device):
        """Marcaciones del día para la pantalla del kiosco.

        Devuelve sólo los empleados de la cuadrilla de la terminal, con sus
        marcaciones y el id de la foto para el avatar.
        """
        desde, hasta = self._rango_dia()
        dominio = [("check_in", ">=", desde), ("check_in", "<", hasta)]
        if device.front_id:
            dominio.append(("employee_id", "in", device.front_id.employee_ids.ids))

        marcaciones = (
            self.env["hr.attendance"].sudo().search(dominio, order="check_in")
        )

        datos = {}

        def ficha(empleado):
            return datos.setdefault(
                empleado.id,
                {
                    "id": empleado.id,
                    "name": empleado.name or "",
                    "dni": empleado.identification_id or "",
                    "photo": empleado.face_ids[:1].id or False,
                    "photo_thumb": self._miniatura(empleado.face_ids[:1]),
                    "front": (empleado.cda_front_ids[:1].code or ""),
                    "attendances": [],
                },
            )

        for marcacion in marcaciones:
            ficha(marcacion.employee_id)["attendances"].append(
                self._marcacion_payload(marcacion)
            )

        # Aunque no hayan marcado, la pantalla muestra a toda la cuadrilla.
        if device.front_id:
            for empleado in device.front_id.employee_ids:
                ficha(empleado)

        return {
            "date": fields.Date.to_string(desde.date()),
            "front": self._front_payload(device.front_id),
            "employees": list(datos.values()),
        }

    @api.model
    def _empleado_de_payload(self, payload):
        Empleado = self.env["hr.employee"].sudo()
        if payload.get("employee_id"):
            empleado = Empleado.browse(int(payload["employee_id"])).exists()
        elif payload.get("dni"):
            empleado = Empleado.search(
                [("identification_id", "=", str(payload["dni"]).strip())], limit=1
            )
        else:
            empleado = Empleado

        if not empleado:
            raise AttendanceApiError(
                "No hay un empleado con ese DNI.",
                status=404,
                code="empleado_no_encontrado",
            )
        return empleado

    @api.model
    def _miniatura(self, cara, lado=96):
        """JPEG chico en base64 para mostrar la foto en el kiosco.

        La tablet no tiene sesión de Odoo, así que `/web/image` le responde 403.
        Mandar la miniatura en el payload evita abrir otra ruta pública.
        """
        if not cara or not cara.image:
            return False
        try:
            crudo = base64.b64decode(cara.image)
            mini = image_process(crudo, (lado, lado), quality=70, output_format="JPEG")
        except Exception:  # noqa: BLE001 - si la imagen está rota, no rompemos el lookup
            _logger.warning("No se pudo generar la miniatura de %s", cara.display_name)
            return False
        return "data:image/jpeg;base64," + base64.b64encode(mini).decode()

    @api.model
    def _empleado_payload(self, empleado):
        caras = empleado.face_ids.filtered(lambda f: f.active and f.vector)
        return {
            "id": empleado.id,
            "name": empleado.name,
            "dni": empleado.identification_id or "",
            "job": empleado.job_title or "",
            "faces": [
                {
                    "id": cara.id,
                    "sequence": cara.sequence,
                    "vector": cara._vector_lista(),
                    "quality": cara.quality,
                    "model_version": cara.model_version,
                    "thumbnail": self._miniatura(cara),
                }
                for cara in caras
            ],
            "front": self._front_payload(empleado.cda_front_ids[:1]),
        }

    @api.model
    def _front_payload(self, frente):
        if not frente:
            return None
        return {
            "id": frente.id,
            "name": frente.name,
            "code": frente.code,
            "vehicle": frente.vehicle or "",
            "destination": frente.destination or "",
        }

    @api.model
    def _marcacion_payload(self, marcacion):
        return {
            "id": marcacion.id,
            "employee_id": marcacion.employee_id.id,
            "employee": marcacion.employee_id.name,
            "check_in": fields.Datetime.to_string(marcacion.check_in)
            if marcacion.check_in
            else None,
            "check_out": fields.Datetime.to_string(marcacion.check_out)
            if marcacion.check_out
            else None,
            "worked_hours": round(marcacion.worked_hours or 0.0, 2),
            "method": marcacion.method,
            "score": marcacion.score,
            "device": marcacion.device_id.code or "",
            "front": marcacion.front_id.code or "",
            "out_of_front": marcacion.out_of_front,
            "auto_closed": marcacion.auto_closed,
        }
