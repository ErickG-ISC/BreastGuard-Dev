"""PDF de los reportes (CU-10, ADR 0015), generado en el servidor con ReportLab (Platypus) y
DejaVu Sans (Unicode completo).

- Médica: institución, paciente (nombre y edad aproximada), fecha del estudio, clase y confianza
  del modelo, mapa de calor, BI-RADS y recomendación DE LA MÉDICA, autora, firma, id del reporte
  y fecha, y los avisos (herramienta de apoyo, prototipo de mastografía, modelo de demostración).
- Paciente: su reporte en lenguaje sencillo tal como se guardó, el mapa de calor y los avisos.

Diseño sobrio, con la marca de la app: encabezado con el escudo y la institución, bloques con
bordes finos, el nivel del resultado en un color clínico apagado y pie con "Página X de Y".

SEGURIDAD: `Paragraph` interpreta un mini-HTML. Todo texto que viene de la base se escapa con
`_t()` antes de entrar a un `Paragraph`; así un nombre con `<b>` o `&` sale literal. Los metadatos
del PDF (título, autor) no llevan datos personales.
"""

import io
import re
from datetime import UTC
from functools import lru_cache, partial
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus import Image as RLImage

from backend.app.services.reports import ReportData

FONTS = Path(__file__).resolve().parents[1] / "content" / "fonts"
CLASS_TEXT = {"normal": "Normal", "benigno": "Benigno", "maligno": "Maligno"}
STATUS_TEXT = {"completed": "Completado", "inconclusive": "No concluyente"}
IMAGE_MAX_MM = (110, 68)  # ancho, alto: el reporte típico cabe en una página
IMAGE_MAX_PX = 1024

# Paleta de la app (theme.js), en tonos apagados para impresión
MAGENTA = colors.HexColor("#A3245E")
NAVY = colors.HexColor("#1F3B57")
INK = colors.HexColor("#1F2A37")
MUTED = colors.HexColor("#5B6573")
LINE = colors.HexColor("#E4DADF")
SOFT = colors.HexColor("#FCF3F7")
PANEL = colors.HexColor("#F7F8FA")
AMBER = colors.HexColor("#B26A00")
AMBER_SOFT = colors.HexColor("#FBF4E8")
IMAGING = colors.HexColor("#0E1014")
TONES = {
    "attention": colors.HexColor("#9A4A00"),
    "benign": colors.HexColor("#1F6B5C"),
    "inconclusive": colors.HexColor("#4A5868"),
}

PAGE_W, PAGE_H = A4
MARGIN_X = 18 * mm
TOP = 30 * mm  # deja sitio al encabezado
BOTTOM = 24 * mm  # deja sitio al pie
CONTENT_W = PAGE_W - 2 * MARGIN_X


