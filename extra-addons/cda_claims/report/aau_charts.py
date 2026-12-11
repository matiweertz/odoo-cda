"""Graficos SVG para los informes AAU001 y AAU002.

wkhtmltopdf no ejecuta JavaScript, asi que los graficos del informe (barras,
lineas y tortas) se dibujan en Python como SVG inline y el template solo los
inserta. Devuelven markupsafe.Markup: con t-out un Markup no se escapa y el SVG
llega al PDF tal cual.

Las funciones son puras: reciben listas de etiquetas y valores y devuelven el
SVG ya dimensionado para una hoja A4 horizontal.
"""

import math
from html import escape

from markupsafe import Markup

PALETA = [
    "#273F4F",
    "#537188",
    "#8FA9B8",
    "#B8860B",
    "#A0522D",
    "#6B8E23",
    "#7B68A6",
    "#C2D0D8",
]

FUENTE = "Helvetica, Arial, sans-serif"


def _num(valor, decimales=0):
    """Formatea un numero al estilo del informe: miles con punto, decimal con coma."""
    if valor is None:
        return ""
    texto = "{:,.{d}f}".format(float(valor), d=decimales)
    return texto.replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")


def _corta(texto, largo=22):
    texto = str(texto or "")
    return texto if len(texto) <= largo else texto[: largo - 1] + "\u2026"


def _escala(valor_max, divisiones=4):
    """Devuelve (tope, paso) redondeados para el eje Y."""
    if valor_max <= 0:
        return 1.0, 0.2
    bruto = float(valor_max) / divisiones
    magnitud = 10 ** math.floor(math.log10(bruto)) if bruto > 0 else 1
    paso = magnitud * 10
    for candidato in (1, 2, 5, 10):
        if bruto <= candidato * magnitud:
            paso = candidato * magnitud
            break
    tope = math.ceil(valor_max / paso) * paso
    return tope, paso


def _grilla(m_izq, ancho, m_sup, plot_h, tope, paso, sufijo=""):
    """Lineas horizontales y etiquetas del eje Y, cada 'paso' unidades."""
    divisiones = max(int(round(tope / paso)) if paso else 4, 1)
    partes = []
    for i in range(divisiones + 1):
        y = m_sup + plot_h - plot_h * i / float(divisiones)
        valor = paso * i
        partes.append(
            '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#D7DEE3" '
            'stroke-width="1"/>' % (m_izq, y, ancho, y)
        )
        partes.append(
            '<text x="%.1f" y="%.1f" font-size="8" text-anchor="end" '
            'fill="#537188">%s%s</text>'
            % (m_izq - 5, y + 3, _num(valor), sufijo)
        )
    return "".join(partes)


