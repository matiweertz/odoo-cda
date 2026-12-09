import base64
import binascii
import logging
import re
from datetime import date

from odoo import fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lectura del recibo en PDF
#
# El recibo tiene un encabezado con el período, el nombre, el CUIL y el legajo,
# una tabla de conceptos (haberes y descuentos) y varios totales. El texto se
# extrae con PyPDF2; los acentos suelen llegar rotos, así que los patrones usan
# `.` donde puede caer una vocal acentuada.
# ---------------------------------------------------------------------------

MESES = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12,
}

PATRON_ENCABEZADO = re.compile(
    r"^\s*(\d{1,2})\s+(\d{4})\s+(.+?)\s+(\d{2}-\d{8}-\d)\s+(\S+)\s*$",
    re.MULTILINE,
)
PATRON_PERIODO = re.compile(r"Per.odo:\s*(\d{1,2})/(\d{4})")
PATRON_FECHA = re.compile(r"Fecha:\s*(\d{1,2}/\d{1,2}/\d{2,4})")
PATRON_BANCO = re.compile(r"Banco:\s*([^\-\n]+)")
PATRON_CATEGORIA = re.compile(r"Categor.a Laboral:\s*(.+?)(?:\s{2,}|\s*Dep|\s*Per|$)", re.MULTILINE)
PATRON_INGRESO = re.compile(r"Fecha de Ingreso:\s*(\d{1,2}/\d{1,2}/\d{2,4})")
PATRON_ANTIGUEDAD = re.compile(r"Fecha de Antig.edad:\s*(\d{1,2}/\d{1,2}/\d{2,4})")

TOTALES = {
    "bruto": r"SUELDO BRUTO\s+\$?\s*([\d.,]+)",
    "remunerativo": r"Remunerativo\s+\$?\s*([\d.,]+)",
    "no_remunerativo": r"No Remunerativo\s+\$?\s*([\d.,]+)",
    "descuentos": r"Descuentos\s+\$?\s*([\d.,]+)",
    "neto": r"SUELDO NETO DEL TRABAJADOR\s+\$?\s*([\d.,]+)",
    "contribuciones": r"CONTRIBUCIONES A CARGO DEL EMPLEADOR\s+\$?\s*([\d.,]+)",
    "costo_total": r"COSTO TOTAL DEL EMPLEADOR\s+\$?\s*([\d.,]+)",
}


def _a_decimal(valor):
    """'1.234,56' → 1234.56."""
    texto = str(valor or "").strip().replace("$", "")
    if not texto:
        return 0.0
    negativo = texto.startswith("-") or (texto.startswith("(") and texto.endswith(")"))
    limpio = "".join(c for c in texto if c.isdigit() or c in ".,")
    if not limpio:
        return 0.0
    if "," in limpio and "." in limpio:
        if limpio.rfind(",") > limpio.rfind("."):
            limpio = limpio.replace(".", "").replace(",", ".")
        else:
            limpio = limpio.replace(",", "")
    elif "," in limpio:
        limpio = limpio.replace(",", ".")
    try:
        numero = float(limpio)
    except ValueError:
        return 0.0
    return -numero if negativo else numero


def _a_fecha(texto):
    if not texto:
        return False
    for formato in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return fields.Date.to_date(
                fields.Date.to_string(_parsear_con_formato(texto, formato))
            )
        except (ValueError, TypeError):
            continue
    return False


def _parsear_con_formato(texto, formato):
    from datetime import datetime

    return datetime.strptime(texto.strip(), formato)


def _dni_del_cuil(cuil):
    """20-12967542-0 → 12967542."""
    if not cuil:
        return ""
    partes = cuil.split("-")
    return partes[1] if len(partes) == 3 else ""


