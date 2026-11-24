"""Reporte en lenguaje sencillo, por PLANTILLAS (sin LLM). Umbrales en ml/settings.py.

Reglas: nunca afirmar un diagnóstico; ante sospecha o baja confianza, "consulta a tu médico";
un resultado normal no descarta nada; siempre el aviso de herramienta de apoyo; tono calmado.
"""

from backend.app.ml.quality import NORMAL_NOT_VALIDATED
from backend.app.ml.settings import MLSettings

DISCLAIMER = "Herramienta de apoyo al diagnóstico. No sustituye el criterio ni la consulta médica."
DEMO_NOTICE = (
    "Modelo de demostración: este resultado se generó con un modelo sin entrenar y NO tiene "
    "ninguna validez. Sirve solo para probar la aplicación."
)
CLASS_LABELS = {
    "normal": "el modelo no puede descartar hallazgos",
    "benigno": "patrón compatible con una lesión benigna",
    "maligno": "hallazgo que conviene revisar",
}


def confidence_words(confidence: float, settings: MLSettings) -> str:
    if confidence >= settings.confidence_high:
        return "alta"
    if confidence >= settings.confidence_min:
        return "moderada"
    return "baja"


def build_report(
    predicted_class: str,
    confidence: float,
    flags: list[str],
    is_demo: bool,
    settings: MLSettings,
) -> dict:
    words = confidence_words(confidence, settings)
    percent = round(confidence * 100)
    confidence_text = (
        f"El modelo tiene una confianza {words} en esta estimación ({percent} de cada 100)."
    )

    if NORMAL_NOT_VALIDATED in flags or predicted_class in settings.never_reassure_classes:
        # Política "el modelo nunca tranquiliza": nunca un resultado de "sin hallazgos"
        level = "inconclusive"
        title = "El modelo no puede descartar hallazgos en esta imagen"
        body = [
            "Este resultado no es concluyente. El modelo no está validado para asegurar que una "
            "imagen no tiene hallazgos, así que no puede descartarlos.",
            "El modelo puede no reconocer lesiones, sobre todo en imágenes de equipos u "
            "hospitales distintos a los de su entrenamiento. Este resultado no sustituye la "
            "valoración de un profesional.",
            confidence_text,
        ]
        recommendation = (
            "Consulta a tu médica o médico y lleva tu estudio original, sobre todo si tienes "
            "dudas o notas algún cambio. Sigue con tu autoexploración y tus revisiones periódicas."
        )
    elif flags:
        level = "inconclusive"
        title = "Resultado no concluyente"
        body = [
            "El modelo no pudo dar una estimación clara para esta imagen. Puede deberse a la "
            "calidad de la imagen o a que se parece poco a las ecografías con las que se entrenó.",
            confidence_text,
        ]
        recommendation = (
            "Consulta a tu médica o médico y lleva tu estudio original. Si quieres, puedes "
            "intentar con otra imagen de mejor calidad."
        )
    elif predicted_class in settings.suspicious_classes:
        level = "attention"
        title = "Conviene revisar esta imagen con tu médico"
        body = [
            "El modelo encontró en la imagen un patrón que conviene revisar con un profesional. "
            "Esto no es un diagnóstico: muchas veces estos hallazgos resultan no ser graves, pero "
            "es importante que alguien con formación médica lo valore.",
            confidence_text,
            "El mapa de calor muestra las zonas en las que se fijó el modelo.",
        ]
        recommendation = (
            "Consulta a tu médica o médico pronto y lleva este resultado junto con tu estudio "
            "original."
        )
    elif predicted_class == "benigno":
        level = "benign_pattern"
        title = "El modelo encontró un patrón compatible con una lesión benigna"
        body = [
            "El modelo encontró en la imagen un patrón compatible con una lesión benigna. No es un "
            "diagnóstico: este resultado debe interpretarlo una médica o un médico.",
            confidence_text,
            "El mapa de calor muestra las zonas en las que se fijó el modelo.",
        ]
        recommendation = (
            "Lleva este resultado a tu médica o médico para que lo interprete, sobre todo si "
            "notas algún cambio."
        )
    else:
        # Inalcanzable con la política vigente (normal ⇒ no concluyente). Defensa: una clase sin
        # plantilla falla cerrado de forma controlada, como NO CONCLUYENTE (nunca "sin
        # hallazgos" y nunca un 500)
        level = "inconclusive"
        title = "Resultado no concluyente"
        body = [
            "El modelo no pudo dar una estimación que se pueda mostrar para esta imagen.",
            confidence_text,
        ]
        recommendation = "Consulta a tu médica o médico y lleva tu estudio original."
    if words == "baja" and level != "inconclusive":
        recommendation = "La confianza es baja: consulta a tu médica o médico. " + recommendation

    report = {
        "level": level,
        "title": title,
        "summary": CLASS_LABELS.get(predicted_class, predicted_class),
        "paragraphs": body,
        "recommendation": recommendation,
        "confidence_words": words,
        "disclaimer": DISCLAIMER,
    }
    if is_demo:
        report["demo_notice"] = DEMO_NOTICE
    return report