def _svg(ancho, alto, contenido, titulo=None):
    partes = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" font-family="%s">' % (ancho, alto, ancho, alto, FUENTE)
    ]
    if titulo:
        partes.append(
            '<text x="%d" y="14" font-size="11" font-weight="bold" '
            'text-anchor="middle" fill="#273F4F">%s</text>'
            % (ancho // 2, escape(titulo))
        )
    partes.append(contenido)
    partes.append("</svg>")
    return Markup("".join(partes))


def _leyenda(items, x, y, ancho_total=1000, por_fila=4):
    """Dibuja la leyenda de colores y devuelve (svg, alto_ocupado)."""
    partes = []
    ancho_col = ancho_total / por_fila
    for i, (etiqueta, color) in enumerate(items):
        fila, col = divmod(i, por_fila)
        cx = x + col * ancho_col
        cy = y + fila * 16
        partes.append(
            '<rect x="%.1f" y="%.1f" width="9" height="9" fill="%s"/>'
            % (cx, cy - 8, color)
        )
        partes.append(
            '<text x="%.1f" y="%.1f" font-size="8.5" fill="#273F4F">%s</text>'
            % (cx + 13, cy, escape(_corta(etiqueta, 26)))
        )
    filas = math.ceil(len(items) / por_fila) if items else 0
    return "".join(partes), filas * 16


def barras(datos, ancho=1000, alto=250, titulo=None, color=None, sufijo=""):
    """Barras verticales. datos = [(etiqueta, valor), ...]."""
    datos = [(str(e), float(v or 0)) for e, v in datos]
    if not datos:
        return Markup("")
    color = color or PALETA[0]
    m_izq, m_der, m_sup, m_inf = 52, 14, 26, 74
    plot_w = ancho - m_izq - m_der
    plot_h = alto - m_sup - m_inf
    valor_max = max([v for _, v in datos] + [0])
    tope, paso = _escala(valor_max)

    partes = [_grilla(m_izq, ancho - m_der, m_sup, plot_h, tope, paso)]
    partes.append(
        '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#537188" '
        'stroke-width="1"/>' % (m_izq, m_sup + plot_h, ancho - m_der, m_sup + plot_h)
    )

    paso_x = plot_w / float(len(datos))
    ancho_barra = min(paso_x * 0.62, 46)
    for i, (etiqueta, valor) in enumerate(datos):
        cx = m_izq + paso_x * i + paso_x / 2.0
        altura = (valor / tope) * plot_h if tope else 0
        y = m_sup + plot_h - altura
        partes.append(
            '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>'
            % (cx - ancho_barra / 2.0, y, ancho_barra, altura, color)
        )
        if valor:
            partes.append(
                '<text x="%.1f" y="%.1f" font-size="8" text-anchor="middle" '
                'fill="#273F4F">%s%s</text>'
                % (cx, y - 3, _num(valor), escape(sufijo))
            )
        partes.append(
            '<text x="%.1f" y="%.1f" font-size="8" text-anchor="end" '
            'fill="#273F4F" transform="rotate(-32 %.1f %.1f)">%s</text>'
            % (cx + 2, m_sup + plot_h + 12, cx + 2, m_sup + plot_h + 12,
               escape(_corta(etiqueta)))
        )
    return _svg(ancho, alto, "".join(partes), titulo)


def lineas(series, x_etiquetas, ancho=1000, alto=250, titulo=None):
    """Lineas multiples. series = [(nombre, [valores]), ...]."""
    if not series:
        return Markup("")
    m_izq, m_der, m_sup, m_inf = 52, 14, 26, 52
    plot_w = ancho - m_izq - m_der
    plot_h = alto - m_sup - m_inf
    valor_max = max([v for _, vals in series for v in vals] + [0])
    tope, paso = _escala(valor_max, 4)

    partes = [_grilla(m_izq, ancho - m_der, m_sup, plot_h, tope, paso)]

    n = max(len(x_etiquetas), 1)
    def px(i):
        return m_izq + (plot_w * i / float(n - 1) if n > 1 else plot_w / 2.0)

    def py(valor):
        return m_sup + plot_h - (valor / tope) * plot_h if tope else m_sup + plot_h

    for idx, (nombre, valores) in enumerate(series):
        color = PALETA[idx % len(PALETA)]
        puntos = " ".join(
            "%.1f,%.1f" % (px(i), py(v)) for i, v in enumerate(valores)
        )
        partes.append(
            '<polyline points="%s" fill="none" stroke="%s" stroke-width="1.8"/>'
            % (puntos, color)
        )
        for i, v in enumerate(valores):
            partes.append(
                '<circle cx="%.1f" cy="%.1f" r="2.6" fill="%s"/>' % (px(i), py(v), color)
            )
            if v:
                partes.append(
                    '<text x="%.1f" y="%.1f" font-size="7.5" text-anchor="middle" '
                    'fill="#273F4F">%s</text>' % (px(i), py(v) - 6, _num(v))
                )

    for i, etiqueta in enumerate(x_etiquetas):
        partes.append(
            '<text x="%.1f" y="%.1f" font-size="8" text-anchor="middle" '
            'fill="#273F4F">%s</text>'
            % (px(i), m_sup + plot_h + 14, escape(str(etiqueta)))
        )

    leyenda, alto_leyenda = _leyenda(
        [(nombre, PALETA[i % len(PALETA)]) for i, (nombre, _v) in enumerate(series)],
        m_izq, alto - 6, ancho - m_izq - m_der, por_fila=4,
    )
    return _svg(ancho, alto, "".join(partes) + leyenda, titulo)


def barras_apiladas(categorias, series, ancho=1000, alto=280, titulo=None,
                    porcentaje=True):
    """Barras apiladas por categoria.

    categorias: etiquetas del eje X.
    series: [(nombre, [valores...]), ...] en el orden de las categorias.
    porcentaje=True normaliza cada categoria a 100 %.
    """
    if not categorias or not series:
        return Markup("")
    m_izq, m_der, m_sup, m_inf = 52, 14, 34, 74
    plot_w = ancho - m_izq - m_der
    plot_h = alto - m_sup - m_inf
    totales = [sum(s[1][i] for s in series) or 0 for i in range(len(categorias))]
    if porcentaje:
        tope, paso = 100.0, 25.0
    else:
        tope, paso = _escala(max(totales + [0]), 4)

    partes = [
        _grilla(m_izq, ancho - m_der, m_sup, plot_h, tope, paso,
                "%" if porcentaje else "")
    ]

    paso_x = plot_w / float(len(categorias))
    ancho_barra = min(paso_x * 0.6, 44)
    for i, etiqueta in enumerate(categorias):
        cx = m_izq + paso_x * i + paso_x / 2.0
        acumulado = 0.0
        total = totales[i]
        for idx, (nombre, valores) in enumerate(series):
            valor = float(valores[i] or 0)
            if porcentaje:
                porcion = (valor / total * 100.0) if total else 0.0
            else:
                porcion = valor
            altura = (porcion / tope) * plot_h if tope else 0
            y = m_sup + plot_h - altura - acumulado
            if altura > 0:
                partes.append(
                    '<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s"/>'
                    % (cx - ancho_barra / 2.0, y, ancho_barra, altura,
                       PALETA[idx % len(PALETA)])
                )
                if porcion >= 4:
                    partes.append(
                        '<text x="%.1f" y="%.1f" font-size="7.5" '
                        'text-anchor="middle" fill="#FFFFFF">%s</text>'
                        % (cx, y + altura / 2.0 + 2.5,
                           _num(porcion, 1 if porcentaje else 0))
                    )
            acumulado += altura
        partes.append(
            '<text x="%.1f" y="%.1f" font-size="8" text-anchor="end" '
            'fill="#273F4F" transform="rotate(-32 %.1f %.1f)">%s</text>'
            % (cx + 2, m_sup + plot_h + 12, cx + 2, m_sup + plot_h + 12,
               escape(_corta(etiqueta, 20)))
        )

    leyenda, alto_leyenda = _leyenda(
        [(nombre, PALETA[i % len(PALETA)]) for i, (nombre, _v) in enumerate(series)],
        m_izq, alto - 4, ancho - m_izq - m_der, por_fila=3,
    )
    return _svg(ancho, alto, "".join(partes) + leyenda, titulo)


def torta(datos, ancho=1000, alto=240, titulo=None):
    """Torta con porcentajes. datos = [(etiqueta, valor), ...]."""
    datos = [(str(e), float(v or 0)) for e, v in datos if (v or 0) > 0]
    if not datos:
        return Markup("")
    total = sum(v for _, v in datos) or 1
    cx, cy, r = 150, alto / 2.0 + 8, min(alto / 2.0 - 22, 92)

    partes = []
    angulo = -90.0
    for idx, (etiqueta, valor) in enumerate(datos):
        barrido = valor / total * 360.0
        fin = angulo + barrido
        x1 = cx + r * math.cos(math.radians(angulo))
        y1 = cy + r * math.sin(math.radians(angulo))
        x2 = cx + r * math.cos(math.radians(fin))
        y2 = cy + r * math.sin(math.radians(fin))
        grande = 1 if barrido > 180 else 0
        color = PALETA[idx % len(PALETA)]
        if len(datos) == 1:
            partes.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>'
                          % (cx, cy, r, color))
        else:
            partes.append(
                '<path d="M %.1f %.1f L %.1f %.1f A %.1f %.1f 0 %d 1 %.1f %.1f Z" '
                'fill="%s" stroke="#FFFFFF" stroke-width="1.2"/>'
                % (cx, cy, x1, y1, r, r, grande, x2, y2, color)
            )
        angulo = fin

    # Leyenda a la derecha con porcentaje
    x_ley = cx + r + 46
    for idx, (etiqueta, valor) in enumerate(datos):
        y = 30 + idx * 17
        color = PALETA[idx % len(PALETA)]
        partes.append('<rect x="%d" y="%d" width="9" height="9" fill="%s"/>'
                      % (x_ley, y - 8, color))
        partes.append(
            '<text x="%d" y="%d" font-size="8.5" fill="#273F4F">%s (%s%%)</text>'
            % (x_ley + 13, y, escape(_corta(etiqueta, 28)),
               _num(valor / total * 100.0, 2))
        )
    return _svg(ancho, alto, "".join(partes), titulo)