def _conceptos(texto):
    """Extrae los conceptos del recibo.

    Cada línea trae dos o tres números a la derecha, y el significado depende de
    la sección:

    - contribuciones: base, importe, alícuota (%)
    - haberes: valor unitario, importe, días

    En los dos casos el **importe** es el segundo número cuando hay tres, y el
    último cuando hay uno o dos. Antes se tomaba siempre el último y terminaba
    guardando la alícuota.
    """
    lineas = []
    en_contribuciones = False
    orden = 0

    # Después del resumen de costos el PDF repite números sueltos que no son
    # conceptos: se corta ahí.
    corte = texto.upper().find("RESUMEN DE COMPONENTES")
    if corte > 0:
        texto = texto[:corte]

    for bruto in texto.splitlines():
        linea = bruto.strip()
        if not linea:
            continue
        if "CONTRIBUCIONES A CARGO" in linea.upper():
            en_contribuciones = False
            continue
        if "HABERES Y" in linea.upper() or "SUELDO BRUTO" in linea.upper():
            en_contribuciones = False
            continue
        if re.search(r"\b(SCVO|LRT|Seg\.Soc|Obr\.Soc)\b", linea) and not re.match(
            r"SUELDO", linea, re.IGNORECASE
        ):
            en_contribuciones = True

        if re.match(
            r"^(Mes|Concepto|Patronales|Contribuciones|Haberes|Descuentos|Remunerativo|"
            r"SUELDO BRUTO|SUELDO NETO|COSTO|Pesos|Firma|Empleador|Trabajador|Domicilio|CUIT|Banco|"
            r"Fecha|Categor|Dep|Per)",
            linea,
            re.IGNORECASE,
        ):
            continue

        numeros = re.findall(r"-?\d[\d.]*,\d{2}", linea)
        if not numeros:
            continue

        etiqueta = re.split(r"\s{2,}|\s+-?\d", linea)[0].strip(" .-")
        # El concepto tiene que tener texto: las líneas con sólo números son
        # importes del resumen, no conceptos.
        if not etiqueta or len(etiqueta) < 3 or not re.search(r"[A-Za-z]{3,}", etiqueta):
            continue

        if len(numeros) >= 3:
            importe = _a_decimal(numeros[1])
            cantidad = _a_decimal(numeros[0])
            extra = numeros[2]
        elif len(numeros) == 2:
            importe = _a_decimal(numeros[1])
            cantidad = _a_decimal(numeros[0])
            extra = ""
        else:
            importe = _a_decimal(numeros[0])
            cantidad = 0.0
            extra = ""

        if en_contribuciones:
            tipo = "contribucion"
        elif importe < 0:
            tipo = "descuento"
        elif "NO REMUNERATIVO" in etiqueta.upper() or "REINTEGRO" in etiqueta.upper():
            tipo = "no_remunerativo"
        else:
            tipo = "haber"

        orden += 1
        lineas.append(
            {
                "concept": etiqueta[:120],
                "amount": importe,
                "quantity": cantidad,
                "unit_value": 0.0,
                "rate": extra,
                "kind": tipo,
                "sequence": orden,
            }
        )

    return lineas


def leer_recibo(texto):
    """Convierte el texto de un recibo en un diccionario."""
    datos = {
        "period_month": 0,
        "period_year": 0,
        "employee_name": "",
        "cuil": "",
        "legajo": "",
        "categoria": "",
        "banco": "",
        "fecha": False,
        "fecha_ingreso": False,
        "fecha_antiguedad": False,
        "bruto": 0.0,
        "remunerativo": 0.0,
        "no_remunerativo": 0.0,
        "descuentos": 0.0,
        "neto": 0.0,
        "contribuciones": 0.0,
        "costo_total": 0.0,
        "lineas": [],
        "error": "",
    }

    encabezado = PATRON_ENCABEZADO.search(texto)
    if encabezado:
        datos["period_month"] = int(encabezado.group(1))
        datos["period_year"] = int(encabezado.group(2))
        datos["employee_name"] = " ".join(encabezado.group(3).split())
        datos["cuil"] = encabezado.group(4)
        datos["legajo"] = encabezado.group(5)

    periodo = PATRON_PERIODO.search(texto)
    if periodo:
        datos["period_month"] = int(periodo.group(1))
        datos["period_year"] = int(periodo.group(2))

    fecha = PATRON_FECHA.search(texto)
    if fecha:
        datos["fecha"] = _a_fecha(fecha.group(1))

    banco = PATRON_BANCO.search(texto)
    if banco:
        datos["banco"] = banco.group(1).strip()

    categoria = PATRON_CATEGORIA.search(texto)
    if categoria:
        datos["categoria"] = categoria.group(1).strip()

    ingreso = PATRON_INGRESO.search(texto)
    if ingreso:
        datos["fecha_ingreso"] = _a_fecha(ingreso.group(1))

    antiguedad = PATRON_ANTIGUEDAD.search(texto)
    if antiguedad:
        datos["fecha_antiguedad"] = _a_fecha(antiguedad.group(1))

    for campo, patron in TOTALES.items():
        encontrado = re.search(patron, texto)
        if encontrado:
            datos[campo] = _a_decimal(encontrado.group(1))

    datos["lineas"] = _conceptos(texto)

    if not datos["period_month"] or not datos["period_year"]:
        datos["error"] = "no pude leer el período"
    elif not datos["cuil"] and not datos["employee_name"]:
        datos["error"] = "no pude leer el empleado"
    elif not datos["lineas"] and not datos["bruto"]:
        datos["error"] = "no pude leer los conceptos"

    return datos


