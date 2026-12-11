"""Datos de los informes AAU001 (Contactos) y AAU002 (Intervenciones).

El asistente arma el documento completo -portada, indice y cuadros- y el
template QWeb solo lo dibuja. Asi el numero de pagina del indice sale del mismo
armado que las paginas y no puede quedar desfasado.

Regla de oro: ningun cuadro inventa numeros. Cuando un dato no esta cargado, el
cuadro se publica igual (para mantener la estructura del informe) con la
leyenda "sin datos suficientes" y el porcentaje de carga real.
"""

from datetime import date, datetime

from dateutil.relativedelta import relativedelta

from odoo import fields, models
from odoo.exceptions import UserError

from odoo.addons.cda_claims.models.claim_crane_provider import normalizar_prestador
from odoo.addons.cda_claims.report import aau_charts as ch

MESES = [
    "Enero",
    "Febrero",
    "Marzo",
    "Abril",
    "Mayo",
    "Junio",
    "Julio",
    "Agosto",
    "Septiembre",
    "Octubre",
    "Noviembre",
    "Diciembre",
]
MESES_CORTOS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep",
                "Oct", "Nov", "Dic"]

# Tramos de tiempo de respuesta del instructivo (en dias).
BUCKETS_RESPUESTA = [
    ("inmediata", "INMEDIATA"),
    ("1_5", "1 A 5 DÍAS"),
    ("6_10", "6 A 10 DÍAS"),
    ("11_20", "11 A 20 DÍAS"),
    ("mas_20", "MÁS DE 20 DÍAS"),
]

# Tramos de tiempo de asistencia de grua del instructivo (en minutos).
BUCKETS_ASISTENCIA = [
    ("hasta_30", "HASTA 30 MINUTOS"),
    ("31_40", "DESDE 31 A 40 MINUTOS"),
    ("41_60", "DESDE 41 A 60 MINUTOS"),
    ("mas_60", "MÁS DE 60 MINUTOS"),
]

# Encabezados cortos para las tablas de asistencia.
ASISTENCIA_CORTO = {
    "hasta_30": "Hasta 30 min",
    "31_40": "31 a 40 min",
    "41_60": "41 a 60 min",
    "mas_60": "Más de 60 min",
}

NUM = ch._num

# A partir de este porcentaje de carga el cuadro se marca "datos parciales" en
# vez de "sin datos suficientes": el cuadro se publica igual en los dos casos.
CARGA_MINIMA = 90.0


def _texto(valor):
    return "" if valor is None else str(valor)


def _hora_a_minutos(valor):
    """Convierte 'HH:MM' (o 'H:MM') a minutos desde las 00:00. None si no se puede."""
    if not valor:
        return None
    limpio = str(valor).strip().replace(".", ":").replace("hs", "").replace(" ", "")
    if not limpio:
        return None
    partes = limpio.split(":")
    try:
        hora = int(partes[0])
        minuto = int(partes[1]) if len(partes) > 1 else 0
    except (TypeError, ValueError):
        return None
    if not (0 <= hora <= 23 and 0 <= minuto <= 59):
        return None
    return hora * 60 + minuto


def _minutos_entre(inicio, fin):
    """Diferencia en minutos, tolerando el paso de la medianoche."""
    if inicio is None or fin is None:
        return None
    diferencia = fin - inicio
    if diferencia < 0:
        diferencia += 24 * 60
    if diferencia > 24 * 60:
        return None
    return diferencia


def _bucket_respuesta(dias):
    if dias <= 0:
        return "inmediata"
    if dias <= 5:
        return "1_5"
    if dias <= 10:
        return "6_10"
    if dias <= 20:
        return "11_20"
    return "mas_20"


def _bucket_asistencia(minutos):
    if minutos <= 30:
        return "hasta_30"
    if minutos <= 40:
        return "31_40"
    if minutos <= 60:
        return "41_60"
    return "mas_60"


def _celda(texto, clase="text-center", negrita=False):
    return {"t": _texto(texto), "c": clase, "b": negrita}


def _tabla(columnas, filas, pie=None, ancho_col0="26%"):
    """columnas: [(titulo, clase)]; filas: [[celda, ...]]."""
    return {
        "columnas": [{"t": t, "c": c} for t, c in columnas],
        "filas": filas,
        "pie": pie,
        "ancho_col0": ancho_col0,
    }


