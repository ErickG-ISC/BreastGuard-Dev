"""Generador de PDF (ReportLab, ADR 0015): contenido, escapado de Platypus, paginación y peso.

Sin base de datos: se construye un ReportData sintético. El acceso, la auditoría y el report_id
se prueban en tests/api/test_reports.py.
"""

import io
import uuid
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from PIL import Image

from backend.app.services.report_pdf import doctor_pdf, patient_pdf
from backend.app.services.reports import ReportData

pypdf = pytest.importorskip("pypdf")
DISCLAIMER = "Herramienta de apoyo al diagnóstico. No sustituye el criterio ni la consulta médica."
NOW = datetime(2026, 12, 3, 16, 20, tzinfo=UTC)


def heatmap(width=800, height=600) -> bytes:
    rng = np.random.default_rng(1)
    buffer = io.BytesIO()
    Image.fromarray(rng.integers(0, 255, (height, width, 3), dtype=np.uint8)).save(buffer, "PNG")
    return buffer.getvalue()


def data(**changes) -> ReportData:
    base = dict(
        report_id=uuid.UUID("3f9c2a1e-7b4d-4c8e-9a2f-1d5e6b7c8a90"),
        issued_at=NOW,
        institution="Clínica Ejemplo",
        tenant_slug="clinica-ejemplo",
        patient_ref=uuid.uuid4(),
        patient_name="Ana Ejemplo",
        approx_age=52,
        analysis_id=uuid.uuid4(),
        study_date=NOW - timedelta(days=1),
        profile="ecografia_b2c",
        profile_label="Ecografía mamaria",
        predicted_class="maligno",
        confidence=0.874,
        model_version="busi_busbra_ft_v1",
        is_demo=False,
        analysis_status="completed",
        warnings=(DISCLAIMER,),
        heatmap_png=heatmap(),
        birads="4A",
        recommendation="Biopsia guiada.",
        reviewer_name="Dra. Laura Ejemplo",
        reviewed_at=NOW,
    )
    base.update(changes)
    return ReportData(**base)


def text_of(content: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(content))
    return "\n".join(page.extract_text() for page in reader.pages)


def test_reporte_tecnico_en_una_pagina_con_su_contenido():
    content = doctor_pdf(data())
    reader = pypdf.PdfReader(io.BytesIO(content))
    assert len(reader.pages) == 1  # el reporte típico cabe en una hoja
    text = text_of(content)
    for expected in (
        "Reporte técnico de apoyo al diagnóstico",
        "Clínica Ejemplo",
        "Ana Ejemplo",
        "52 años",
        "Maligno",
        "87.4 %",
        "4A",
        "Biopsia guiada.",
        "Dra. Laura Ejemplo",
        "3f9c2a1e-7b4d-4c8e-9a2f-1d5e6b7c8a90",
        "Página 1 de 1",
        "Firma",
        DISCLAIMER[:40],
    ):
        assert expected in text, expected


@pytest.mark.parametrize(
    "field",
    ["patient_name", "recommendation", "institution", "reviewer_name"],
)
def test_el_texto_de_la_base_no_se_interpreta_como_marcado(field):
    """Paragraph interpreta mini-HTML: un valor con etiquetas sale literal y no rompe el PDF."""
    hostile = 'Pérez <b>negrita</b> & <font color="red">rojo</font> <br/> <img src="x"/>'
    content = doctor_pdf(data(**{field: hostile}))
    text = " ".join(text_of(content).split())  # la columna angosta parte líneas
    # Las etiquetas aparecen como texto (no se aplicaron) y el & no rompe el documento
    assert '<b>negrita</b> & <font color="red">rojo</font>' in text


def test_avisos_de_demo_y_mastografia_se_muestran():
    warnings = (
        DISCLAIMER,
        "Mastografía de prototipo: el modelo no es válido para mastografías.",
        "Modelo de demostración: sin validez clínica.",
    )
    text = text_of(doctor_pdf(data(warnings=warnings, is_demo=True)))
    for warning in warnings:
        assert warning[:30] in text


def test_sin_mapa_de_calor_y_recomendacion_larga_pagina_bien():
    content = doctor_pdf(data(heatmap_png=None, recommendation="Control en seis meses. " * 120))
    reader = pypdf.PdfReader(io.BytesIO(content))
    assert len(reader.pages) >= 2
    assert f"Página 1 de {len(reader.pages)}" in text_of(content)


def test_pdf_de_la_paciente_sin_birads():
    report = {
        "level": "attention",
        "title": "Conviene revisar esta imagen con tu médico",
        "paragraphs": ["Primer párrafo.", "Segundo párrafo."],
        "recommendation": "Consulta a tu médica.",
    }
    text = text_of(
        patient_pdf(data(birads=None, recommendation=None, reviewer_name=None, plain_report=report))
    )
    assert report["title"] in text and "Qué hacer" in text and "Consulta a tu médica." in text
    assert "BI-RADS" not in text and "Firma" not in text


def test_mapa_grande_se_reduce_y_metadatos_genericos():
    content = doctor_pdf(data(heatmap_png=heatmap(2048, 2048)))
    assert len(content) < 4_000_000  # reducido a 1024 px antes de incrustarlo
    meta = pypdf.PdfReader(io.BytesIO(content)).metadata
    assert "Ana Ejemplo" not in str(dict(meta))
    assert meta.author == "BreastGuard"


def test_textos_extremos_no_rompen_el_pdf():
    """Recomendación de 2000 caracteres sin espacios y caracteres de control: PDF válido."""
    content = doctor_pdf(
        data(
            recommendation="A" * 2000,
            patient_name="Ana\x00 Ejemplo\x0c con control",
            institution="Clínica\x1b Norte & Sur",
        )
    )
    text = " ".join(text_of(content).split())
    assert "Ana Ejemplo con control" in text
    assert "Clínica Norte & Sur" in text
