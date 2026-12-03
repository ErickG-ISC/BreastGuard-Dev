"""Exporta el modelo BUSI de Onco AI (PyTorch) a ONNX para BreastGuard (ADR 0017). Solo desarrollo.

- Reconstruye `BUSIClassifier` del paquete de origen y carga los pesos con
  `torch.load(..., weights_only=True)`: el pickle solo puede contener tensores y contenedores
  básicos (nunca código).
- Exporta SIN la cabeza de segmentación (no se porta), con dos salidas:
    class_logits (N, 3)       logits del clasificador, en el ORDEN del origen;
    class_cams   (N, 3, 7, 7) Σ_k W[c,k]·A_k sobre el último mapa de características (sin sesgo,
                              sin ReLU). Tras ReLU y normalización por el máximo es exactamente el
                              Grad-CAM de `busi_predictor.py` (ver ADR 0017).
- Opset 17, lote dinámico. Guarda en metadata_props las clases (por nombre y en orden), la
  versión, el tamaño de entrada y el preprocesamiento; el servidor las compara con la ficha.
- Escribe la ficha (`model_card.json`) con el SHA-256 del .onnx.

Entorno: Docker con ml/requirements-ml.txt (ver ADR 0017). También corre en Colab:
    !pip install torch==2.6.0 torchvision==0.21.0 -r requirements-ml.txt
    !python export_busi_onnx.py --package /content/busi_standalone --out /content/out

Uso: python ml/export_busi_onnx.py --package ml/candidato/busi_standalone --out ml/candidato/out
Fine-tuning (ADR 0018): ... --version busi_busbra_ft_v1 \
    --checkpoint ml/candidato/finetune/busi_busbra_ft_v1.pt --out ml/candidato/out_ft
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

CLASSES = ("benign", "malignant", "normal")  # orden de salida del origen (config.CLASSES)
MODEL_VERSION = "busi_efficientnet_b0_v1"
CHECKPOINT = "model/busi_efficientnet_b0_v1.pt"
# Checkpoints PERMITIDOS: versión → SHA-256. Se verifica ANTES de deserializar: un archivo
# distinto no se carga. Para agregar uno, inspecciona antes su pickle con pickletools (solo
# referencias de torch y collections) y registra aquí su huella.
CHECKPOINTS = {
    # Recibido de Onco AI (2026-11-22), dentro del paquete busi_standalone
    MODEL_VERSION: "1dc27e21d1d780ef2c148c1248cf9ebc9a0f3f9aa50d70be6c8113a6dfd4832a",
    # Fine-tuning del equipo con BUSI + BUS-BRA, época 17 (ml/finetune, ADR 0018)
    "busi_busbra_ft_v1": "81589770fa4e16423b8b0718ca9660fff2b2124c51fff559fa4ea42c44204c4c",
}
CHECKPOINT_SHA256 = CHECKPOINTS[MODEL_VERSION]
OPSET = 17
PREPROCESSING = "gray3_area_imagenet"


def load_network(package: Path, version: str = MODEL_VERSION, checkpoint: Path | None = None):
    """BUSIClassifier con los pesos del checkpoint, cargados de forma SEGURA.

    Sin argumentos, el modelo de origen del paquete. Con `version` y `checkpoint`, un checkpoint
    registrado en CHECKPOINTS (p. ej. el fine-tuning); la arquitectura sale siempre del paquete.
    """
    import torch

    # Solo la arquitectura (busi_model.py): no se importa el paquete completo, que arrastra el
    # modo heurístico y el post-proceso que no se portan
    sys.path.insert(0, str(package))
    from busi_model import BUSIClassifier

    if version not in CHECKPOINTS:
        raise SystemExit(f"Versión no registrada en CHECKPOINTS: {version!r}")
    path = checkpoint if checkpoint is not None else package / CHECKPOINT
    if sha256(path) != CHECKPOINTS[version]:
        raise SystemExit("El checkpoint no es el esperado (SHA-256 distinto): no se carga")
    # weights_only=True con torch >= 2.6 (en <= 2.5.1 existía un bypass, CVE-2025-32434)
    if tuple(int(x) for x in torch.__version__.split("+")[0].split(".")[:2]) < (2, 6):
        raise SystemExit("Se requiere torch >= 2.6 para cargar con weights_only=True con seguridad")
    payload = torch.load(path, map_location="cpu", weights_only=True)
    net = BUSIClassifier(num_classes=3, pretrained=False)
    net.load_state_dict(payload["model_state_dict"], strict=True)
    net.eval()
    meta = {
        k: payload.get(k) for k in ("trained_at", "image_size", "num_classes", "vision_version")
    }
    meta["metrics"] = dict(payload.get("metrics", {}))
    if meta["vision_version"] != version or meta["num_classes"] != len(CLASSES):
        raise SystemExit(f"El checkpoint no es el esperado: {meta}")
    return net, meta


def exportable(net):
    """Solo clasificación + mapas de activación de clase (sin la cabeza de segmentación)."""
    import torch
    from torch import nn

    class Exportable(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.features = net.features
            self.avgpool = net.avgpool
            self.fc = net.classifier[1]  # Linear(1280, 3); el Dropout es la identidad en eval

        def forward(self, x):
            for layer in self.features:  # igual que BUSIClassifier.forward
                x = layer(x)
            logits = self.fc(self.avgpool(x).flatten(1))
            cams = torch.einsum("nkhw,ck->nchw", x, self.fc.weight)
            return logits, cams

    return Exportable().eval()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, required=True, help="Carpeta busi_standalone")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--version", default=MODEL_VERSION, choices=sorted(CHECKPOINTS))
    parser.add_argument("--checkpoint", type=Path, help="Otro .pt registrado (p. ej. fine-tuning)")
    args = parser.parse_args()

    import onnx
    import torch

    net, meta = load_network(args.package, args.version, args.checkpoint)
    model = exportable(net)
    size = int(meta["image_size"])
    args.out.mkdir(parents=True, exist_ok=True)
    onnx_path = args.out / "model.onnx"
    dummy = torch.zeros(1, 3, size, size)
    torch.onnx.export(
        model,
        dummy,
        str(onnx_path),
        opset_version=OPSET,
        input_names=["input"],
        output_names=["class_logits", "class_cams"],
        dynamic_axes={"input": {0: "N"}, "class_logits": {0: "N"}, "class_cams": {0: "N"}},
        do_constant_folding=True,
    )
    graph = onnx.load(str(onnx_path))
    for key, value in {
        "classes": ",".join(CLASSES),
        "model_version": args.version,
        "input_size": str(size),
        "preprocessing": PREPROCESSING,
        "outputs": "class_logits,class_cams",
    }.items():
        entry = graph.metadata_props.add()
        entry.key, entry.value = key, value
    onnx.checker.check_model(graph)
    onnx.save(graph, str(onnx_path))

    card = {
        "model_version": args.version,
        "is_demo": False,
        "runtime": "onnx",
        "output": "logits",
        "classes": list(CLASSES),
        "input_size": [size, size],
        "color_mode": "grayscale",
        "preprocessing": PREPROCESSING,
        "preprocessing_version": 2,
        "files": {"model.onnx": sha256(onnx_path)},
        "trained_at": meta["trained_at"],
        "source_metrics": meta["metrics"],
    }
    (args.out / "export_meta.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"onnx": str(onnx_path), "mb": round(onnx_path.stat().st_size / 1e6, 1), **card},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
