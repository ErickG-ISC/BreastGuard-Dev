"""Equivalencia ONNX ↔ PyTorch del modelo BUSI (ADR 0017). Solo desarrollo, en el entorno de
conversión (ml/requirements-ml.txt + torch). Termina con código 1 si algo no cumple.

(a) Logits: ONNX contra PyTorch, diferencia máxima < 1e-4 y la misma clase en TODAS las imágenes.
(b) Mapa de activación: el CAM del ONNX (ReLU + normalización por el máximo) contra el Grad-CAM
    ORIGINAL de busi_predictor.py:
      - a 7×7 (antes de redimensionar), tolerancia 1e-4;
      - al tamaño de la imagen, ambos con cv2.INTER_CUBIC y recorte a [0,1] como el original,
        tolerancia 1e-3.
(c) Guarda los tensores de entrada (cv2 4.10 del origen) y las salidas de referencia para la
    prueba BLOQUEANTE de tensores exactos con el cv2 del servidor (`ml/check_preprocess_cv2.py`)
    y para la huella de paridad del servidor.

Imágenes: las 24 sintéticas fijas de backend/ml_tools/parity.py y, si existe, ml/datos/busi/
(benign/, malignant/, normal/), EXCLUYENDO las máscaras (`_mask` en el nombre).

Uso: python ml/check_busi_equivalence.py --package ml/candidato/busi_standalone \
        --onnx ml/candidato/out/model.onnx --out ml/candidato/out [--busi ml/datos/busi]
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

LOGIT_TOL = 1e-4
CAM_TOL = 1e-4
CAM_FULL_TOL = 1e-3
CLASS_DIRS = ("benign", "malignant", "normal")
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}


def busi_images(root: Path) -> tuple[list[tuple[str, np.ndarray]], dict[str, int]]:
    """Imágenes de BUSI en gris (uint8), sin máscaras. Devuelve también el conteo por clase."""
    import cv2

    images, counts = [], {}
    for cls in CLASS_DIRS:
        files = sorted(
            p
            for p in (root / cls).glob("*")
            if p.suffix.lower() in IMAGE_EXTS and "_mask" not in p.stem.lower()
        )
        counts[cls] = len(files)
        for path in files:
            gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if gray is not None:
                images.append((f"busi/{cls}/{path.name}", gray))
    return images, counts


def synthetic_images(repo: Path) -> list[tuple[str, np.ndarray]]:
    sys.path.insert(0, str(repo))
    from backend.ml_tools.parity import synthetic_set

    return [(f"sintetica/{name}", np.asarray(img)) for name, img in synthetic_set()]


def original_gradcam_7x7(model, x):
    """Copia LITERAL del algoritmo de BUSIPredictor.gradcam, sin el redimensionado final."""
    import torch

    activations, gradients = {}, {}

    def _fwd(_m, _i, out):
        activations["v"] = out
        out.register_hook(lambda g: gradients.__setitem__("v", g))

    handle = model.features[-1].register_forward_hook(_fwd)
    try:
        model.zero_grad(set_to_none=True)
        logits = model(x).class_logits
        idx = int(torch.argmax(logits, dim=1).item())
        logits[0, idx].backward()
        act, grad = activations["v"].detach(), gradients["v"].detach()
        weights = grad.mean(dim=(2, 3), keepdim=True)
        cam = torch.relu((weights * act).sum(dim=1))[0].numpy().astype(np.float32)
    finally:
        handle.remove()
        model.zero_grad(set_to_none=True)
    peak = float(cam.max())
    return (cam / peak if peak > 1e-8 else np.zeros_like(cam)), idx


def onnx_cam(cams: np.ndarray, idx: int) -> np.ndarray:
    cam = np.maximum(cams[idx], 0.0)
    peak = float(cam.max())
    return cam / peak if peak > 1e-8 else np.zeros_like(cam)


def full_size(cam: np.ndarray, shape) -> np.ndarray:
    import cv2

    up = cv2.resize(cam, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC)
    return np.clip(up, 0.0, 1.0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--onnx", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--busi", type=Path)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()

    import cv2
    import onnxruntime as ort
    import torch

    sys.path.insert(0, str(args.package))
    from transforms import preprocess_for_inference  # preprocesamiento ORIGINAL

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from export_busi_onnx import load_network

    net, _meta = load_network(args.package)
    for p in net.parameters():
        p.requires_grad_(True)  # Grad-CAM necesita gradientes (los pesos se cargaron como hojas)
    session = ort.InferenceSession(str(args.onnx), providers=["CPUExecutionProvider"])

    images = synthetic_images(args.repo)
    counts = {}
    if args.busi and args.busi.is_dir():
        busi, counts = busi_images(args.busi)
        images += busi

    rows, failures, tensors = [], [], {}
    for name, gray in images:
        x = preprocess_for_inference(gray, size=224)
        with torch.no_grad():
            torch_logits = net(x).class_logits.numpy()[0]
        onnx_logits, cams = session.run(None, {"input": x.numpy()})
        diff = float(np.max(np.abs(onnx_logits[0] - torch_logits)))
        same = int(np.argmax(onnx_logits[0])) == int(np.argmax(torch_logits))
        gradcam, idx = original_gradcam_7x7(net, x.clone())
        ours = onnx_cam(cams[0], idx)
        cam_diff = float(np.max(np.abs(ours - gradcam)))
        full_diff = float(
            np.max(np.abs(full_size(ours, gray.shape) - full_size(gradcam, gray.shape)))
        )
        ok = diff < LOGIT_TOL and same and cam_diff <= CAM_TOL and full_diff <= CAM_FULL_TOL
        if not ok:
            failures.append(name)
        rows.append(
            {
                "name": name,
                "logit_max_diff": diff,
                "same_class": same,
                "cam7_max_diff": cam_diff,
                "cam_full_max_diff": full_diff,
            }
        )
        tensors[name] = (x.numpy()[0], gray, onnx_logits[0], cams[0])

    args.out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.out / "reference_tensors.npz",
        names=np.array(list(tensors)),
        inputs=np.stack([t[0] for t in tensors.values()]),
        logits=np.stack([t[2] for t in tensors.values()]),
        cams=np.stack([t[3] for t in tensors.values()]),
    )
    # Las imágenes en gris de BUSI NO se guardan aquí (solo sus tensores, fuera del repo)
    summary = {
        "images": len(rows),
        "busi_por_clase": counts or "sin ml/datos/busi (pendiente)",
        "cv2": cv2.__version__,
        "torch": torch.__version__,
        "onnxruntime": ort.__version__,
        "logit_max_diff": max(r["logit_max_diff"] for r in rows),
        "all_same_class": all(r["same_class"] for r in rows),
        "cam7_max_diff": max(r["cam7_max_diff"] for r in rows),
        "cam_full_max_diff": max(r["cam_full_max_diff"] for r in rows),
        "tolerances": {"logits": LOGIT_TOL, "cam7": CAM_TOL, "cam_full": CAM_FULL_TOL},
        "failures": failures,
    }
    (args.out / "equivalence.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