@lru_cache
def _fonts() -> tuple[str, str]:
    """Registra DejaVu una sola vez por proceso."""
    pdfmetrics.registerFont(TTFont("DejaVu", str(FONTS / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONTS / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold")
    return "DejaVu", "DejaVu-Bold"


@lru_cache
def _styles() -> dict[str, ParagraphStyle]:
    regular, bold = _fonts()

    def style(name, **kw):
        kw.setdefault("textColor", INK)
        return ParagraphStyle(name, fontName=kw.pop("font", regular), **kw)

    return {
        "title": style("title", font=bold, fontSize=17, leading=21, textColor=NAVY),
        "subtitle": style("subtitle", fontSize=9, leading=12, textColor=MUTED),
        "section": style("section", font=bold, fontSize=8.5, leading=11, textColor=MAGENTA),
        "label": style("label", fontSize=7.5, leading=9.5, textColor=MUTED),
        "value": style("value", fontSize=10, leading=13),
        "value_bold": style("value_bold", font=bold, fontSize=10, leading=13),
        "body": style("body", fontSize=10.5, leading=15.5),
        "small": style("small", fontSize=8, leading=10.5, textColor=MUTED),
        "warning": style("warning", fontSize=8.8, leading=12, textColor=colors.HexColor("#4A3000")),
        "result": style("result", font=bold, fontSize=15, leading=19),
        "birads": style(
            "birads", font=bold, fontSize=24, leading=28, textColor=NAVY, alignment=TA_CENTER
        ),
        "birads_label": style(
            "birads_label", font=bold, fontSize=7.5, leading=9, textColor=MUTED, alignment=TA_CENTER
        ),
        "patient_title": style("patient_title", font=bold, fontSize=14, leading=18),
    }


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _t(value) -> str:
    """Texto de la base, escapado para Paragraph (nunca se interpreta como marcado)."""
    # Sin caracteres de control (un byte nulo o un salto de página romperían el documento)
    return escape(_CONTROL.sub(" ", str(value)))


def _date(moment) -> str:
    return moment.astimezone(UTC).strftime("%d/%m/%Y %H:%M UTC")


def _reduced(png: bytes) -> Image.Image:
    """El mapa de una mastografía mide hasta 2048 px; a 120 mm bastan 1024 px (> 200 dpi).

    Reducirlo antes de incrustarlo baja la memoria y el tamaño del PDF (ADR 0015).
    """
    with Image.open(io.BytesIO(png)) as source:
        image = source.convert("RGB")
    image.thumbnail((IMAGE_MAX_PX, IMAGE_MAX_PX), Image.Resampling.LANCZOS)
    return image


def _tone(data: ReportData, level: str | None = None) -> colors.Color:
    """Color del nivel. Sin nivel guardado (PDF de la médica), se deduce del análisis."""
    if level is None:
        if data.analysis_status == "inconclusive" or data.predicted_class == "normal":
            level = "inconclusive"  # "el modelo nunca tranquiliza"
        elif data.predicted_class == "maligno":
            level = "attention"
        else:
            level = "benign"
    return TONES.get({"benign_pattern": "benign", "no_findings": "benign"}.get(level, level), MUTED)


# --- Encabezado, pie y número de páginas -----------------------------------------------------
def _shield(c: canvas.Canvas, x: float, y: float, size: float) -> None:
    """Escudo con el lazo (el mismo dibujo que BrandMark.jsx), en vectores. (x, y) = esquina sup."""
    s = size / 32

    def pt(px, py):
        return x + px * s, y - py * s

    path = c.beginPath()
    path.moveTo(*pt(16, 1.8))
    path.lineTo(*pt(27.6, 6.2))
    path.lineTo(*pt(27.6, 14.8))
    path.curveTo(*pt(27.6, 22.4), *pt(22.6, 27.6), *pt(16, 30.2))
    path.curveTo(*pt(9.4, 27.6), *pt(4.4, 22.4), *pt(4.4, 14.8))
    path.lineTo(*pt(4.4, 6.2))
    path.close()
    c.setFillColor(MAGENTA)
    c.drawPath(path, stroke=0, fill=1)
    c.setStrokeColor(colors.white)
    c.setLineWidth(2.3 * s)
    c.setLineCap(1)
    c.setLineJoin(1)
    for side in (-1, 1):
        ribbon = c.beginPath()
        ribbon.moveTo(*pt(16, 9.2))
        ribbon.curveTo(
            *pt(16 + 2.5 * side, 9.2), *pt(16 + 3.8 * side, 11.2), *pt(16 + 3.1 * side, 13.3)
        )
        ribbon.lineTo(*pt(16 - 2.8 * side, 22.9))
        c.drawPath(ribbon, stroke=1, fill=0)


def _decorate(data: ReportData, c: canvas.Canvas, doc) -> None:
    regular, bold = _fonts()
    c.saveState()
    top = PAGE_H - 12 * mm
    _shield(c, MARGIN_X, top + 2.5 * mm, 9 * mm)
    c.setFont(bold, 12)
    c.setFillColor(MAGENTA)
    c.drawString(MARGIN_X + 11 * mm, top - 3.6 * mm, "Breast")
    c.setFillColor(NAVY)
    c.drawString(
        MARGIN_X + 11 * mm + pdfmetrics.stringWidth("Breast", bold, 12), top - 3.6 * mm, "Guard"
    )
    c.setFont(regular, 8.5)
    c.setFillColor(MUTED)
    institution = data.institution
    max_w = CONTENT_W * 0.55
    while institution and pdfmetrics.stringWidth(institution, regular, 8.5) > max_w:
        institution = institution[:-2] + "…"
    c.drawRightString(PAGE_W - MARGIN_X, top - 1.2 * mm, institution)
    c.setFont(regular, 7)
    c.drawRightString(PAGE_W - MARGIN_X, top - 4.8 * mm, "Herramienta de apoyo al diagnóstico")
    c.setStrokeColor(MAGENTA)
    c.setLineWidth(0.8)
    c.line(MARGIN_X, top - 8 * mm, PAGE_W - MARGIN_X, top - 8 * mm)

    # Pie: id, fecha y el aviso (el "Página X de Y" lo pone _NumberedCanvas)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.5)
    c.line(MARGIN_X, 17 * mm, PAGE_W - MARGIN_X, 17 * mm)
    c.setFont(regular, 7)
    c.setFillColor(MUTED)
    c.drawString(MARGIN_X, 12.5 * mm, f"Reporte {data.report_id} · emitido {_date(data.issued_at)}")
    c.drawString(MARGIN_X, 9 * mm, data.warnings[0])
    c.restoreState()


class _NumberedCanvas(canvas.Canvas):
    """Dos pasadas: al guardar ya se conoce el total y cada página dice "Página X de Y"."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._pages: list[dict] = []

    def showPage(self) -> None:  # noqa: N802 (API de ReportLab)
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._pages)
        regular, _ = _fonts()
        for state in self._pages:
            self.__dict__.update(state)
            self.setFont(regular, 7)
            self.setFillColor(MUTED)
            self.drawRightString(
                PAGE_W - MARGIN_X, 12.5 * mm, f"Página {self._pageNumber} de {total}"
            )
            super().showPage()
        super().save()


# --- Bloques ---------------------------------------------------------------------------------
class _ConfidenceBar(Flowable):
    """Barra discreta con la confianza del modelo (0–1)."""

    def __init__(self, value: float, tone, width: float = 52 * mm, height: float = 3.2) -> None:
        super().__init__()
        self.value, self.tone, self.width, self.height = (
            max(0.0, min(1.0, value)),
            tone,
            width,
            height,
        )

    def wrap(self, *_):
        return self.width, self.height + 2

    def draw(self) -> None:
        c = self.canv
        c.setFillColor(LINE)
        c.roundRect(0, 1, self.width, self.height, self.height / 2, stroke=0, fill=1)
        c.setFillColor(self.tone)
        c.roundRect(
            0,
            1,
            max(self.height, self.width * self.value),
            self.height,
            self.height / 2,
            stroke=0,
            fill=1,
        )


def _section(title: str) -> list:
    st = _styles()
    rule = Table([[""]], colWidths=[CONTENT_W], rowHeights=[1])
    rule.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.5, LINE)]))
    return [
        Spacer(1, 5 * mm),
        Paragraph(_t(title.upper()), st["section"]),
        Spacer(1, 1.5 * mm),
        rule,
        Spacer(1, 2 * mm),
    ]


def _fields(pairs: list[tuple[str, str]], columns: int = 2) -> Table:
    """Pares etiqueta/valor en una retícula de `columns` columnas, con bordes finos."""
    st = _styles()
    cells = [
        [Paragraph(_t(label), st["label"]), Paragraph(_t(value), st["value"])]
        for label, value in pairs
    ]
    rows = [cells[i : i + columns] for i in range(0, len(cells), columns)]
    for row in rows:
        row.extend([[Spacer(1, 1)]] * (columns - len(row)))
    table = Table(rows, colWidths=[CONTENT_W / columns] * columns)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return table


def _callout(paragraphs: list, accent, background) -> Table:
    table = Table([[paragraphs]], colWidths=[CONTENT_W])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), background),
                ("LINEBEFORE", (0, 0), (0, -1), 3, accent),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return table


def _warnings(data: ReportData) -> Table:
    st = _styles()
    items = [Paragraph(f"<b>Aviso.</b> {_t(text)}", st["warning"]) for text in data.warnings]
    return _callout(items, AMBER, AMBER_SOFT)


def _title_block(data: ReportData, title: str, subtitle: str) -> list:
    st = _styles()
    return [
        Paragraph(_t(title), st["title"]),
        Spacer(1, 1 * mm),
        Paragraph(_t(subtitle), st["subtitle"]),
        Spacer(1, 4 * mm),
        _warnings(data),
    ]


def _patient_and_study(data: ReportData) -> list:
    age = f"{data.approx_age} años" if data.approx_age is not None else "—"
    return [
        *_section("Paciente y estudio"),
        _fields(
            [
                ("Paciente", data.patient_name),
                ("Edad aproximada", age),
                ("Fecha del estudio", _date(data.study_date)),
                ("Tipo de estudio", data.profile_label),
            ]
        ),
    ]


HEATMAP_CAPTION = "Zonas en las que se fijó el modelo. No marcan una lesión ni un diagnóstico."


def _figure(data: ReportData, max_w_mm: float, max_h_mm: float) -> Table | None:
    """Mapa de calor en un marco oscuro ajustado a la imagen (como un visor)."""
    if not data.heatmap_png:
        return None
    image = _reduced(data.heatmap_png)
    scale = min(max_w_mm * mm / image.width, max_h_mm * mm / image.height)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    buffer.seek(0)
    width, height = image.width * scale, image.height * scale
    figure = Table(
        [[RLImage(buffer, width=width, height=height)]], colWidths=[width + 12], hAlign="LEFT"
    )
    figure.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), IMAGING),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return figure


def _model_result(data: ReportData) -> list:
    """Reporte técnico: el resultado del modelo y su mapa de calor, lado a lado."""
    st = _styles()
    tone = _tone(data)
    result = ParagraphStyle("result_tone", parent=st["result"], textColor=tone)
    facts = [
        Paragraph("Clase estimada por el modelo", st["label"]),
        Paragraph(_t(CLASS_TEXT.get(data.predicted_class, data.predicted_class)), result),
        Spacer(1, 2.5 * mm),
        Paragraph("Confianza", st["label"]),
        Paragraph(_t(f"{data.confidence * 100:.1f} %"), st["value_bold"]),
        _ConfidenceBar(data.confidence, tone, width=48 * mm),
        Spacer(1, 3 * mm),
        Paragraph("Estado del análisis", st["label"]),
        Paragraph(_t(STATUS_TEXT.get(data.analysis_status, data.analysis_status)), st["value"]),
        Spacer(1, 2.5 * mm),
        Paragraph("Versión del modelo", st["label"]),
        Paragraph(_t(data.model_version), st["value"]),
    ]
    figure = _figure(data, max_w_mm=96, max_h_mm=64)
    if figure is None:
        cells, widths = [[facts]], [CONTENT_W]
    else:
        visual = [figure, Spacer(1, 1.5 * mm), Paragraph(HEATMAP_CAPTION, st["small"])]
        cells, widths = [[facts, visual]], [CONTENT_W * 0.38, CONTENT_W * 0.62]
    panel = Table(cells, colWidths=widths)
    panel.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, -1), PANEL),
                ("LINEABOVE", (0, 0), (-1, 0), 2.5, tone),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    return [KeepTogether([*_section("Resultado del modelo (apoyo, no diagnóstico)"), panel])]


def _heatmap(data: ReportData) -> list:
    """Reporte de la paciente: el mapa de calor en su propia sección."""
    figure = _figure(data, *IMAGE_MAX_MM)
    if figure is None:
        return []
    caption = Paragraph(HEATMAP_CAPTION, _styles()["small"])
    return [
        KeepTogether([*_section("Mapa de calor del modelo"), figure, Spacer(1, 1.5 * mm), caption])
    ]


def _physician(data: ReportData) -> list:
    st = _styles()
    badge = Table(
        [
            [Paragraph("BI-RADS", st["birads_label"])],
            [Paragraph(_t(data.birads or "—"), st["birads"])],
        ],
        colWidths=[34 * mm],
    )
    badge.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SOFT),
                ("BOX", (0, 0), (-1, -1), 0.6, LINE),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
            ]
        )
    )
    details = [
        Paragraph("Recomendación", st["label"]),
        Paragraph(_t(data.recommendation or "—"), st["value"]),
        Spacer(1, 2.5 * mm),
        Paragraph("Revisado por", st["label"]),
        Paragraph(_t(data.reviewer_name or "—"), st["value_bold"]),
    ]
    if data.reviewed_at:
        details += [
            Spacer(1, 1.5 * mm),
            Paragraph("Fecha de revisión", st["label"]),
            Paragraph(_t(_date(data.reviewed_at)), st["value"]),
        ]
    body = Table([[badge, details]], colWidths=[40 * mm, CONTENT_W - 40 * mm])
    body.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (0, 0), 0),
                ("LEFTPADDING", (1, 0), (1, 0), 6),
            ]
        )
    )
    signature = Table(
        [
            ["", "", ""],
            [
                Paragraph("Firma", st["small"]),
                "",
                Paragraph("Sello de la institución", st["small"]),
            ],
        ],
        colWidths=[CONTENT_W * 0.45, CONTENT_W * 0.1, CONTENT_W * 0.45],
        rowHeights=[14 * mm, None],
    )
    signature.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (0, 0), 0.6, MUTED),
                ("LINEBELOW", (2, 0), (2, 0), 0.6, MUTED),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    note = Paragraph(
        "La categoría BI-RADS y la recomendación las asignó la médica; el modelo no las sugiere.",
        st["small"],
    )
    return [
        KeepTogether(
            [
                *_section("Valoración de la médica"),
                body,
                Spacer(1, 3 * mm),
                note,
                Spacer(1, 4 * mm),
                signature,
            ]
        )
    ]


def _build(data: ReportData, title: str, story: list) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN_X,
        rightMargin=MARGIN_X,
        topMargin=TOP,
        bottomMargin=BOTTOM,
        title=title,  # genérico: sin nombre de la paciente
        author="BreastGuard",
        creator="BreastGuard",
        subject="",
        keywords="",
    )
    decorate = partial(_decorate, data)
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate, canvasmaker=_NumberedCanvas)
    return buffer.getvalue()


def doctor_pdf(data: ReportData) -> bytes:
    title = "Reporte técnico de apoyo al diagnóstico"
    story = [
        *_title_block(data, title, f"{data.institution} · {data.profile_label}"),
        *_patient_and_study(data),
        *_model_result(data),
        *_physician(data),
    ]
    return _build(data, title, story)


def patient_pdf(data: ReportData) -> bytes:
    st = _styles()
    report = data.plain_report or {}
    title = "Tu resultado de BreastGuard"
    tone = _tone(data, report.get("level"))
    heading = ParagraphStyle("patient_tone", parent=st["patient_title"], textColor=tone)
    summary = [
        *_section("Tu resultado"),
        Paragraph(_t(report.get("title") or "Resultado"), heading),
        Spacer(1, 2.5 * mm),
    ]
    for paragraph in report.get("paragraphs") or []:
        summary += [Paragraph(_t(paragraph), st["body"]), Spacer(1, 2 * mm)]
    if report.get("recommendation"):
        summary += [
            Spacer(1, 1 * mm),
            _callout(
                [
                    Paragraph("<b>Qué hacer</b>", st["value"]),
                    Spacer(1, 1 * mm),
                    Paragraph(_t(report["recommendation"]), st["value"]),
                ],
                MAGENTA,
                SOFT,
            ),
        ]
    summary += [
        Spacer(1, 3 * mm),
        Paragraph(_t(f"Versión del modelo: {data.model_version}"), st["small"]),
    ]
    story = [
        *_title_block(data, title, "Resultado orientativo para llevar a tu médica o médico."),
        *_patient_and_study(data),
        *summary,
        *_heatmap(data),
    ]
    return _build(data, title, story)
