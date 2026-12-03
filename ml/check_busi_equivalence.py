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

(d) Con --write-parity, escribe la huella de paridad del servidor (tests/fixtures/parity_<v>.json)
    con las salidas del ONNX para las 24 imágenes sintéticas.

La sesión ONNX usa las MISMAS opciones que el servidor (`runtime.onnx_session_options`, nivel
EXTENDED): lo que se verifica es lo que se sirve.

Imágenes: las 24 sintéticas fijas de backend/ml_tools/parity.py; si existe, ml/datos/busi/
(benign/, malignant/, normal/), EXCLUYENDO las máscaras (`_mask` en el nombre); y con --busbra,
las imágenes de BUS-BRA de los pacientes de ENTRENAMIENTO y VALIDACIÓN de la partición (la PRUEBA
sellada del fine-tuning nunca se usa, aunque aquí no se miren etiquetas; ADR 0018).

Uso: python ml/check_busi_equivalence.py --package ml/candidato/busi_standalone \
        --onnx ml/candidato/out/model.onnx --out ml/candidato/out [--busi ml/datos/busi]
Fine-tuning: ... --version busi_busbra_ft_v1 \
        --checkpoint ml/candidato/finetune/busi_busbra_ft_v1.pt \
        --busbra ml/datos/busbra --particion ml/finetune/particion_busbra.csv \
        --write-parity tests/fixtures/parity_busi_busbra_ft_v1.json
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

# Tolerancia de logits por defecto. busi_busbra_ft_v1 se verificó con --logit-tol 5e-4, fijada
# DESPUÉS de ver 12 de 2306 imágenes entre 1.1e-4 y 3.3e-4: el error es de los núcleos float32
# de ONNX Runtime (igual con DISABLE, BASIC y EXTENDED) y no cambia la clase, el mapa ni el
# reporte de ninguna imagen (ADR 0018). Un modelo nuevo empieza otra vez en 1e-4.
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


BUSBRA_PARTITIONS = ("entrenamiento", "validacion")  # nunca "prueba"