class ClaimReportWizard(models.TransientModel):
    _name = "cda.claim.report.wizard"
    _description = "Generar informe AAU"

    tipo = fields.Selection(
        [("aau001", "AAU001 - Contactos"), ("aau002", "AAU002 - Intervenciones")],
        string="Informe",
        default="aau001",
        required=True,
    )
    mes = fields.Selection(
        [(str(i + 1), MESES[i]) for i in range(12)],
        string="Mes",
        required=True,
        default=lambda self: str(fields.Date.context_today(self).month),
    )
    anio = fields.Integer(
        string="Año",
        required=True,
        default=lambda self: fields.Date.context_today(self).year,
    )

    # ------------------------------------------------------------- PERIODO
    def _periodo(self):
        self.ensure_one()
        desde = date(self.anio, int(self.mes), 1)
        hasta = desde + relativedelta(months=1, days=-1)
        return desde, hasta

    def _periodo_anio(self):
        self.ensure_one()
        return date(self.anio, 1, 1), date(self.anio, 12, 31)

    def _etiqueta_periodo(self):
        desde, hasta = self._periodo()
        return f"{MESES[desde.month - 1]} {desde.year}"

    def _reclamos_periodo(self):
        desde, hasta = self._periodo()
        return self.env["cda.claim"].search(
            [("claim_date", ">=", desde), ("claim_date", "<=", hasta)]
        )

    def _reclamos_anio(self):
        desde, hasta = self._periodo_anio()
        return self.env["cda.claim"].search_read(
            [("claim_date", ">=", desde), ("claim_date", "<=", hasta)],
            [
                "claim_date",
                "entry_code_id",
                "subtype_id",
                "claim_type_id",
                "detail_id",
                "response_datetime",
                "sin_hora",
                "sin_hora_novedad",
                "sin_hora_grua",
                "sin_hora_fin",
                "crane_time_out",
                "sin_transportista",
                "crane_type_id",
            ],
        )

    def _contacto_datetime(self, reclamo):
        """Momento del contacto: fecha del reclamo mas la hora, si esta cargada."""
        fecha = reclamo.get("claim_date")
        if not fecha:
            return None
        minutos = _hora_a_minutos(reclamo.get("sin_hora"))
        base = datetime(fecha.year, fecha.month, fecha.day)
        if minutos is not None:
            base = base + relativedelta(minutes=minutos)
        return base

    # ------------------------------------------------------------ ARMADO
    def _armar_documento(self, portada, cuadros_por_pagina):
        """Arma las paginas, numera y devuelve el indice con las paginas reales."""
        self.ensure_one()
        paginas = [portada, {"tipo": "indice", "items": []}]
        for grupo in cuadros_por_pagina:
            paginas.append({"tipo": "cuadros", "cuadros": grupo})
        for numero, pagina in enumerate(paginas, start=1):
            pagina["numero"] = numero
        items = []
        seccion_previa = None
        for pagina in paginas:
            for cuadro in pagina.get("cuadros") or []:
                seccion = cuadro.get("seccion") or ""
                items.append(
                    {
                        "seccion": seccion,
                        "seccion_nueva": seccion != seccion_previa,
                        "numero": cuadro.get("numero") or "",
                        "titulo": cuadro.get("titulo") or "",
                        "pagina": pagina["numero"],
                    }
                )
                seccion_previa = seccion
        paginas[1]["items"] = items
        return {
            "paginas": paginas,
            "indice": items,
            "periodo": self._etiqueta_periodo(),
            "anio": self.anio,
            "tipo": self.tipo,
            "titulo": "INFORME AAU001" if self.tipo == "aau001" else "INFORME AAU002",
            "bajada": "CONTACTOS" if self.tipo == "aau001" else "INTERVENCIONES",
            "total_paginas": len(paginas),
        }

    def _portada(self):
        return {
            "tipo": "portada",
            "titulo": "INFORME AAU001" if self.tipo == "aau001" else "INFORME AAU002",
            "bajada": "CONTACTOS" if self.tipo == "aau001" else "INTERVENCIONES",
            "mes": MESES[int(self.mes) - 1].upper(),
            "anio": self.anio,
        }

    @staticmethod
    def _cuadro(numero, seccion, titulo, subtitulo=None, tabla=None, graficos=None,
                analisis=None, leyenda=None, nota=None):
        return {
            "numero": numero,
            "seccion": seccion,
            "titulo": titulo,
            "subtitulo": subtitulo,
            "tabla": tabla,
            "graficos": graficos or [],
            "analisis": analisis,
            "leyenda": leyenda,
            "nota": nota,
        }

    @staticmethod
    def _leyenda(carga_pct, texto, detalle=None):
        carga = carga_pct or 0.0
        return {
            "pct": carga,
            "pct_txt": NUM(carga, 1),
            "titulo": (
                "Datos parciales"
                if carga >= CARGA_MINIMA
                else "Sin datos suficientes"
            ),
            "texto": texto,
            "detalle": detalle,
        }

    def _leyenda_si_falta(self, carga_pct, texto, detalle=None):
        """Devuelve la leyenda solo si falta cargar algo (carga menor a 100 %)."""
        carga = carga_pct or 0.0
        if carga >= 100.0:
            return None
        return self._leyenda(carga, texto, detalle)

    # ================================================== AAU001 - CONTACTOS
    def _datos_aau001(self):
        self.ensure_one()
        anio = self.anio
        desde_p, hasta_p = self._periodo()
        # Se incluyen los medios archivados que tengan contactos en el año: si
        # no, sus contactos desaparecerian del cuadro y el total no cerraria
        # contra el listado de reclamos.
        medios_todos = (
            self.env["cda.claim.entry.code"]
            .with_context(active_test=False)
            .search([], order="sequence, code")
        )
        reclamos = self._reclamos_anio()

        por_medio = {m.id: [0] * 12 for m in medios_todos}
        total_mes = [0] * 12
        resp = {m.id: {clave: 0 for clave, _ in BUCKETS_RESPUESTA} for m in medios_todos}
        # Mismo cuadro pero solo del mes elegido: alimenta los cuadros 1-5 y
        # siguientes, que en el original son mensuales.
        resp_mes = {
            m.id: {clave: 0 for clave, _ in BUCKETS_RESPUESTA} for m in medios_todos
        }
        resp_total = {clave: 0 for clave, _ in BUCKETS_RESPUESTA}
        cumplimiento = {
            m.id: {"cumple": 0, "incumple": 0, "sin_sla": 0} for m in medios_todos
        }
        cumplimiento_mes = {m.id: [{"cumple": 0, "total": 0} for _ in range(12)]
                            for m in medios_todos}
        sla = {
            s.entry_code_id.id: s.horas
            for s in self.env["cda.claim.sla"].search([])
        }

        for reclamo in reclamos:
            medio = reclamo["entry_code_id"]
            if not medio:
                continue
            medio_id = medio[0]
            if medio_id not in por_medio:
                continue
            indice = reclamo["claim_date"].month - 1
            por_medio[medio_id][indice] += 1
            total_mes[indice] += 1

            respuesta = reclamo.get("response_datetime")
            if not respuesta:
                continue
            dias = (respuesta.date() - reclamo["claim_date"]).days
            clave = _bucket_respuesta(dias)
            resp[medio_id][clave] += 1
            resp_total[clave] += 1
            if indice == int(self.mes) - 1:
                resp_mes[medio_id][clave] += 1

            horas_sla = sla.get(medio_id)
            contacto = self._contacto_datetime(reclamo)
            if horas_sla and contacto:
                horas_reales = (respuesta - contacto).total_seconds() / 3600.0
                cumple = horas_reales <= horas_sla
                cumplimiento[medio_id]["cumple" if cumple else "incumple"] += 1
                cumplimiento_mes[medio_id][indice]["total"] += 1
                if cumple:
                    cumplimiento_mes[medio_id][indice]["cumple"] += 1
            else:
                cumplimiento[medio_id]["sin_sla"] += 1

        total_anio = sum(total_mes)
        total_periodo = total_mes[desde_p.month - 1]
        meses_encabezado = [MESES_CORTOS[i] for i in range(12)]
        medios = [
            m for m in medios_todos if m.active or sum(por_medio[m.id])
        ]

        # ---------------------------------------------------------- 1-1
        filas_11 = []
        for medio in medios:
            valores = por_medio[medio.id]
            filas_11.append(
                [_celda(medio.display_name, "text-left", True)]
                + [_celda(NUM(v)) for v in valores]
                + [_celda(NUM(sum(valores)), "text-center", True)]
            )
        pie_11 = (
            [_celda("TOTAL", "text-left", True)]
            + [_celda(NUM(v), "text-center", True) for v in total_mes]
            + [_celda(NUM(total_anio), "text-center", True)]
        )
        tabla_11 = _tabla(
            [("Medio", "text-left")]
            + [(m, "text-center") for m in meses_encabezado]
            + [("Acumulado", "text-center")],
            filas_11,
            pie_11,
        )
        serie_total = [(MESES_CORTOS[i], total_mes[i]) for i in range(12)]
        grafico_11 = ch.barras(
            serie_total, alto=175,
            titulo=f"Evolución total de contactos. Acumulado {anio}",
        )
        cuadro_11 = self._cuadro(
            "1-1", "01 - Contactos", "Evolución total de contactos",
            f"Evolución cantidad de contactos por medio. Acumulado {anio}",
            tabla=tabla_11,
            graficos=[grafico_11],
            analisis=self._analisis_evolucion(total_mes, total_anio, anio),
        )

        # ---------------------------------------------------------- 1-2
        medios_con_datos = [m for m in medios if sum(por_medio[m.id])]
        series_12 = [
            (m.display_name, por_medio[m.id]) for m in medios_con_datos
        ]
        grafico_12 = ch.barras(
            [
                (m.display_name, sum(por_medio[m.id]))
                for m in (medios_con_datos or medios)
            ],
            alto=230, color=ch.PALETA[1],
            titulo=f"Evolución de contactos por medios. Acumulado {anio}",
        )
        filas_12 = []
        for medio in medios:
            total = sum(por_medio[medio.id])
            if not total:
                continue
            pct = total / float(total_anio) * 100.0 if total_anio else 0.0
            filas_12.append(
                [
                    _celda(medio.display_name, "text-left", True),
                    _celda(NUM(total)),
                    _celda(NUM(pct, 2) + " %"),
                ]
            )
        tabla_12 = _tabla(
            [("Medio", "text-left"), ("Contactos", "text-center"),
             ("Participación", "text-center")],
            filas_12,
            [_celda("TOTAL", "text-left", True), _celda(NUM(total_anio), "text-center", True),
             _celda("100,00 %", "text-center", True)],
        )
        cuadro_12 = self._cuadro(
            "1-2", "01 - Contactos", "Evolución de contactos por medios",
            f"Acumulado {anio}",
            tabla=tabla_12,
            graficos=[grafico_12],
            analisis=self._analisis_por_medio(medios, por_medio, total_anio),
        )

        # ---------------------------------------------------------- 1-3
        filas_13 = []
        for medio in medios:
            valores = [resp[medio.id][clave] for clave, _ in BUCKETS_RESPUESTA]
            filas_13.append(
                [_celda(medio.display_name, "text-left", True)]
                + [_celda(NUM(v)) for v in valores]
            )
        pie_13 = (
            [_celda("TOTAL", "text-left", True)]
            + [_celda(NUM(resp_total[clave]), "text-center", True)
               for clave, _ in BUCKETS_RESPUESTA]
        )
        tabla_13 = _tabla(
            [("Medio", "text-left")]
            + [(etiqueta, "text-center") for _c, etiqueta in BUCKETS_RESPUESTA],
            filas_13, pie_13,
        )
        grafico_13 = ch.barras(
            [(etiqueta, resp_total[clave]) for clave, etiqueta in BUCKETS_RESPUESTA],
            alto=195, color=ch.PALETA[2],
            titulo=f"Total de contactos por tiempos de respuesta. Acumulado {anio}",
        )
        con_respuesta = sum(resp_total.values())
        carga_resp = (con_respuesta / float(total_anio) * 100.0) if total_anio else 0.0
        cuadro_13 = self._cuadro(
            "1-3", "01 - Contactos", "Tiempos de respuesta",
            f"Acumulado {anio}",
            tabla=tabla_13,
            graficos=[grafico_13] if con_respuesta else [],
            leyenda=self._leyenda_si_falta(
                carga_resp,
                "No todos los contactos tienen medido el tiempo de respuesta.",
                f"{con_respuesta} de {NUM(total_anio)} contactos del año tienen "
                "cargada la fecha y hora de respuesta.",
            ),
        )

        # ---------------------------------------------------------- 1-4
        filas_14 = []
        categorias_14 = []
        cumple_pct = []
        incumple_pct = []
        con_sla = 0
        for medio in medios:
            datos = cumplimiento[medio.id]
            evaluados = datos["cumple"] + datos["incumple"]
            con_sla += evaluados
            if not evaluados:
                continue
            pc = datos["cumple"] / float(evaluados) * 100.0
            pi = 100.0 - pc
            categorias_14.append(medio.display_name)
            cumple_pct.append(pc)
            incumple_pct.append(pi)
            filas_14.append(
                [
                    _celda(medio.display_name, "text-left", True),
                    _celda(NUM(datos["cumple"])),
                    _celda(NUM(datos["incumple"])),
                    _celda(NUM(pc, 2) + " %"),
                ]
            )
        tabla_14 = _tabla(
            [("Medio", "text-left"), ("Cumple", "text-center"),
             ("Incumple", "text-center"), ("% Cumplimiento", "text-center")],
            filas_14,
            [_celda("TOTAL", "text-left", True),
             _celda(NUM(sum(c["cumple"] for c in cumplimiento.values())), "text-center", True),
             _celda(NUM(sum(c["incumple"] for c in cumplimiento.values())), "text-center", True),
             _celda(
                 NUM(
                     (sum(c["cumple"] for c in cumplimiento.values()) / float(con_sla) * 100.0)
                     if con_sla else 0.0, 2
                 ) + " %", "text-center", True)],
        ) if filas_14 else None
        grafico_14 = ch.barras_apiladas(
            categorias_14,
            [("CUMPLIMIENTO", cumple_pct), ("INCUMPLIMIENTO", incumple_pct)],
            alto=215,
            titulo=f"Distribución cumplimiento. Acumulado {anio}",
        ) if categorias_14 else None
        grafico_14b = self._grafico_cumplimiento_mensual(
            medios, cumplimiento_mes, anio
        )
        cuadro_14 = self._cuadro(
            "1-4", "01 - Contactos",
            "Distribución de cumplimiento por medio acumulado y mensual",
            f"Acumulado {anio}",
            tabla=tabla_14,
            graficos=[g for g in (grafico_14, grafico_14b) if g],
            leyenda=self._leyenda_si_falta(
                (con_sla / float(total_anio) * 100.0) if total_anio else 0.0,
                "No se puede calcular el cumplimiento de todos los contactos.",
                "Requiere la fecha y hora de respuesta de cada contacto y el plazo "
                "comprometido por medio en Reclamos → Configuración → Plazos de "
                "respuesta (AAU001).",
            ),
        )

        # ------------------------------------------------- 1-5 ... (por medio)
        cuadros_medio = []
        numero = 5
        indice_mes = int(self.mes) - 1
        for medio in medios:
            contactos_mes = por_medio[medio.id][indice_mes]
            if not contactos_mes:
                continue
            valores = [resp_mes[medio.id][clave] for clave, _ in BUCKETS_RESPUESTA]
            total_fila = sum(valores)
            tabla = _tabla(
                [("Medio", "text-left")]
                + [(etiqueta, "text-center") for _c, etiqueta in BUCKETS_RESPUESTA]
                + [("TOTAL", "text-center")],
                [[
                    _celda(medio.display_name, "text-left", True),
                ] + [
                    _celda(NUM(v)) for v in valores
                ] + [
                    _celda(NUM(total_fila), "text-center", True),
                ]],
                ancho_col0="30%",
            )
            pct = [
                (v / float(total_fila) * 100.0) if total_fila else 0.0 for v in valores
            ]
            grafico = ch.barras(
                [(etiqueta, p) for (clave, etiqueta), p in zip(BUCKETS_RESPUESTA, pct)],
                alto=175, color=ch.PALETA[3], sufijo="%",
                titulo=f"Distribución porcentual tiempos de respuesta {medio.display_name}",
            ) if total_fila else None
            cuadros_medio.append(
                self._cuadro(
                    f"1-{numero}", "01 - Contactos",
                    f"Tiempos de respuesta {medio.code} -{medio.name}",
                    f"{MESES[indice_mes]} {anio}",
                    tabla=tabla,
                    graficos=[grafico] if grafico else [],
                    leyenda=self._leyenda_si_falta(
                        (total_fila / float(contactos_mes) * 100.0)
                        if contactos_mes else 0.0,
                        "Sin datos suficientes para este medio.",
                        f"{NUM(total_fila)} de {NUM(contactos_mes)} contactos del medio "
                        "en el mes tienen tiempo de respuesta medido.",
                    ),
                )
            )
            numero += 1

        paginas = [[cuadro_11], [cuadro_12], [cuadro_13], [cuadro_14]]
        for i in range(0, len(cuadros_medio), 2):
            paginas.append(cuadros_medio[i:i + 2])
        documento = self._armar_documento(self._portada(), paginas)
        documento["resumen"] = {
            "total_periodo": total_periodo,
            "total_anio": total_anio,
            "medios": len(medios_con_datos),
        }
        return documento

    # ------------------------------------------------------- analisis 1-1
    def _analisis_evolucion(self, total_mes, total_anio, anio):
        if not total_anio:
            return None
        partes = []
        activos = [(MESES[i], v) for i, v in enumerate(total_mes) if v]
        if activos:
            partes.append(
                "En %s se registraron %s contactos; el acumulado del año %s es de "
                "%s." % (
                    self._etiqueta_periodo(),
                    NUM(total_mes[int(self.mes) - 1]),
                    anio, NUM(total_anio),
                )
            )
            maximo = max(activos, key=lambda par: par[1])
            minimo = min(activos, key=lambda par: par[1])
            if maximo[1] != minimo[1]:
                partes.append(
                    "El mes de mayor volumen es %s (%s) y el de menor, %s (%s)."
                    % (maximo[0], NUM(maximo[1]), minimo[0], NUM(minimo[1]))
                )
        return " ".join(partes)

    def _analisis_por_medio(self, medios, por_medio, total_anio):
        if not total_anio:
            return None
        ordenados = sorted(
            ((m, sum(por_medio[m.id])) for m in medios),
            key=lambda par: par[1], reverse=True,
        )
        ordenados = [par for par in ordenados if par[1]]
        if not ordenados:
            return None
        primero, segundo = ordenados[0], (ordenados[1] if len(ordenados) > 1 else None)
        texto = (
            "%s concentra %s contactos (%s %% del año)"
            % (primero[0].display_name, NUM(primero[1]),
               NUM(primero[1] / float(total_anio) * 100.0, 2))
        )
        if segundo:
            acumulado = (primero[1] + segundo[1]) / float(total_anio) * 100.0
            texto += (
                "; con %s (%s %%) suman %s %% del total"
                % (segundo[0].display_name,
                   NUM(segundo[1] / float(total_anio) * 100.0, 2),
                   NUM(acumulado, 2))
            )
        return texto + "."

    def _grafico_cumplimiento_mensual(self, medios, cumplimiento_mes, anio):
        ordenados = sorted(
            medios, key=lambda m: -sum(d["total"] for d in cumplimiento_mes[m.id])
        )
        series = []
        for medio in ordenados:
            if not sum(d["total"] for d in cumplimiento_mes[medio.id]):
                continue
            valores = [
                (d["cumple"] / float(d["total"]) * 100.0) if d["total"] else 0.0
                for d in cumplimiento_mes[medio.id]
            ]
            series.append((medio.display_name, valores))
            if len(series) >= 5:
                break
        if not series:
            return None
        return ch.lineas(
            series, MESES_CORTOS, alto=200,
            titulo="Evolución mensual del cumplimiento por tipo de medio",
        )

    # ============================================== AAU002 - INTERVENCIONES
    def _clasificacion(self, reclamo):
        """Nombre de la intervención: el detalle y, si no hay, el subtipo."""
        detalle = reclamo.get("detail_id")
        if detalle:
            return detalle[1]
        subtipo = reclamo.get("subtype_id")
        return subtipo[1] if subtipo else "Sin clasificar"

    def _datos_aau002(self):
        self.ensure_one()
        anio = self.anio
        desde_p, hasta_p = self._periodo()
        reclamos = self._reclamos_anio()

        meses_con_datos = sorted({r["claim_date"].month for r in reclamos})
        # Clasificacion de intervenciones
        por_tipo = {}
        for reclamo in reclamos:
            clave = self._clasificacion(reclamo)
            fila = por_tipo.setdefault(
                clave, {"meses": {m: 0 for m in meses_con_datos}, "total": 0,
                        "tipo": (reclamo.get("claim_type_id") or [0, "Sin tipo"])[1]}
            )
            fila["meses"][reclamo["claim_date"].month] += 1
            fila["total"] += 1

        total_mes = {m: 0 for m in meses_con_datos}
        for reclamo in reclamos:
            total_mes[reclamo["claim_date"].month] += 1
        total_anio = len(reclamos)
        total_periodo = sum(
            1 for r in reclamos if r["claim_date"].month == int(self.mes)
        )

        # Grúa: el reclamo tiene prestador, tipo de grúa u horas de grúa.
        def es_grua(reclamo):
            return bool(
                (reclamo.get("sin_transportista") or "").strip()
                or reclamo.get("crane_type_id")
                or (reclamo.get("sin_hora_grua") or "").strip()
                or (reclamo.get("crane_time_out") or "").strip()
            )

        gruas = [r for r in reclamos if es_grua(r)]
        prestadores = {}
        for reclamo in gruas:
            nombre = normalizar_prestador(reclamo.get("sin_transportista"))
            clave = nombre or "Sin prestador asignado"
            fila = prestadores.setdefault(
                clave, {"meses": {m: 0 for m in meses_con_datos}, "total": 0}
            )
            fila["meses"][reclamo["claim_date"].month] += 1
            fila["total"] += 1

        por_tipo_grua = {"Liviana": {m: 0 for m in meses_con_datos},
                         "Pesada": {m: 0 for m in meses_con_datos},
                         "Sin definir": {m: 0 for m in meses_con_datos}}
        con_tipo_grua = 0
        for reclamo in gruas:
            tipo = reclamo.get("crane_type_id")
            clave = tipo[1] if tipo else "Sin definir"
            clave = clave.capitalize() if clave.lower() in ("liviana", "pesada") else clave
            if clave not in por_tipo_grua:
                por_tipo_grua[clave] = {m: 0 for m in meses_con_datos}
            por_tipo_grua[clave][reclamo["claim_date"].month] += 1
            if tipo:
                con_tipo_grua += 1

        # ---------------------------------------------------------- 1-1
        orden = sorted(por_tipo.items(), key=lambda par: par[1]["total"], reverse=True)
        filas_11 = []
        for nombre, datos in orden:
            filas_11.append(
                [_celda(nombre, "text-left", True)]
                + [_celda(NUM(datos["meses"][m])) for m in meses_con_datos]
                + [_celda(NUM(datos["total"]), "text-center", True)]
            )
        pie_11 = (
            [_celda("TOTAL", "text-left", True)]
            + [_celda(NUM(total_mes[m]), "text-center", True) for m in meses_con_datos]
            + [_celda(NUM(total_anio), "text-center", True)]
        )
        tabla_11 = _tabla(
            [("Intervención", "text-left")]
            + [(MESES[m - 1], "text-center") for m in meses_con_datos]
            + [("Total", "text-center")],
            filas_11, pie_11,
        )
        grafico_11 = ch.barras(
            [(nombre, datos["total"]) for nombre, datos in orden],
            alto=235, color=ch.PALETA[0],
            titulo=f"Distribución de Intervenciones. Acumulado {anio}",
        )
        cuadro_11 = self._cuadro(
            "1-1", "01 - Intervenciones", "Total de Intervenciones Acumuladas",
            f"Acumulado {anio}",
            tabla=tabla_11,
            graficos=[grafico_11],
            analisis=self._analisis_intervenciones(orden, total_anio),
            leyenda=None if total_anio else self._leyenda(
                0.0, "Sin datos suficientes: no hay intervenciones en el año.",
            ),
        )

        # ---------------------------------------------------------- 1-2
        series_12 = []
        for nombre, datos in orden[:8]:
            series_12.append(
                (nombre, [datos["meses"][m] for m in meses_con_datos])
            )
        grafico_12a = ch.barras_apiladas(
            [MESES[m - 1] for m in meses_con_datos], series_12,
            alto=235, porcentaje=False,
            titulo=f"Distribución mensual de intervenciones por tipo. {anio}",
        ) if series_12 else None
        tipos = {}
        for reclamo in reclamos:
            tipo = (reclamo.get("claim_type_id") or [0, "Sin tipo"])[1]
            tipos[tipo] = tipos.get(tipo, 0) + 1
        grafico_12b = ch.torta(
            list(tipos.items()), alto=235,
            titulo=f"Distribución de intervenciones por tipo. Acumulado {anio}",
        ) if tipos else None
        cuadro_12 = self._cuadro(
            "1-2", "01 - Intervenciones", "Distribución de Intervenciones",
            f"Acumulado {anio}",
            graficos=[g for g in (grafico_12a, grafico_12b) if g],
            analisis=self._analisis_distribucion(tipos, total_anio),
        )

        # ---------------------------------------------------------- 2-1
        orden_prestadores = sorted(
            prestadores.items(), key=lambda par: par[1]["total"], reverse=True
        )
        filas_21 = []
        for nombre, datos in orden_prestadores:
            filas_21.append(
                [_celda(nombre, "text-left", True)]
                + [_celda(NUM(datos["meses"][m])) for m in meses_con_datos]
                + [_celda(NUM(datos["total"]), "text-center", True)]
            )
        pie_21 = (
            [_celda("Total", "text-left", True)]
            + [_celda(NUM(sum(d["meses"][m] for d in prestadores.values())), "text-center", True)
               for m in meses_con_datos]
            + [_celda(NUM(sum(d["total"] for d in prestadores.values())), "text-center", True)]
        )
        tabla_21 = _tabla(
            [("Prestador", "text-left")]
            + [(MESES[m - 1], "text-center") for m in meses_con_datos]
            + [("Total", "text-center")],
            filas_21, pie_21,
        ) if filas_21 else None
        con_prestador = sum(
            1 for r in gruas if (r.get("sin_transportista") or "").strip()
        )
        carga_prestador = (
            con_prestador / float(len(gruas)) * 100.0 if gruas else 0.0
        )
        cuadro_21 = self._cuadro(
            "2-1", "02 - Servicio de Grúas y Remolques",
            "Servicio de Grúas y Remolques",
            f"Acumulado {anio}",
            tabla=tabla_21,
            analisis=(
                f"Se registraron {NUM(len(gruas))} servicios de grúa o remolque en el "
                f"año, con {NUM(con_prestador)} prestadores identificados."
                if gruas else None
            ),
            leyenda=self._leyenda_si_falta(
                carga_prestador,
                "El cuadro por prestador queda incompleto.",
                f"{NUM(con_prestador)} de {NUM(len(gruas))} servicios del año tienen "
                "el prestador cargado en el campo Transportista del reclamo.",
            ),
        )

        # ---------------------------------------------------------- 2-2
        filas_22 = []
        for nombre, meses in por_tipo_grua.items():
            total = sum(meses.values())
            if not total:
                continue
            filas_22.append(
                [_celda(nombre, "text-left", True)]
                + [_celda(NUM(meses[m])) for m in meses_con_datos]
                + [_celda(NUM(total), "text-center", True)]
            )
        tabla_22 = _tabla(
            [("Prestador", "text-left")]
            + [(MESES[m - 1], "text-center") for m in meses_con_datos]
            + [("Total", "text-center")],
            filas_22,
            [_celda("Total", "text-left", True)]
            + [_celda(NUM(sum(d.get(m, 0) for d in por_tipo_grua.values())), "text-center", True)
               for m in meses_con_datos]
            + [_celda(NUM(len(gruas)), "text-center", True)],
        ) if filas_22 else None
        carga_tipo = (con_tipo_grua / float(len(gruas)) * 100.0) if gruas else 0.0
        cuadro_22 = self._cuadro(
            "2-2", "02 - Servicio de Grúas y Remolques",
            "Prestadores distribuidos entre grúas livianas y pesadas",
            f"Acumulado {anio}",
            tabla=tabla_22,
            leyenda=self._leyenda_si_falta(
                carga_tipo,
                "Falta el tipo de grúa en parte de los servicios.",
                f"{NUM(con_tipo_grua)} de {NUM(len(gruas))} servicios del año tienen "
                "el tipo de grúa cargado.",
            ),
        )

        # ---------------------------------------------- 2-3 y 2-4 (del mes)
        del desde_p, hasta_p
        asistencia = {}
        medidos = 0
        sin_medir = 0
        for reclamo in gruas:
            if reclamo["claim_date"].month != int(self.mes):
                continue
            inicio = _hora_a_minutos(
                reclamo.get("sin_hora_novedad") or reclamo.get("sin_hora")
            )
            llegada = _hora_a_minutos(reclamo.get("sin_hora_grua"))
            minutos = _minutos_entre(inicio, llegada)
            if minutos is None:
                sin_medir += 1
                continue
            medidos += 1
            nombre = normalizar_prestador(reclamo.get("sin_transportista")) \
                or "Sin prestador asignado"
            fila = asistencia.setdefault(
                nombre, {clave: 0 for clave, _ in BUCKETS_ASISTENCIA}
            )
            fila[_bucket_asistencia(minutos)] += 1

        filas_23 = []
        filas_24 = []
        for nombre, datos in sorted(
            asistencia.items(), key=lambda par: -sum(par[1].values())
        ):
            total = sum(datos.values())
            filas_23.append(
                [_celda(nombre, "text-left", True)]
                + [_celda(NUM(datos[clave])) for clave, _ in BUCKETS_ASISTENCIA]
                + [_celda(NUM(total), "text-center", True)]
            )
            filas_24.append(
                [_celda(nombre, "text-left", True)]
                + [_celda(NUM(datos[clave] / float(total) * 100.0, 2) if total else "0,00")
                   for clave, _ in BUCKETS_ASISTENCIA]
            )
        tabla_23 = _tabla(
            [("Prestador", "text-left")]
            + [(ASISTENCIA_CORTO[clave], "text-center") for clave, _ in BUCKETS_ASISTENCIA]
            + [("Total", "text-center")],
            filas_23,
            [_celda("TOTAL", "text-left", True)]
            + [_celda(NUM(sum(d[clave] for d in asistencia.values())), "text-center", True)
               for clave, _ in BUCKETS_ASISTENCIA]
            + [_celda(NUM(medidos), "text-center", True)],
        ) if filas_23 else None
        tabla_24 = _tabla(
            [("Prestador", "text-left")]
            + [(ASISTENCIA_CORTO[clave], "text-center") for clave, _ in BUCKETS_ASISTENCIA],
            filas_24,
            [_celda("TOTAL", "text-left", True)]
            + [_celda(
                NUM(
                    (sum(d[clave] for d in asistencia.values()) / float(medidos) * 100.0)
                    if medidos else 0.0, 2
                ), "text-center", True)
               for clave, _ in BUCKETS_ASISTENCIA],
        ) if filas_24 else None
        carga_asistencia = (
            medidos / float(medidos + sin_medir) * 100.0 if (medidos + sin_medir) else 0.0
        )
        cuadro_23 = self._cuadro(
            "2-3", "02 - Servicio de Grúas y Remolques", "Tiempo de Asistencia",
            self._etiqueta_periodo(),
            tabla=tabla_23,
            leyenda=self._leyenda_si_falta(
                carga_asistencia,
                "No se puede medir el tiempo de asistencia de todos los servicios.",
                f"{NUM(medidos)} de {NUM(medidos + sin_medir)} servicios del mes "
                "tienen hora de novedad y hora de llegada de la grúa.",
            ),
        )
        categorias_25 = [nombre for nombre, _d in sorted(
            asistencia.items(), key=lambda par: -sum(par[1].values())
        )]
        grafico_25 = ch.barras_apiladas(
            categorias_25,
            [
                (ASISTENCIA_CORTO[clave],
                 [asistencia[c][clave] for c in categorias_25])
                for clave, etiqueta in BUCKETS_ASISTENCIA
            ],
            alto=230,
            titulo=f"Distribución Tiempos de Asistencia por Prestador. "
                   f"{self._etiqueta_periodo()}",
        ) if categorias_25 else None
        cuadro_24 = self._cuadro(
            "2-4", "02 - Servicio de Grúas y Remolques",
            "Tiempo Porcentual de Asistencias",
            self._etiqueta_periodo(),
            tabla=tabla_24,
            leyenda=self._leyenda_si_falta(
                carga_asistencia,
                "No se puede calcular el porcentaje dentro de tiempo de todos los "
                "servicios.",
                f"{NUM(medidos)} de {NUM(medidos + sin_medir)} servicios del mes "
                "tienen las horas necesarias.",
            ),
        )
        cuadro_25 = self._cuadro(
            "2-5", "02 - Servicio de Grúas y Remolques",
            "Distribución Tiempos de Asistencias por Prestador",
            self._etiqueta_periodo(),
            graficos=[grafico_25] if grafico_25 else [],
            leyenda=None if grafico_25 else self._leyenda(
                0.0, "Sin datos suficientes para el gráfico por prestador.",
                "Se necesitan las horas de novedad y de llegada de la grúa en los "
                "servicios del mes.",
            ),
        )

        # ---------------------------------------------------------- 2-6
        proveedores = self.env["cda.claim.crane.provider"].search([], order="name")
        filas_26 = []
        for proveedor in proveedores:
            filas_26.append(
                [
                    _celda(proveedor.tipo_servicio or "", "text-left"),
                    _celda(proveedor.ruta or "", "text-center"),
                    _celda(proveedor.tramo_desde or "", "text-center"),
                    _celda(proveedor.tramo_hasta or "", "text-center"),
                    _celda(proveedor.name, "text-left", True),
                    _celda(proveedor.crane_type_id.name or "", "text-center"),
                    _celda(self._fecha(proveedor.convenio_desde), "text-center"),
                    _celda(self._fecha(proveedor.convenio_hasta), "text-center"),
                    _celda(self._fecha(proveedor.fecha_contrato), "text-center"),
                    _celda(proveedor.orden_compra or "", "text-center"),
                    _celda(proveedor.estado_pago or "", "text-center"),
                ]
            )
        tabla_26 = _tabla(
            [
                ("Tipo de Servicio", "text-left"),
                ("Ruta", "text-center"),
                ("Tramo desde", "text-center"),
                ("Tramo hasta", "text-center"),
                ("Nombre del Prestador", "text-left"),
                ("Grúa", "text-center"),
                ("Convenio desde", "text-center"),
                ("Convenio hasta", "text-center"),
                ("Fecha de Contrato", "text-center"),
                ("N° Orden de Compra", "text-center"),
                ("Estado de Pago", "text-center"),
            ],
            filas_26,
        ) if filas_26 else None
        cuadro_26 = self._cuadro(
            "2-6", "02 - Servicio de Grúas y Remolques",
            "Cuadro de Prestadores de Servicios según acuerdos",
            None,
            tabla=tabla_26,
            leyenda=None if filas_26 else self._leyenda(
                0.0,
                "No hay prestadores de grúa cargados.",
                "Se cargan en Reclamos → Configuración → Prestadores de grúa.",
            ),
        )

        paginas = [
            [cuadro_11],
            [cuadro_12],
            [cuadro_21, cuadro_22, cuadro_23],
            [cuadro_24, cuadro_25],
            [cuadro_26],
        ]
        documento = self._armar_documento(self._portada(), paginas)
        documento["resumen"] = {
            "total_periodo": total_periodo,
            "total_anio": total_anio,
            "gruas": len(gruas),
        }
        return documento

    @staticmethod
    def _fecha(valor):
        return valor.strftime("%d/%m/%Y") if valor else ""

    def _analisis_intervenciones(self, orden, total_anio):
        if not total_anio or not orden:
            return None
        principales = orden[:3]
        detalle = ", ".join(
            "%s (%s %%)" % (
                nombre, NUM(datos["total"] / float(total_anio) * 100.0, 2)
            )
            for nombre, datos in principales
        )
        return (
            "Sobre %s intervenciones del año, las más frecuentes son %s."
            % (NUM(total_anio), detalle)
        )

    def _analisis_distribucion(self, tipos, total_anio):
        if not total_anio or not tipos:
            return None
        ordenados = sorted(tipos.items(), key=lambda par: par[1], reverse=True)
        detalle = ", ".join(
            "%s: %s (%s %%)" % (nombre, NUM(cantidad),
                                NUM(cantidad / float(total_anio) * 100.0, 2))
            for nombre, cantidad in ordenados
        )
        return f"Distribución por tipo de reclamo: {detalle}."

    # ------------------------------------------------------------ REPORTE
    def _datos(self):
        self.ensure_one()
        if self.tipo == "aau002":
            return self._datos_aau002()
        return self._datos_aau001()

    def action_generar(self):
        self.ensure_one()
        if not (1 <= int(self.mes or 0) <= 12):
            raise UserError("Elegí un mes entre enero y diciembre.")
        reclamos = self._reclamos_periodo()
        if not reclamos:
            desde, hasta = self._periodo()
            raise UserError(
                "No hay reclamos cargados entre el %s y el %s. Elegí otro período."
                % (desde.strftime("%d/%m/%Y"), hasta.strftime("%d/%m/%Y"))
            )
        xmlid = (
            "cda_claims.action_report_cda_claim_aau001"
            if self.tipo == "aau001"
            else "cda_claims.action_report_cda_claim_aau002"
        )
        return self.env.ref(xmlid).report_action(self)
