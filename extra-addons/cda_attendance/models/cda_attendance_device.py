import hashlib
import logging
import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

ITERACIONES_PIN = 120_000
MAX_INTENTOS_PIN = 5
BLOQUEO_SEGUNDOS = 30
HORAS_SESION = 8


def _hash(valor: str, sal: str) -> str:
    """PBKDF2-SHA256 con sal propia. Suficiente para PIN y tokens."""
    return hashlib.pbkdf2_hmac(
        "sha256", valor.encode(), sal.encode(), ITERACIONES_PIN
    ).hex()


class CdaAttendanceDevice(models.Model):
    """Terminal (tablet) que marca asistencias.

    No es un usuario de Odoo: se identifica con un token de equipo que se guarda
    hasheado, y el operador abre sesión con el PIN de la terminal. Así la tablet
    no tiene credenciales de usuario ni permisos de ORM.
    """

    _name = "cda.attendance.device"
    _description = "Terminal de marcación"
    _order = "name"

    _code_uniq = models.Constraint(
        "UNIQUE (code)",
        "Ya existe una terminal con ese código.",
    )

    name = fields.Char(string="Nombre", required=True, default="Terminal")
    code = fields.Char(
        string="Código",
        required=True,
        index=True,
        help="Identificador visible: TAB-01.",
    )
    front_id = fields.Many2one(
        "cda.work.front",
        string="Cuadrilla",
        ondelete="set null",
        index=True,
        help="Frente al que está asignada. Define qué marcaciones quedan fuera de cuadrilla.",
    )
    score_threshold = fields.Float(
        string="Umbral",
        digits=(3, 2),
        default=0.52,
        help="Distancia máxima para aceptar el rostro. Más bajo es más estricto.",
    )

    token_hash = fields.Char(string="Token (hash)", readonly=True, copy=False)
    token_salt = fields.Char(readonly=True, copy=False)
    token_last4 = fields.Char(string="Token …", readonly=True, copy=False)

    pin_hash = fields.Char(string="PIN (hash)", readonly=True, copy=False)
    pin_salt = fields.Char(readonly=True, copy=False)
    pin_nuevo = fields.Char(
        string="PIN nuevo",
        help="Seis dígitos. Se guarda hasheado al presionar «Guardar PIN».",
    )
    pin_attempts = fields.Integer(string="Intentos fallidos", default=0, readonly=True)
    pin_blocked_until = fields.Datetime(string="Bloqueada hasta", readonly=True)

    session_hash = fields.Char(readonly=True, copy=False)
    session_expires = fields.Datetime(string="Sesión hasta", readonly=True)
    last_seen = fields.Datetime(string="Última conexión", readonly=True)

    active = fields.Boolean(string="Activa", default=True)
    company_id = fields.Many2one(
        "res.company",
        string="Compañía",
        default=lambda self: self.env.company,
        required=True,
        index=True,
    )

    # ---------------------------------------------------------------- token
    def action_generar_token(self):
        """Genera un token nuevo y lo muestra una sola vez."""
        self.ensure_one()
        token = f"{self.code}-{secrets.token_urlsafe(24)}"
        sal = secrets.token_hex(16)
        self.write(
            {
                "token_hash": _hash(token, sal),
                "token_salt": sal,
                "token_last4": token[-4:],
                "session_hash": False,
                "session_expires": False,
            }
        )
        _logger.info("Terminal %s: token regenerado", self.code)
        return self._notificar(
            "Token generado",
            f"Copiá el token ahora, no se vuelve a mostrar:\n\n{token}",
        )

    def _verificar_token(self, token: str) -> bool:
        self.ensure_one()
        if not self.token_hash or not self.token_salt:
            return False
        return secrets.compare_digest(self.token_hash, _hash(token, self.token_salt))

    # ------------------------------------------------------------------ PIN
    def action_guardar_pin(self):
        """Guarda el PIN escrito en el formulario (nunca en claro)."""
        for device in self:
            pin = (device.pin_nuevo or "").strip()
            if not pin.isdigit() or len(pin) != 6:
                raise UserError("El PIN debe tener exactamente 6 dígitos.")
            device._definir_pin(pin)
            device.pin_nuevo = False
        return True

    def action_cerrar_sesion(self):
        self._cerrar_sesion()
        return True

    def _definir_pin(self, pin: str):
        self.ensure_one()
        sal = secrets.token_hex(16)
        self.write(
            {
                "pin_hash": _hash(pin, sal),
                "pin_salt": sal,
                "pin_attempts": 0,
                "pin_blocked_until": False,
            }
        )

    def _verificar_pin(self, pin: str) -> bool:
        self.ensure_one()
        if not self.pin_hash or not self.pin_salt:
            return False
        return secrets.compare_digest(self.pin_hash, _hash(pin, self.pin_salt))

    def _pin_bloqueado(self) -> bool:
        self.ensure_one()
        return bool(
            self.pin_blocked_until and self.pin_blocked_until > fields.Datetime.now()
        )

    def _registrar_intento_fallido(self):
        self.ensure_one()
        intentos = self.pin_attempts + 1
        vals = {"pin_attempts": intentos}
        if intentos >= MAX_INTENTOS_PIN:
            vals["pin_attempts"] = 0
            vals["pin_blocked_until"] = fields.Datetime.now() + timedelta(
                seconds=BLOQUEO_SEGUNDOS
            )
        self.write(vals)

    # -------------------------------------------------------------- sesión
    def _abrir_sesion(self, horas: int = HORAS_SESION) -> str:
        """Devuelve el token de sesión en claro; en base queda el hash."""
        self.ensure_one()
        token = secrets.token_urlsafe(32)
        self.write(
            {
                "session_hash": hashlib.sha256(token.encode()).hexdigest(),
                "session_expires": fields.Datetime.now() + timedelta(hours=horas),
                "pin_attempts": 0,
                "pin_blocked_until": False,
            }
        )
        return token

    def _cerrar_sesion(self):
        self.write({"session_hash": False, "session_expires": False})

    @api.model
    def _por_sesion(self, token: str):
        """Terminal dueña de un token de sesión vigente, o registro vacío."""
        if not token:
            return self.browse()
        digest = hashlib.sha256(token.encode()).hexdigest()
        device = self.sudo().search([("session_hash", "=", digest)], limit=1)
        if not device or not device.session_expires:
            return self.browse()
        if device.session_expires < fields.Datetime.now():
            return self.browse()
        return device

    @api.model
    def _por_codigo(self, codigo):
        """Terminal por su código visible (el de la ficha), sin secreto.

        El código identifica la tablet; el PIN es lo que autentica al operador.
        Así una misma imagen sirve para todas las terminales.
        """
        if not codigo:
            return self.browse()
        return self.sudo().search(
            [("code", "=", str(codigo).strip()), ("active", "=", True)], limit=1
        )

    @api.model
    def _por_token(self, token: str):
        """Terminal dueña de un token de equipo.

        Se recorre la tabla (son pocas terminales) porque el token se guarda
        hasheado y no se puede buscar por igualdad.
        """
        if not token:
            return self.browse()
        candidatas = self.sudo().search(
            [("active", "=", True), ("token_hash", "!=", False)]
        )
        for device in candidatas:
            if device._verificar_token(token):
                return device
        return self.browse()

    # ------------------------------------------------------------- helpers
    def _notificar(self, titulo, mensaje):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": titulo,
                "message": mensaje,
                "type": "success",
                "sticky": True,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
