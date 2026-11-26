"""Arma el paquete de CÓDIGO para entrenar en Colab (sin datos ni pesos). Solo desarrollo.

Incluye solo lo que usan train.py y evaluar_prueba.py, con su estructura de carpetas:
ml/finetune/*.py y el CSV de la partición, ml/export_busi_onnx.py, ml/requirements-ml.txt y el
preprocesamiento del servidor (backend/app/ml/preprocess.py) más lo que importa la evaluación
(quality, report, runtime, config y settings). Los datos (BUSI, BUS-BRA) y el .pt se suben aparte.

Uso: python ml/finetune/make_colab_bundle.py  ->  ml/candidato/finetune/colab_codigo.zip
"""

import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FILES = [
    "ml/finetune/split_busbra.py",
    "ml/finetune/train.py",
    "ml/finetune/evaluar_prueba.py",
    "ml/finetune/particion_busbra.csv",
    "ml/export_busi_onnx.py",
    "ml/requirements-ml.txt",
    "backend/app/ml/preprocess.py",
    "backend/app/ml/config.py",
    "backend/app/ml/quality.py",
    "backend/app/ml/report.py",
    "backend/app/ml/runtime.py",
    "backend/app/ml/settings.py",
]


def main() -> None:
    out = REPO / "ml" / "candidato" / "finetune" / "colab_codigo.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in FILES:
            zf.write(REPO / name, name)
    print(out, f"{out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
