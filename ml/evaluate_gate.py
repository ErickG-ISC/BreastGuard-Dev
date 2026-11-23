"""Evaluación (NO integración) del filtro de entrada `breast_image_gate.py` de Onco AI (ADR 0017).

Regla del equipo: solo se activaría si NO rechaza ninguna imagen válida:
- BUSI (benign/, malignant/ y normal/, sin máscaras), si existe ml/datos/busi;
- mastografías sintéticas (DICOM sintético → imagen derivada, como en el servidor);
- las ecografías sintéticas que usan las pruebas y la demo local.
Si rechaza alguna, no se activa y se documenta en docs/trabajo-futuro.md.

Uso: python ml/evaluate_gate.py --package ml/candidato/busi_standalone [--busi ml/datos/busi]
"""

import argparse
import importlib.util
import io
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]


def load_gate(package: Path):
    spec = importlib.util.spec_from_file_location("gate", package / "breast_image_gate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["gate"] = module  # los dataclasses con anotaciones diferidas lo necesitan
    spec.loader.exec_module(module)  # solo cv2 y numpy
    return module.evaluate_breast_image


def as_png(gray: np.ndarray) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.fromarray(gray, "L").save(buffer, format="PNG")
    return buffer.getvalue()


def synthetic_sets() -> dict[str, list[tuple[str, np.ndarray]]]:
    sys.path.insert(0, str(REPO))
    from PIL import Image
    from pydicom.uid import JPEG2000Lossless, RLELossless

    from backend.app.ml.dicom import derive_image
    from backend.ml_tools.parity import synthetic_set
    from tests.dicom_helpers import make_dicom

    ultrasound = [(name, np.asarray(img)) for name, img in synthetic_set()]
    mammography = []
    variants = ((600, 480, None), (1024, 832, RLELossless), (800, 640, JPEG2000Lossless))
    for rows, cols, syntax in variants:
        extra = {"transfer_syntax": syntax} if syntax else {}
        derived = derive_image(make_dicom(rows=rows, cols=cols, **extra))
        pixels = np.asarray(Image.open(io.BytesIO(derived.png)))
        mammography.append((f"dicom_{rows}x{cols}", pixels))
    return {"ecografia_sintetica": ultrasound, "mastografia_sintetica": mammography}


def busi_set(root: Path) -> dict[str, list[tuple[str, np.ndarray]]]:
    import cv2

    out = {}
    for cls in ("benign", "malignant", "normal"):
        files = sorted(p for p in (root / cls).glob("*.png") if "_mask" not in p.stem.lower())
        out[f"busi_{cls}"] = [(p.name, cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)) for p in files]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--busi", type=Path)
    args = parser.parse_args()
    gate = load_gate(args.package)
    sets = synthetic_sets()
    if args.busi and args.busi.is_dir():
        sets.update(busi_set(args.busi))
    report, any_rejected = {}, False
    for name, images in sets.items():
        rejected = []
        for label, gray in images:
            verdict = gate(raw_bytes=as_png(gray), mime_type="image/png", gray_u8=gray)
            if not verdict.is_breast_image:
                rejected.append({"imagen": label, "motivo": verdict.reason})
        any_rejected |= bool(rejected)
        report[name] = {"total": len(images), "rechazadas": len(rejected), "ejemplos": rejected[:5]}
    report["veredicto"] = (
        "NO activar: rechaza imágenes válidas" if any_rejected else "No rechazó imágenes válidas"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
