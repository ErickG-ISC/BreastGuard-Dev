"""Genera el ONNX DIMINUTO de las pruebas (tests/fixtures/onnx_tiny/), sin pesos reales (ADR 0017).

Mismo contrato que el modelo BUSI exportado, para probar el servidor en CI sin descargar nada:
- entrada `input` (N, 3, 224, 224) float32 (NCHW);
- `class_cams`   (N, 3, 7, 7): AveragePool 32×32 de cada canal;
- `class_logits` (N, 3): la media de cada mapa;
- metadatos: clases "benign,malignant,normal", versión, tamaño y preprocesamiento.

No tiene pesos ni aprendió nada: sus "predicciones" son medias de los canales normalizados.
Pesa menos de 1 KB y es lo único .onnx versionado (excepción explícita en .gitignore).

Uso (entorno de conversión, ml/requirements-ml.txt): python ml/make_tiny_onnx.py
"""

import hashlib
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "onnx_tiny"
CLASSES = ("benign", "malignant", "normal")
VERSION = "tiny-onnx-1"


def build():
    from onnx import TensorProto, helper

    nodes = [
        helper.make_node(
            "AveragePool", ["input"], ["class_cams"], kernel_shape=[32, 32], strides=[32, 32]
        ),
        helper.make_node("ReduceMean", ["class_cams"], ["class_logits"], axes=[2, 3], keepdims=0),
    ]
    graph = helper.make_graph(
        nodes,
        "breastguard_tiny",
        [helper.make_tensor_value_info("input", TensorProto.FLOAT, ["N", 3, 224, 224])],
        [
            helper.make_tensor_value_info("class_logits", TensorProto.FLOAT, ["N", 3]),
            helper.make_tensor_value_info("class_cams", TensorProto.FLOAT, ["N", 3, 7, 7]),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    for key, value in {
        "classes": ",".join(CLASSES),
        "model_version": VERSION,
        "input_size": "224",
        "preprocessing": "gray3_area_imagenet",
        "outputs": "class_logits,class_cams",
    }.items():
        entry = model.metadata_props.add()
        entry.key, entry.value = key, value
    return model


def main() -> None:
    import onnx

    model = build()
    onnx.checker.check_model(model)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "model.onnx"
    onnx.save(model, str(path))
    card = {
        "model_version": VERSION,
        "is_demo": True,
        "runtime": "onnx",
        "output": "logits",
        "classes": list(CLASSES),
        "input_size": [224, 224],
        "color_mode": "grayscale",
        "preprocessing": "gray3_area_imagenet",
        "preprocessing_version": 2,
        "files": {"model.onnx": hashlib.sha256(path.read_bytes()).hexdigest()},
        "description": "ONNX diminuto de PRUEBAS: sin pesos, no aprendió nada.",
    }
    (OUT / "model_card.json").write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8")
    print(path, path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
