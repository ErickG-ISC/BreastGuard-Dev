"""Validación de un modelo NUEVO antes de subirlo al bucket (ADR 0014). Nada se sube aquí.

Comprueba, en este orden, y termina con código 1 si algo falla:
1. ficha y archivos: esquema de la tarjeta v2, sha256 de cada archivo y versión del
   preprocesamiento (lo mismo que hace el servidor al cargar: `loader._verify`);
2. carga con el motor de la ficha (LiteRT u ONNX) y un análisis de humo sobre el conjunto sintético;
3. paridad: LiteRT contra Keras (si hay model.keras y TensorFlow; `ml_tools/parity.py`) u ONNX
   contra la huella `tests/fixtures/parity_<artifact_version>.json` (PyTorch original);
4. memoria aproximada (solo Linux; la cifra oficial es la de `measure_memory` en Docker con
   512 MB, ADR 0013);
5. resumen de lo que publicará "Acerca del modelo" y avisos (sin métricas, sin calibración,
   umbrales recomendados distintos de los vigentes).

Uso, desde la raíz:
    python -m backend.ml_tools.validate_model --model-dir <carpeta> \\
        [--fingerprint tests/fixtures/parity_<version>.json]
Después: `upload_model.py` a un prefijo NUEVO y cambiar MODEL_PREFIX en Render.
"""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--fingerprint", type=Path, help="Guarda la huella de paridad aquí")
    args = parser.parse_args()

    from backend.app.ml.config import ModelCardError
    from backend.app.ml.loader import ModelUnavailableError, _verify
    from backend.app.ml.runtime import build_predictor
    from backend.app.ml.service import run_analysis
    from backend.app.ml.settings import MLSettings
    from backend.ml_tools import parity
    from backend.ml_tools.measure_memory import rss_mb

    problems: list[str] = []
    warnings: list[str] = []
    report: dict = {}

    try:
        card = _verify(args.model_dir)
    except (ModelUnavailableError, ModelCardError, KeyError, ValueError) as exc:
        print(json.dumps({"ok": False, "card": f"rechazada: {exc}"}, ensure_ascii=False))
        sys.exit(1)
    report["card"] = {"model_version": card.model_version, "is_demo": card.is_demo}

    predictor = build_predictor(args.model_dir, card)
    settings = MLSettings()
    for name, image in parity.synthetic_set()[:4]:
        outcome = run_analysis(image, predictor, settings)
        values = np.array(list(outcome.probabilities.values()))
        if not np.isfinite(values).all() or abs(values.sum() - 1) > 1e-3:
            problems.append(f"salida inválida en {name}")
    report["smoke"] = "ok" if not problems else "falló"

    if card.runtime == "onnx":
        # ONNX (ADR 0017): la referencia es la huella que escribe ml/check_busi_equivalence.py
        # --write-parity con el original de PyTorch; aquí se reproduce con el predictor del
        # servidor, igual que tests/ml/test_paridad.py
        _onnx_parity(card, predictor, parity, report, problems, warnings)
        if args.fingerprint:
            warnings.append(
                "--fingerprint no aplica a ONNX: usa check_busi_equivalence --write-parity"
            )
    else:
        _litert_parity(args, parity, report, problems, warnings)

    if sys.platform.startswith("linux"):
        report["memory"] = rss_mb()
        warnings.append("Memoria orientativa: la oficial es measure_memory en Docker con 512 MB")
    _card_warnings(card, settings, report, warnings)

    report["ok"] = not problems
    report["problems"] = problems
    report["warnings"] = warnings
    print(json.dumps(report, indent=2, ensure_ascii=False, default=str))
    sys.exit(0 if not problems else 1)


FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
ONNX_PARITY_ATOL = 1e-5  # la misma tolerancia que tests/ml/test_paridad.py


def _onnx_parity(card, predictor, parity, report, problems, warnings) -> None:
    path = FIXTURES / f"parity_{card.artifact_version}.json"
    if not path.exists():
        report["parity"] = f"omitida (falta {path.name})"
        warnings.append(
            "Paridad ONNX sin verificar: genera la huella con ml/check_busi_equivalence.py "
            "--write-parity"
        )
        return
    expected = {
        row["name"]: row["probabilities"]
        for row in json.loads(path.read_text(encoding="utf-8"))["images"]
    }
    failures = []
    for name, image in parity.synthetic_set():
        probs = predictor.predict(image).probabilities
        got = np.array([probs[c] for c in card.classes])
        if not np.allclose(got, expected[name], atol=ONNX_PARITY_ATOL):
            failures.append(name)
    report["parity"] = {"fingerprint": path.name, "images": len(expected), "failures": failures}
    if failures:
        problems.append(f"paridad ONNX fuera de tolerancia: {failures}")


def _litert_parity(args, parity, report, problems, warnings) -> None:
    has_keras = (args.model_dir / "model.keras").exists()
    try:
        import tensorflow  # noqa: F401

        has_tf = True
    except ImportError:
        has_tf = False
    summary = parity.run(args.model_dir, use_keras=has_keras and has_tf)
    if "keras_comparison" in summary:
        comparison = summary["keras_comparison"]
        report["parity"] = comparison
        if comparison["failures"]:
            problems.append(f"paridad fuera de tolerancia: {comparison['failures']}")
    else:
        report["parity"] = "omitida (sin model.keras o sin TensorFlow)"
        warnings.append("Paridad con Keras sin verificar: córrela con requirements-ml.txt")
    if args.fingerprint:
        args.fingerprint.write_text(
            json.dumps(parity.fingerprint(summary), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        report["fingerprint"] = str(args.fingerprint)


def _card_warnings(card, settings, report, warnings) -> None:
    public = card.public_view()
    report["public_view_fields"] = sorted(public)
    if card.is_demo:
        warnings.append("Es un modelo de DEMOSTRACIÓN (is_demo)")
    if not card.metrics:
        warnings.append("La ficha no trae métricas: 'Acerca del modelo' no mostrará ninguna")
    if not card.calibrated:
        warnings.append("Sin calibración: la confianza es la salida cruda del modelo")
    if card.recommended_thresholds:
        current = asdict(settings)
        different = {
            k: (current.get(k), v)
            for k, v in card.recommended_thresholds.items()
            if current.get(k) != v
        }
        if different:
            warnings.append(
                "Umbrales recomendados distintos de los vigentes (actual, recomendado): "
                f"{different}. Evalúalos con ml_tools/threshold_effect antes de cambiarlos."
            )


if __name__ == "__main__":
    main()
