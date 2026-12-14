import base64
import hashlib
import hmac
import io
import logging
import secrets
import time
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MESES = (
    "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
)

WEB_BONO_BASE = "https://www.caminosdelaconcagua.com.ar"

# Intentos de DNI antes de bloquear el link un rato.
INTENTOS_DNI = 5
BLOQUEO_MINUTOS = 15

# La constancia no puede pesar más que esto: es un PNG con el trazo.
FIRMA_MAXIMA = 400 * 1024


def decodificar_firma(datos):
    """Convierte el dataURL del canvas en el PNG crudo.

    Devuelve b"" si lo que llegó no es un PNG: el front manda la firma como
    `data:image/png;base64,...` y acá se valida el encabezado para no guardar
    cualquier cosa como si fuera una firma.
    """
    if not datos:
        return b""
    crudo = datos.split(",", 1)[1] if str(datos).startswith("data:") else datos
    try:
        binario = base64.b64decode(str(crudo), validate=True)
    except Exception:  # noqa: BLE001 - un base64 roto no debe romper la firma
        return b""
    if not binario.startswith(b"\x89PNG\r\n\x1a\n"):
        return b""
    if len(binario) > FIRMA_MAXIMA:
        return b""
    return binario


class CdaPayslipPortal(models.Model):
    """Envío, firma y descarga del recibo desde el portal del empleado.

    El circuito es: el bono se importa con su PDF original → el cron de la
    noche manda un mail con un link único → el empleado ve el PDF, firma en
    conformidad (o deja un reclamo, que se firma igual "con reserva") y se
    guarda un PDF nuevo con una hoja de constancia. El original nunca se toca.
    """

    _inherit = "cda.payslip"

    # ------------------------------------------------------------------ envío
    estado = fields.Selection(
        [
            ("pendiente", "Pendiente de envío"),
            ("enviado", "Enviado"),
            ("visto", "Visto por el empleado"),
            ("firmado", "Firmado"),
            ("reclamo", "Firmado con reclamo"),
            ("error", "No se pudo enviar"),
        ],
        string="Estado",
        default="pendiente",
        required=True,
        index=True,
        copy=False,
    )
    token = fields.Char(
        string="Token del link",
        index=True,
        copy=False,
        readonly=True,
        help="Identifica el bono en el link que recibe el empleado.",
    )
    token_expira = fields.Datetime(string="El link vence", copy=False, readonly=True)
    token_vence_texto = fields.Char(
        string="El link vence (texto)",
        compute="_compute_token_vence_texto",
    )
    fecha_envio = fields.Datetime(string="Enviado el", copy=False, readonly=True)
    fecha_vista = fields.Datetime(string="Visto el", copy=False, readonly=True)
    email_envio = fields.Char(string="Enviado a", copy=False, readonly=True)
    intentos_envio = fields.Integer(string="Intentos de envío", default=0, copy=False)
    auto_envio = fields.Boolean(
        string="Enviar automáticamente",
        default=True,
        copy=False,
        help="Si está tildado, el cron de la noche lo manda solo. Los bonos "
        "cargados antes de este circuito quedan sin tildar para no mandar "
        "períodos viejos de golpe.",
    )
    motivo = fields.Char(
        string="Observaciones",
        copy=False,
        readonly=True,
        help="Por qué no se pudo enviar o firmar.",
    )

    # ------------------------------------------------------------------ firma
    fecha_firma = fields.Datetime(string="Firmado el", copy=False, readonly=True)
    firma_imagen = fields.Binary(string="Firma", attachment=True, copy=False)
    firma_ip = fields.Char(string="IP de la firma", copy=False, readonly=True)
    firma_navegador = fields.Char(string="Navegador", copy=False, readonly=True)
    reclamo_texto = fields.Text(string="Reclamo del empleado", copy=False, readonly=True)
    hash_original = fields.Char(
        string="SHA-256 del original",
        copy=False,
        readonly=True,
        help="Huella del PDF original: prueba que el firmado salió de ese recibo.",
    )
    pdf_firmado_id = fields.Many2one(
        "ir.attachment",
        string="PDF firmado",
        ondelete="set null",
        readonly=True,
    )
    intentos_dni = fields.Integer(string="Intentos de DNI", default=0, copy=False)
    bloqueo_hasta = fields.Datetime(string="Bloqueado hasta", copy=False)

    # ------------------------------------------------------------- auditoría
    acceso_fecha = fields.Datetime(string="Último acceso", copy=False, readonly=True)
    acceso_ip = fields.Char(string="IP del último acceso", copy=False, readonly=True)
    acceso_navegador = fields.Char(string="Navegador del acceso", copy=False, readonly=True)
    acceso_total = fields.Integer(string="Accesos", default=0, copy=False, readonly=True)

    # --------------------------------------------------- datos para el mail
    enlace_bono = fields.Char(
        string="Link del bono",
        compute="_compute_enlace_bono",
        help="Link que se manda al empleado.",
    )
    email_destino = fields.Char(
        string="Email del empleado",
        compute="_compute_email_destino",
    )
    periodo_texto = fields.Char(string="Período", compute="_compute_periodo_texto")
    fecha_firma_texto = fields.Char(
        string="Firmado el (texto)",
        compute="_compute_fecha_firma_texto",
    )
    firma_data_uri = fields.Char(string="Firma (imagen)", compute="_compute_firma_data_uri")

    # -------------------------------------------------------------- utilidades
    @api.model
    def _parametro(self, nombre, por_defecto=""):
        # `get_param` devuelve False cuando el parámetro no existe (no None ni
        # ""), así que hay que tratar cualquier valor vacío como "sin definir".
        valor = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param(nombre)
        )
        return valor or por_defecto

    @api.model
    def _parametro_int(self, nombre, por_defecto):
        """Igual que `_parametro` pero para números: un valor roto no rompe nada."""
        try:
            return int(self._parametro(nombre, str(por_defecto)) or por_defecto)
        except (TypeError, ValueError):
            return por_defecto

    @api.model
    def _base_web(self):
        return self._parametro("cda_payroll.web_bono_base", WEB_BONO_BASE).rstrip("/")

    @api.model
    def _remitente(self):
        return self._parametro("cda_payroll.email_from", "")

    def _generar_token(self):
        """Le da a cada bono un token único y una fecha de vencimiento."""
        dias = self._parametro_int("cda_payroll.dias_vigencia", 30)
        vence = fields.Datetime.now() + timedelta(days=dias)
        for bono in self:
            token = secrets.token_urlsafe(32)
            while self.sudo().search_count(
                [("token", "=", token), ("id", "!=", bono.id)]
            ):
                token = secrets.token_urlsafe(32)
            bono.write({"token": token, "token_expira": vence})

    def _link_vigente(self):
        self.ensure_one()
        return bool(
            self.token
            and (not self.token_expira or self.token_expira > fields.Datetime.now())
        )

    def _visto(self):
        """Marca la primera vez que el empleado abrió el bono."""
        self.ensure_one()
        if self.estado == "enviado" or not self.fecha_vista:
            self.write(
                {
                    "estado": "visto" if self.estado == "enviado" else self.estado,
                    "fecha_vista": self.fecha_vista or fields.Datetime.now(),
                }
            )

    # ------------------------------------------------------------------ ticket
    @api.model
    def _secreto_portal(self):
        """Secreto con el que se firman los tickets del portal.

        Se genera la primera vez y queda en los parámetros del sistema: así el
        ticket que devuelve la verificación del DNI se puede validar sin guardar
        nada en la base.
        """
        Param = self.env["ir.config_parameter"].sudo()
        secreto = Param.get_param("cda_payroll.portal_secret")
        if not secreto:
            secreto = secrets.token_urlsafe(48)
            Param.set_param("cda_payroll.portal_secret", secreto)
        return secreto.encode()

    @api.model
    def _ticket_validez(self):
        return self._parametro_int("cda_payroll.ticket_minutos", 45)

    def _ticket(self):
        """Ticket de sesión del portal, atado a este bono."""
        self.ensure_one()
        vence = int(time.time()) + self._ticket_validez() * 60
        firma = hmac.new(
            self._secreto_portal(),
            f"{self.token}:{vence}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return f"{vence}.{firma}"

    def _ticket_valido(self, ticket):
        self.ensure_one()
        try:
            vence_txt, firma = str(ticket or "").split(".", 1)
            vence = int(vence_txt)
        except (TypeError, ValueError):
            return False
        if vence < int(time.time()):
            return False
        esperado = hmac.new(
            self._secreto_portal(),
            f"{self.token}:{vence}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(esperado, firma)

    # --------------------------------------------------------------------- DNI
    def _dni(self):
        """Los dígitos del documento del empleado (la ficha puede tener puntos)."""
        self.ensure_one()
        return "".join(
            caracter
            for caracter in (self.employee_id.identification_id or "")
            if caracter.isdigit()
        )

    def _dni_pista(self):
        """Los últimos 3 dígitos, para que el empleado sepa que es su bono."""
        dni = self._dni()
        return dni[-3:] if len(dni) >= 3 else ""

    def _verificar_dni(self, dni):
        """Valida los últimos 4 dígitos y devuelve el ticket, o el motivo."""
        self.ensure_one()
        ahora = fields.Datetime.now()

        if self.bloqueo_hasta and self.bloqueo_hasta > ahora:
            segundos = int((self.bloqueo_hasta - ahora).total_seconds())
            return {"error": "bloqueado", "reintentar_en": max(segundos, 1)}

        esperado = self._dni()[-4:]
        recibido = "".join(c for c in str(dni or "") if c.isdigit())[-4:]
        if not esperado:
            return {"error": "sin_dni"}
        if not recibido or recibido != esperado:
            intentos = self.intentos_dni + 1
            valores = {"intentos_dni": intentos}
            if intentos >= INTENTOS_DNI:
                valores["bloqueo_hasta"] = ahora + timedelta(minutes=BLOQUEO_MINUTOS)
                valores["intentos_dni"] = 0
            self.write(valores)
            return {
                "error": "dni",
                "intentos_restantes": max(INTENTOS_DNI - intentos, 0),
            }

        self.write({"intentos_dni": 0, "bloqueo_hasta": False})
        self._visto()
        return {"ticket": self._ticket(), "minutos": self._ticket_validez()}

    def _registrar_acceso(self, ip="", navegador=""):
        """Deja la traza de quién abrió el bono y desde dónde."""
        self.ensure_one()
        self.write(
            {
                "acceso_fecha": fields.Datetime.now(),
                "acceso_ip": ip,
                "acceso_navegador": (navegador or "")[:200],
                "acceso_total": self.acceso_total + 1,
            }
        )

    def _estado_portal(self):
        """Lo que ve el front: nada sensible más allá del nombre y el período."""
        self.ensure_one()
        etiquetas = dict(self._fields["estado"]._description_selection(self.env))
        return {
            "estado": self.estado,
            "estado_texto": etiquetas.get(self.estado, ""),
            "empleado": self.employee_id.name or "",
            "periodo": (
                f"{self.period_month:02d}/{self.period_year}"
                if self.period_month and self.period_year
                else ""
            ),
            "periodo_texto": self.periodo_texto or "",
            "empresa": self.company_id.name or "Caminos del Aconcagua S.A.",
            "dni_pista": self._dni_pista(),
            "firmado": self.estado in ("firmado", "reclamo"),
            "reclamo": self.estado == "reclamo",
            "fecha_firma": self.fecha_firma_texto or "",
            "tiene_pdf": bool(self.attachment_id),
            "tiene_firmado": bool(self.pdf_firmado_id),
        }

    # -------------------------------------------------------------------- hash
    def _hash_del_original(self):
        self.ensure_one()
        if not self.attachment_id:
            return ""
        return hashlib.sha256(
            base64.b64decode(self.attachment_id.datas or b"")
        ).hexdigest()

    # ------------------------------------------------------------------- envío
    def _enviar_por_mail(self):
        """Encola el mail con el link. Devuelve True si quedó encolado."""
        self.ensure_one()
        if not self.attachment_id:
            self.write({"motivo": "Falta el PDF original del bono."})
            return False

        correo = self.email_destino
        if not correo:
            self.write({"motivo": "El empleado no tiene email cargado."})
            return False

        plantilla = self.env.ref(
            "cda_payroll.mail_template_bono", raise_if_not_found=False
        )
        if not plantilla:
            raise UserError("Falta la plantilla de mail del bono de sueldo.")

        # El link se renueva si venció: el mail viejo deja de servir.
        if not self._link_vigente():
            self._generar_token()

        valores = {"email_to": correo, "auto_delete": False}
        remitente = self._remitente()
        if remitente:
            valores["email_from"] = f"Caminos del Aconcagua <{remitente}>"
            valores["reply_to"] = remitente

        plantilla.sudo().send_mail(
            self.id,
            force_send=False,
            email_values=valores,
        )

        self.write(
            {
                "estado": "enviado",
                "fecha_envio": fields.Datetime.now(),
                "email_envio": correo,
                "motivo": False,
                "intentos_envio": 0,
            }
        )
        _logger.info("Bono enviado a %s: %s", correo, self.display_name)
        return True

    @api.model
    def _cron_enviar_bonos(self):
        """Manda los bonos que todavía no salieron.

        Corre de noche (22:00, configurable en `cda_payroll.hora_envio`) y es
        idempotente: una vez enviado, el bono sale de la búsqueda. Los que
        fallan se reintentan hasta tres noches.

        Se puede apagar con el parámetro `cda_payroll.envio_automatico` = 0:
        en ese caso los envíos salen sólo con el botón "Enviar ahora".
        """
        if self._parametro("cda_payroll.envio_automatico", "1") == "0":
            _logger.info("Envío automático de bonos apagado por parámetro.")
            return 0

        pendientes = self.sudo().search(
            [
                ("estado", "in", ("pendiente", "error")),
                ("auto_envio", "=", True),
                ("intentos_envio", "<", 3),
                ("attachment_id", "!=", False),
            ]
        )
        enviados = 0
        problemas = 0
        for bono in pendientes:
            try:
                if bono._enviar_por_mail():
                    enviados += 1
                else:
                    problemas += 1
            except Exception as error:  # noqa: BLE001 - un bono roto no corta el resto
                problemas += 1
                intentos = bono.intentos_envio + 1
                bono.write(
                    {
                        "intentos_envio": intentos,
                        "estado": "error" if intentos >= 3 else "pendiente",
                        "motivo": str(error)[:200],
                    }
                )
                _logger.warning("No se pudo enviar el bono %s: %s", bono.id, error)

        _logger.info(
            "Cron de bonos: %s enviados, %s con problemas (de %s)",
            enviados,
            problemas,
            len(pendientes),
        )
        return enviados

    def action_enviar_ahora(self):
        """Botón de RRHH: manda el bono sin esperar al cron."""
        enviados = 0
        errores = []
        for bono in self:
            try:
                if bono._enviar_por_mail():
                    enviados += 1
                else:
                    errores.append(bono.motivo or "No se pudo enviar.")
            except Exception as error:  # noqa: BLE001
                errores.append(str(error))
        if enviados and not errores:
            return self._aviso(
                "success",
                "Bono enviado",
                f"Se encoló el mail con el link ({enviados} bono(s)). "
                "Sale en los próximos minutos.",
            )
        if enviados:
            return self._aviso(
                "warning",
                "Envío parcial",
                f"{enviados} bono(s) encolados. {errores[0]}",
            )
        return self._aviso("warning", "No se pudo enviar", errores[0] if errores else "")

    @api.model
    def _aviso(self, tipo, titulo, mensaje):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": tipo,
                "title": titulo,
                "message": mensaje,
                "sticky": False,
            },
        }

    @api.model
    def _migrar_bonos_anteriores(self):
        """Apaga el envío automático de los períodos viejos, una sola vez.

        Al instalar el circuito en una base que ya tiene recibos cargados, la
        primera noche mandaría todos los períodos históricos. Los bonos de
        meses anteriores al actual quedan sin envío automático (se mandan a
        mano desde la ficha) y el mes en curso sigue saliendo solo.
        """
        Param = self.env["ir.config_parameter"].sudo()
        if Param.get_param("cda_payroll.migracion_portal"):
            return 0

        hoy = fields.Date.context_today(self)
        anteriores = (
            self.sudo()
            .search([("estado", "=", "pendiente"), ("auto_envio", "=", True)])
            .filtered(lambda b: (b.period_year, b.period_month) < (hoy.year, hoy.month))
        )
        anteriores.write({"auto_envio": False})
        Param.set_param("cda_payroll.migracion_portal", "1")
        _logger.info(
            "Bonos de períodos anteriores sin envío automático: %s", len(anteriores)
        )
        return len(anteriores)

    @api.model
    def _configurar_cron_envio(self):
        """Deja el cron de envío todos los días a la hora configurada.

        Se hace por código (y no con un `nextcall` fijo en el XML) para que la
        hora salga en la zona del país y no en UTC.
        """
        cron = self.env.ref(
            "cda_payroll.ir_cron_enviar_bonos", raise_if_not_found=False
        )
        if not cron:
            _logger.warning("No se encontró el cron de envío de bonos.")
            return

        import pytz

        hora = self._parametro_int("cda_payroll.hora_envio", 22)
        hora = min(max(hora, 0), 23)
        zona = (
            self.env.company.partner_id.tz
            or self.env.user.tz
            or "America/Argentina/Buenos_Aires"
        )
        tzinfo = pytz.timezone(zona)
        local = pytz.UTC.localize(fields.Datetime.now()).astimezone(tzinfo)
        proximo = local.replace(hour=hora, minute=0, second=0, microsecond=0)
        if proximo <= local:
            proximo = proximo + timedelta(days=1)

        cron.sudo().write(
            {
                "nextcall": proximo.astimezone(pytz.UTC)
                .replace(tzinfo=None)
                .strftime("%Y-%m-%d %H:%M:%S"),
                "interval_number": 1,
                "interval_type": "days",
            }
        )
        _logger.info("Envío de bonos programado para %s (%s)", proximo, zona)

    # ------------------------------------------------------------------- firma
    def _validar_para_firmar(self):
        self.ensure_one()
        if self.estado in ("firmado", "reclamo"):
            return "firmado"
        if not self.token or not self._link_vigente():
            return "vencido"
        if not self.attachment_id:
            return "sin_pdf"
        return ""

    def _pdf_con_constancia(self):
        """Arma el PDF firmado: el original tal cual + la hoja de constancia.

        El original se agrega sin reescribirlo, así el SHA-256 que se imprime
        en la constancia sigue cerrando contra el archivo importado.
        """
        self.ensure_one()
        try:
            from PyPDF2 import PdfReader, PdfWriter
        except ImportError:  # PyPDF2 >= 3 se publica también como pypdf
            from pypdf import PdfReader, PdfWriter

        crudo = base64.b64decode(self.attachment_id.datas or b"")
        resultado = (
            self.env["ir.actions.report"]
            .sudo()
            ._render_qweb_pdf("cda_payroll.report_bono_constancia", res_ids=self.ids)
        )
        constancia = resultado[0] if isinstance(resultado, tuple) else resultado

        # Se copian las páginas una por una: `PdfWriter.append` no existe en
        # PyPDF2 2.x, que es la que trae la imagen de Odoo.
        escritor = PdfWriter()
        for fuente in (crudo, constancia):
            for pagina in PdfReader(io.BytesIO(fuente)).pages:
                escritor.add_page(pagina)
        salida = io.BytesIO()
        escritor.write(salida)
        return salida.getvalue()

    def _guardar_pdf_firmado(self, pdf):
        self.ensure_one()
        nombre = "Bono_firmado_%s_%s_%02d-%s.pdf" % (
            (self.employee_id.name or "empleado").replace(" ", "_")[:40],
            self.period_year,
            self.period_month,
            self.id,
        )
        adjunto = self.env["ir.attachment"].sudo().create(
            {
                "name": nombre,
                "datas": base64.b64encode(pdf),
                "mimetype": "application/pdf",
                "res_model": self._name,
                "res_id": self.id,
                "description": "Bono de sueldo firmado por el empleado",
            }
        )
        self.write({"pdf_firmado_id": adjunto.id})
        return adjunto

    def _firmar(self, firma, modo, nota, ip="", navegador=""):
        """Registra la firma (o el reclamo) y devuelve el resultado."""
        self.ensure_one()
        motivo = self._validar_para_firmar()
        if motivo:
            return {"error": motivo}

        modo = "reclamo" if modo == "reclamo" else "conforme"
        nota = (nota or "").strip()[:2000]
        if modo == "reclamo" and len(nota) < 10:
            return {"error": "nota"}

        imagen = decodificar_firma(firma)
        if not imagen:
            return {"error": "firma"}

        valores = {
            "estado": "reclamo" if modo == "reclamo" else "firmado",
            "fecha_firma": fields.Datetime.now(),
            "firma_imagen": base64.b64encode(imagen),
            "firma_ip": ip,
            "firma_navegador": (navegador or "")[:200],
            "reclamo_texto": nota if modo == "reclamo" else False,
            "hash_original": self._hash_del_original(),
            "motivo": False,
        }
        self.write(valores)

        pdf_firmado = False
        try:
            self._guardar_pdf_firmado(self._pdf_con_constancia())
            pdf_firmado = True
        except Exception as error:  # noqa: BLE001 - la firma ya quedó registrada
            _logger.exception("No se pudo armar el PDF firmado del bono %s", self.id)
            self.write({"motivo": ("No se pudo armar el PDF firmado: %s" % error)[:200]})

        etiqueta = "con reclamo" if modo == "reclamo" else "en conformidad"
        _logger.info(
            "Bono %s firmado %s%s",
            self.id,
            etiqueta,
            f" desde {ip}" if ip else "",
        )
        return {"ok": True, "estado": self.estado, "pdf_firmado": pdf_firmado}

    def action_ver_pdf_firmado(self):
        self.ensure_one()
        if not self.pdf_firmado_id:
            raise UserError("Este bono todavía no tiene el PDF firmado.")
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self.pdf_firmado_id.id}?download=true",
            "target": "self",
        }

    def action_abrir_link(self):
        self.ensure_one()
        if not self._link_vigente():
            self._generar_token()
        return {
            "type": "ir.actions.act_url",
            "url": self.enlace_bono,
            "target": "new",
        }

    def action_regenerar_link(self):
        self.ensure_one()
        self._generar_token()
        return self._aviso(
            "success",
            "Link regenerado",
            "El link nuevo vence el %s. El anterior ya no sirve."
            % self.token_expira.strftime("%d/%m/%Y"),
        )

    # ------------------------------------------------------------------ computes
    @api.depends("token")
    def _compute_enlace_bono(self):
        base = self._base_web()
        for bono in self:
            bono.enlace_bono = f"{base}/bono/{bono.token}" if bono.token else ""

    @api.depends("employee_id")
    def _compute_email_destino(self):
        for bono in self:
            empleado = bono.employee_id
            correo = empleado.work_email or ""
            if not correo and "private_email" in empleado._fields:
                correo = empleado.private_email or ""
            bono.email_destino = correo.strip()

    @api.depends("period_month", "period_year")
    def _compute_periodo_texto(self):
        for bono in self:
            if 1 <= bono.period_month <= 12 and bono.period_year:
                bono.periodo_texto = f"{MESES[bono.period_month - 1]} {bono.period_year}"
            else:
                bono.periodo_texto = ""

    @api.depends("token_expira")
    def _compute_token_vence_texto(self):
        for bono in self:
            if not bono.token_expira:
                bono.token_vence_texto = ""
                continue
            local = fields.Datetime.context_timestamp(bono, bono.token_expira)
            bono.token_vence_texto = local.strftime("%d/%m/%Y")

    @api.depends("fecha_firma")
    def _compute_fecha_firma_texto(self):
        for bono in self:
            if not bono.fecha_firma:
                bono.fecha_firma_texto = ""
                continue
            local = fields.Datetime.context_timestamp(bono, bono.fecha_firma)
            bono.fecha_firma_texto = local.strftime("%d/%m/%Y a las %H:%M")

    @api.depends("firma_imagen")
    def _compute_firma_data_uri(self):
        for bono in self:
            imagen = bono.firma_imagen or b""
            if not imagen:
                bono.firma_data_uri = ""
                continue
            bono.firma_data_uri = "data:image/png;base64,%s" % (
                imagen.decode() if isinstance(imagen, bytes) else imagen
            )