def busbra_images(root: Path, particion: Path) -> tuple[list[tuple[str, np.ndarray]], int]:
    """Imágenes de BUS-BRA en gris de los pacientes de entrenamiento y validación (sin prueba)."""
    import cv2

    part = {r["Case"]: r["particion"] for r in csv.DictReader(particion.open(encoding="utf-8"))}
    images = []
    for r in csv.DictReader((root / "bus_data.csv").open(encoding="utf-8-sig", newline="")):
        if part[r["Case"]] not in BUSBRA_PARTITIONS:
            continue
        gray = cv2.imread(str(root / f"{r['ID']}.png"), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            raise SystemExit(f"Imagen ilegible de BUS-BRA: {r['ID']}")
        images.append((f"busbra/{r['ID']}.png", gray))
    return images, len(images)


def parity_fingerprint(version: str, logits_by_name: dict, versions: str) -> dict:
    """Huella de paridad (mismo formato que tests/fixtures/parity_*.json): salidas del ONNX."""
    from backend.app.ml.config import ModelCard
    from backend.app.ml.runtime import to_model_input
    from backend.ml_tools.parity import image_sha256, synthetic_set, tensor_sha256

    header = {
        "model_version": version,
        "runtime": "onnx",
        "output": "logits",
        "preprocessing": "gray3_area_imagenet",
        "preprocessing_version": 2,
        "input_size": [224, 224],
        "color_mode": "grayscale",
        "classes": ["benign", "malignant", "normal"],
        "generated_with": (
            f"Salidas de referencia del entorno de conversión ({versions}); "
            "solo imágenes sintéticas"
        ),
    }
    card = ModelCard.from_dict({**header, "is_demo": True, "files": {}})
    rows = []
    for name, image in synthetic_set():
        logits = logits_by_name[f"sintetica/{name}"].astype(np.float64)
        e = np.exp(logits - logits.max())
        rows.append(
            {
                "name": name,
                "image_sha256": image_sha256(image),
                "input_sha256": tensor_sha256(to_model_input(image, card)),
                "probabilities": [float(v) for v in e / e.sum()],
            }
        )
    return {**header, "images": rows}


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
    parser.add_argument("--busbra", type=Path, help="BUS-BRA (solo entrenamiento y validación)")
    parser.add_argument("--particion", type=Path, help="ml/finetune/particion_busbra.csv")
    parser.add_argument("--version", default=None, help="Checkpoint registrado (export_busi_onnx)")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--write-parity", type=Path, help="Escribe la huella de paridad")
    parser.add_argument(
        "--logit-tol",
        type=float,
        default=LOGIT_TOL,
        help="Tolerancia de logits; distinta de 1e-4 solo con su justificación en un ADR",
    )
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    if args.busbra and not args.particion:
        raise SystemExit("--busbra necesita --particion (para excluir la prueba sellada)")

    import cv2
    import onnxruntime as ort
    import torch

    sys.path.insert(0, str(args.package))
    from transforms import preprocess_for_inference  # preprocesamiento ORIGINAL

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(args.repo))
    from export_busi_onnx import MODEL_VERSION, load_network

    from backend.app.ml.runtime import onnx_session_options

    version = args.version or MODEL_VERSION
    net, _meta = load_network(args.package, version, args.checkpoint)
    for p in net.parameters():
        p.requires_grad_(True)  # Grad-CAM necesita gradientes (los pesos se cargaron como hojas)
    session = ort.InferenceSession(
        str(args.onnx), sess_options=onnx_session_options(), providers=["CPUExecutionProvider"]
    )
    if session.get_modelmeta().custom_metadata_map.get("model_version") != version:
        raise SystemExit("El .onnx no es de la versión indicada (metadata model_version)")

    images = synthetic_images(args.repo)
    counts = {}
    if args.busi and args.busi.is_dir():
        busi, counts = busi_images(args.busi)
        images += busi
    if args.busbra:
        busbra, counts["busbra_entrenamiento_y_validacion"] = busbra_images(
            args.busbra, args.particion
        )
        images += busbra

    # Memoria acotada con miles de imágenes: arreglos reservados de antemano (sin np.stack, que
    # duplicaría ~1.4 GB con 2306 imágenes) y cada imagen en gris se suelta al procesarla
    n = len(images)
    names = [name for name, _ in images]
    inputs = np.empty((n, 3, 224, 224), dtype=np.float32)
    all_logits = np.empty((n, 3), dtype=np.float32)
    all_cams = np.empty((n, 3, 7, 7), dtype=np.float32)
    rows, failures, logits_by_name = [], [], {}
    for i in range(n):
        name, gray = images[i]
        images[i] = None
        if i and i % 200 == 0:
            print(f"{i}/{n}", file=sys.stderr, flush=True)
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
        ok = diff < args.logit_tol and same and cam_diff <= CAM_TOL and full_diff <= CAM_FULL_TOL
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
        inputs[i], all_logits[i], all_cams[i] = x.numpy()[0], onnx_logits[0], cams[0]
        if name.startswith("sintetica/"):
            logits_by_name[name] = onnx_logits[0]

    args.out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.out / "reference_tensors.npz",
        names=np.array(names),
        inputs=inputs,
        logits=all_logits,
        cams=all_cams,
    )
    # Las imágenes en gris de BUSI NO se guardan aquí (solo sus tensores, fuera del repo)
    summary = {
        "model_version": version,
        "graph_optimization_level": str(session.get_session_options().graph_optimization_level),
        "images": len(rows),
        "busi_por_clase": counts or "sin ml/datos/busi (pendiente)",
        "cv2": cv2.__version__,
        "torch": torch.__version__,
        "onnxruntime": ort.__version__,
        "logit_max_diff": max(r["logit_max_diff"] for r in rows),
        "all_same_class": all(r["same_class"] for r in rows),
        "cam7_max_diff": max(r["cam7_max_diff"] for r in rows),
        "cam_full_max_diff": max(r["cam_full_max_diff"] for r in rows),
        "tolerances": {"logits": args.logit_tol, "cam7": CAM_TOL, "cam_full": CAM_FULL_TOL},
        "failures": failures,
    }
    (args.out / "equivalence.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))
    if args.write_parity and not failures:
        versions = (
            f"torch {torch.__version__}, cv2 {cv2.__version__}, ONNX Runtime {ort.__version__}"
        )
        fingerprint = parity_fingerprint(version, logits_by_name, versions)
        args.write_parity.write_text(json.dumps(fingerprint, indent=2) + "\n", encoding="utf-8")
        print(f"Huella de paridad: {args.write_parity}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
