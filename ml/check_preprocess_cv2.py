"""Prueba BLOQUEANTE (ADR 0017): el preprocesamiento del SERVIDOR (cv2 4.14, numpy 2) da tensores
IDÉNTICOS bit a bit a los del ORIGEN (cv2 4.10, numpy 1.26, busi_standalone/transforms.py).

Compara contra `reference_tensors.npz`, que genera ml/check_busi_equivalence.py en el entorno de
conversión. Las mismas imágenes de entrada (uint8 en gris): las 24 sintéticas y, si existe,
ml/datos/busi/ sin máscaras. Si UNA sola difiere, termina con código 1: no se sigue.

Uso (entorno del servidor: requirements.txt):
    python ml/check_preprocess_cv2.py --reference ml/candidato/out/reference_tensors.npz \
        [--busi ml/datos/busi] \
        [--busbra ml/datos/busbra --particion ml/finetune/particion_busbra.csv]
Con --busbra, las mismas imágenes que la equivalencia: pacientes de entrenamiento y validación.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--busi", type=Path)
    parser.add_argument("--busbra", type=Path)
    parser.add_argument("--particion", type=Path)
    args = parser.parse_args()

    sys.path.insert(0, str(REPO))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cv2
    from check_busi_equivalence import busbra_images, busi_images, synthetic_images

    from backend.app.ml.preprocess import gray3_area_imagenet

    reference = np.load(args.reference)
    expected = dict(zip(reference["names"].tolist(), reference["inputs"], strict=True))
    images = synthetic_images(REPO)
    if args.busi and args.busi.is_dir():
        images += busi_images(args.busi)[0]
    if args.busbra:
        images += busbra_images(args.busbra, args.particion)[0]

    checked, different, missing = 0, [], []
    for name, gray in images:
        if name not in expected:
            missing.append(name)
            continue
        tensor = gray3_area_imagenet(gray, (224, 224))[0]
        checked += 1
        if tensor.dtype != np.float32 or not np.array_equal(tensor, expected[name]):
            diff = float(np.max(np.abs(tensor - expected[name])))
            different.append({"name": name, "max_diff": diff})

    result = {
        "cv2": cv2.__version__,
        "numpy": np.__version__,
        "compared": checked,
        "identical": checked - len(different),
        "different": different,
        "missing_in_reference": missing,
    }
    print(json.dumps(result, indent=2))
    sys.exit(1 if different or not checked else 0)


if __name__ == "__main__":
    main()