class CdaPayslipImport(models.Model):
    """Lote de recibos leídos desde PDF."""

    _name = "cda.payslip.import"
    _description = "Importación de recibos de sueldo"
    _order = "create_date desc"

    name = fields.Char(string="Descripción", default="Importación de recibos")
    state = fields.Selection(
        [("draft", "Sin leer"), ("read", "Leído"), ("done", "Importado")],
        string="Estado",
        default="draft",
        required=True,
    )
    pdf_ids = fields.Many2many(
        "ir.attachment",
        "cda_payslip_import_attachment_rel",
        "import_id",
        "attachment_id",
        string="Recibos en PDF",
    )
    preview = fields.Html(string="Vista previa", readonly=True, sanitize=False)
    resumen = fields.Char(string="Resumen", readonly=True)
    mensaje = fields.Char(string="Último resultado", readonly=True)
    detalle_errores = fields.Html(
        string="Detalle de los problemas",
        readonly=True,
        sanitize=False,
    )
    line_count = fields.Integer(string="Recibos leídos", readonly=True)
    ok_count = fields.Integer(string="Listos", readonly=True)
    error_count = fields.Integer(string="Con problemas", readonly=True)
    payslip_ids = fields.One2many("cda.payslip", "import_id", string="Recibos")

    # ------------------------------------------------------------------ lectura
    def _texto_de_pdf(self, adjunto):
        try:
            from PyPDF2 import PdfReader
        except ImportError as error:
            raise UserError(
                "Falta PyPDF2 en el servidor para leer los PDF."
            ) from error

        try:
            crudo = base64.b64decode(adjunto.datas or b"")
            lector = PdfReader(io_bytes(crudo))
        except Exception as error:  # noqa: BLE001 - un PDF roto no debe tumbar el import
            _logger.warning("Recibo ilegible %s: %s", adjunto.name, error)
            return ""

        partes = []
        for pagina in lector.pages:
            partes.append(pagina.extract_text() or "")
        return "\n".join(partes)

    def action_leer(self):
        self.ensure_one()
        if not self.pdf_ids:
            raise UserError("Subí al menos un PDF.")

        Empleado = self.env["hr.employee"].sudo()
        leidos = []
        errores = 0
        listos = 0

        for adjunto in self.pdf_ids:
            datos = leer_recibo(self._texto_de_pdf(adjunto))
            empleado = Empleado.browse()

            dni = _dni_del_cuil(datos["cuil"])
            if dni:
                empleado = Empleado.search([("identification_id", "=", dni)], limit=1)
            if not empleado and datos["employee_name"]:
                empleado = Empleado.search(
                    [("name", "=ilike", datos["employee_name"])], limit=1
                )

            if not empleado and not datos["error"]:
                datos["error"] = f"no hay empleado con CUIL {datos['cuil']}"

            datos["empleado"] = empleado
            datos["adjunto"] = adjunto
            if datos["error"]:
                errores += 1
            else:
                listos += 1
            leidos.append(datos)

        self.line_count = len(leidos)
        self.ok_count = listos
        self.error_count = errores
        self.state = "read"
        self.resumen = (
            f"{listos} recibo(s) listos · {errores} con problemas"
        )

        filas = [
            '<table class="table table-sm" style="font-size:12px">',
            "<thead><tr><th>Archivo</th><th>Período</th><th>Empleado</th><th>CUIL</th>"
            "<th>Bruto</th><th>Neto</th><th>Conceptos</th><th>Estado</th></tr></thead><tbody>",
        ]
        for datos in leidos:
            periodo = (
                f"{datos['period_month']:02d}/{datos['period_year']}"
                if datos["period_month"]
                else "—"
            )
            estado = (
                f'<span style="color:#b91c1c">{datos["error"]}</span>'
                if datos["error"]
                else '<span style="color:#047857">ok</span>'
            )
            filas.append(
                "<tr>"
                f"<td>{datos['adjunto'].name}</td>"
                f"<td>{periodo}</td>"
                f"<td>{datos['empleado'].name or datos['employee_name'] or '—'}</td>"
                f"<td>{datos['cuil'] or '—'}<br/><small>DNI {_dni_del_cuil(datos['cuil']) or '—'}</small></td>"
                f"<td style='text-align:right'>{datos['bruto']:,.2f}</td>"
                f"<td style='text-align:right'>{datos['neto']:,.2f}</td>"
                f"<td>{len(datos['lineas'])}</td>"
                f"<td>{estado}</td>"
                "</tr>"
            )
        filas.append("</tbody></table>")
        self.preview = "".join(filas)

        return self._recargar()

    # ---------------------------------------------------------------- importar
    def action_crear_empleados(self):
        """Crea los empleados que no existen, con el nombre y el DNI del recibo."""
        self.ensure_one()
        if not self.pdf_ids:
            raise UserError("Subí al menos un PDF.")

        Empleado = self.env["hr.employee"].sudo()
        faltantes = {}
        sin_dni = 0

        for adjunto in self.pdf_ids:
            datos = leer_recibo(self._texto_de_pdf(adjunto))
            dni = _dni_del_cuil(datos["cuil"])
            if not dni:
                sin_dni += 1
                continue
            if dni in faltantes:
                continue
            if Empleado.search([("identification_id", "=", dni)], limit=1):
                continue
            faltantes[dni] = datos

        creados = 0
        for dni, datos in faltantes.items():
            nombre = (datos["employee_name"] or "Empleado sin nombre").title()
            Empleado.create(
                {
                    "name": nombre,
                    "identification_id": dni,
                }
            )
            creados += 1

        _logger.info("Empleados creados desde recibos: %s", creados)

        self.mensaje = (
            f"{creados} empleado(s) creado(s) con su DNI."
            + (f" {sin_dni} recibo(s) no tienen CUIL." if sin_dni else "")
            + ("" if creados else " No había empleados para crear.")
        )
        self.detalle_errores = False
        return self._recargar()

    def action_importar(self):
        self.ensure_one()
        if not self.pdf_ids:
            raise UserError("Subí al menos un PDF.")

        Empleado = self.env["hr.employee"].sudo()
        Payslip = self.env["cda.payslip"]

        creados = 0
        repetidos = 0
        con_error = 0
        problemas = []

        for adjunto in self.pdf_ids:
            datos = leer_recibo(self._texto_de_pdf(adjunto))
            if datos["error"]:
                con_error += 1
                problemas.append((adjunto.name, datos["error"]))
                continue

            dni = _dni_del_cuil(datos["cuil"])
            empleado = Empleado.browse()
            if dni:
                empleado = Empleado.search([("identification_id", "=", dni)], limit=1)
            if not empleado and datos["employee_name"]:
                empleado = Empleado.search(
                    [("name", "=ilike", datos["employee_name"])], limit=1
                )
            if not empleado:
                con_error += 1
                problemas.append(
                    (adjunto.name, f"no hay empleado con CUIL {datos['cuil']}")
                )
                continue

            existente = Payslip.search(
                [
                    ("employee_id", "=", empleado.id),
                    ("period_month", "=", datos["period_month"]),
                    ("period_year", "=", datos["period_year"]),
                ],
                limit=1,
            )
            if existente:
                repetidos += 1
                problemas.append(
                    (adjunto.name, "ya estaba cargado para ese empleado y período")
                )
                continue

            recibo = Payslip.create(
                {
                    "employee_id": empleado.id,
                    "period_month": datos["period_month"],
                    "period_year": datos["period_year"],
                    "date": datos["fecha"] or False,
                    "cuil": datos["cuil"],
                    "legajo": datos["legajo"],
                    "categoria": datos["categoria"],
                    "banco": datos["banco"],
                    "fecha_ingreso": datos["fecha_ingreso"] or False,
                    "fecha_antiguedad": datos["fecha_antiguedad"] or False,
                    "bruto": datos["bruto"],
                    "remunerativo": datos["remunerativo"],
                    "no_remunerativo": datos["no_remunerativo"],
                    "descuentos": datos["descuentos"],
                    "neto": datos["neto"],
                    "contribuciones": datos["contribuciones"],
                    "costo_total": datos["costo_total"],
                    "source": "import",
                    "import_id": self.id,
                    "attachment_id": adjunto.id,
                    "line_ids": [
                        (
                            0,
                            0,
                            {
                                "concept": linea["concept"],
                                "kind": linea.get("kind", "haber"),
                                "sequence": linea.get("sequence", 10),
                                "amount": linea["amount"],
                                "quantity": linea["quantity"],
                                "unit_value": linea["unit_value"],
                                "rate": linea.get("rate") or False,
                            },
                        )
                        for linea in datos["lineas"]
                    ],
                }
            )
            _logger.info("Recibo importado: %s (%s)", recibo.display_name, adjunto.name)
            creados += 1

        self.state = "done"
        self.resumen = (
            f"{creados} recibo(s) cargados · {repetidos} ya existían · {con_error} con problemas"
        )
        self.mensaje = self.resumen

        # `problemas` es la lista local que se fue llenando archivo por archivo
        if problemas:
            filas = [
                '<table class="table table-sm" style="font-size:12px">',
                "<thead><tr><th>Archivo</th><th>Motivo</th></tr></thead><tbody>",
            ]
            for nombre, motivo in problemas:
                filas.append(
                    f"<tr><td>{nombre}</td><td style='color:#b91c1c'>{motivo}</td></tr>"
                )
            filas.append("</tbody></table>")
            self.detalle_errores = "".join(filas)
        else:
            self.detalle_errores = False

        return self._recargar()

    def _recargar(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }


def io_bytes(crudo):
    import io

    return io.BytesIO(crudo)
