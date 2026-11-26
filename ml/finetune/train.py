"""Fine-tuning del modelo BUSI de Onco AI con BUSI + BUS-BRA (rama ml-finetune). Solo desarrollo.

Reglas (acordadas antes de empezar):
- Parte de los pesos actuales, cargados de forma SEGURA (`export_busi_onnx.load_network`: SHA-256
  del .pt, torch >= 2.6, weights_only=True). Mismas 3 clases y mismo ORDEN (benign, malignant,
  normal), mismo preprocesamiento del servidor (`gray3_area_imagenet`).
- Datos: BUS-BRA por paciente según `particion_busbra.csv` (entrenamiento y validación; la PRUEBA
  no se toca aquí). BUSI solo para entrenamiento y validación (85/15 por imagen, sin ids de
  paciente: nunca se usa para afirmar desempeño). Normales solo de BUSI.
- Pérdida con pesos por clase (inverso de la frecuencia), descongelado por etapas, aumento
  realista de ecografía y parada temprana con el AUROC de maligno en la VALIDACIÓN de BUS-BRA.
- La cabeza de segmentación se congela y no se entrena (no se porta a BreastGuard).

Uso (Colab con GPU o Docker con CPU; ver ml/finetune/README.md):
    python ml/finetune/train.py --package ml/candidato/busi_standalone --busi ml/datos/busi \
        --busbra ml/datos/busbra --particion ml/finetune/particion_busbra.csv \
        --out ml/candidato/finetune
"""

import argparse
import csv
import json
import math
import random
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "ml"))

CLASSES = ("benign", "malignant", "normal")  # orden de salida del modelo (no cambia)
SEED = 20261124
NEW_VERSION = "busi_busbra_ft_v1"
STAGES = (
    # (nombre, qué se entrena, lr, épocas máximas)
    ("1-clasificador", "classifier", 1e-3, 3),
    ("2-ultimos-bloques", "features6+", 1e-4, 8),
    ("3-todo", "all", 3e-5, 15),
)
PATIENCE = 4
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}


# --- Datos -------------------------------------------------------------------------------------
def busi_items(root: Path) -> tuple[list, list]:
    """(entrenamiento, validación) de BUSI: 85/15 por imagen y por clase, con la semilla."""
    rng = random.Random(SEED)
    train, val = [], []
    for label, folder in enumerate(CLASSES):
        files = sorted(
            p
            for p in (root / folder).glob("*")
            if p.suffix.lower() in IMAGE_EXTS and "_mask" not in p.stem.lower()
        )
        rng.shuffle(files)
        cut = round(len(files) * 0.85)
        train += [(p, label, "busi") for p in files[:cut]]
        val += [(p, label, "busi") for p in files[cut:]]
    return train, val


def busbra_items(root: Path, particion: Path) -> dict[str, list]:
    """Imágenes de BUS-BRA por partición (todas las del paciente), según el CSV versionado."""
    part = {r["Case"]: r["particion"] for r in csv.DictReader(particion.open(encoding="utf-8"))}
    label_of = {"benign": 0, "malignant": 1}
    out = {"entrenamiento": [], "validacion": [], "prueba": []}
    for r in csv.DictReader((root / "bus_data.csv").open(encoding="utf-8-sig", newline="")):
        out[part[r["Case"]]].append((root / f"{r['ID']}.png", label_of[r["Pathology"]], "busbra"))
    return out


def augment(gray: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Aumento realista de ecografía sobre el gris uint8 (antes del preprocesamiento exacto)."""
    import cv2

    h, w = gray.shape
    # Recorte con cambio de escala (0.8–1.0 del lado), centro aleatorio
    scale = rng.uniform(0.8, 1.0)
    ch, cw = max(8, int(h * scale)), max(8, int(w * scale))
    y0, x0 = rng.integers(0, h - ch + 1), rng.integers(0, w - cw + 1)
    img = gray[y0 : y0 + ch, x0 : x0 + cw]
    if rng.random() < 0.5:  # volteo horizontal
        img = img[:, ::-1]
    angle = rng.uniform(-10, 10)  # rotación pequeña
    m = cv2.getRotationMatrix2D((img.shape[1] / 2, img.shape[0] / 2), angle, 1.0)
    img = cv2.warpAffine(
        np.ascontiguousarray(img),
        m,
        (img.shape[1], img.shape[0]),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REFLECT,
    )
    f = img.astype(np.float32) / 255.0
    f = f * rng.uniform(0.8, 1.2) + rng.uniform(-0.08, 0.08)  # contraste y brillo
    f = np.clip(f, 0, 1) ** rng.uniform(0.8, 1.25)  # gamma
    img = (np.clip(f, 0, 1) * 255 + 0.5).astype(np.uint8)
    if rng.random() < 0.3:  # desenfoque leve
        img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.3, 1.0))
    return img


class Images:
    def __init__(self, items, train: bool, size: int = 224) -> None:
        self.items, self.train, self.size = items, train, size
        self.epoch = 0  # el bucle lo actualiza: aumento reproducible por (semilla, imagen, época)

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, i):
        import cv2
        import torch

        from backend.app.ml.preprocess import gray3_area_imagenet

        path, label, _source = self.items[i]
        gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            raise ValueError(f"Imagen ilegible: {path}")
        if self.train:
            rng = np.random.default_rng((SEED, i, self.epoch))
            gray = augment(gray, rng)
        x = gray3_area_imagenet(gray, (self.size, self.size))[0]
        return torch.from_numpy(x), label


# --- Modelo ------------------------------------------------------------------------------------
def classify(net, x):
    """Solo clasificación (la cabeza de segmentación no se calcula ni se entrena)."""
    for layer in net.features:
        x = layer(x)
    return net.classifier(net.avgpool(x).flatten(1))


def set_stage(net, stage: str):
    for p in net.parameters():
        p.requires_grad_(False)
    trainable = list(net.classifier.parameters())
    if stage in ("features6+", "all"):
        start = 6 if stage == "features6+" else 0
        for layer in list(net.features)[start:]:
            trainable += list(layer.parameters())
    for p in trainable:
        p.requires_grad_(True)
    return trainable


def eval_mode_batchnorm(net) -> None:
    """Lotes pequeños: BatchNorm siempre con sus estadísticas originales."""
    import torch

    for m in net.modules():
        if isinstance(m, torch.nn.modules.batchnorm._BatchNorm):
            m.eval()


def auroc(scores: np.ndarray, positive: np.ndarray) -> float | None:
    n_pos, n_neg = int(positive.sum()), int((~positive).sum())
    if not n_pos or not n_neg:
        return None
    order = scores.argsort(kind="mergesort")
    ranks = np.empty(len(scores))
    ranks[order] = np.arange(1, len(scores) + 1)
    for v in np.unique(scores):  # empates: rango promedio
        idx = scores == v
        ranks[idx] = ranks[idx].mean()
    return float((ranks[positive].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def predict(net, loader, device):
    import torch

    net.eval()
    probs, labels = [], []
    with torch.no_grad():
        for x, y in loader:
            p = torch.softmax(classify(net, x.to(device)), dim=1).cpu().numpy()
            probs.append(p)
            labels.append(y.numpy())
    return np.concatenate(probs), np.concatenate(labels)


def validation_metrics(net, loaders, device) -> dict:
    out = {}
    p, y = predict(net, loaders["busbra"], device)
    malignant = y == 1
    pred = p.argmax(axis=1)
    out["busbra_auroc_maligno"] = auroc(p[:, 1], malignant)
    out["busbra_canceres_como_normal"] = float((pred[malignant] == 2).mean())
    out["busbra_lesiones_como_normal"] = float((pred == 2).mean())  # todas tienen lesión
    out["busbra_recall_maligno"] = float((pred[malignant] == 1).mean())
    p, y = predict(net, loaders["busi"], device)  # solo monitoreo: nunca una afirmación
    out["busi_val_exactitud_monitoreo"] = float((p.argmax(axis=1) == y).mean())
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--busi", type=Path, required=True)
    parser.add_argument("--busbra", type=Path, required=True)
    parser.add_argument("--particion", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument(
        "--smoke", type=int, default=0, help="Prueba rápida: N imágenes por conjunto"
    )
    parser.add_argument(
        "--resume", action="store_true", help="Reanuda desde OUT/checkpoint.pt (uno por época)"
    )
    args = parser.parse_args()

    import torch
    from export_busi_onnx import load_network, sha256

    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    args.out.mkdir(parents=True, exist_ok=True)

    busi_train, busi_val = busi_items(args.busi)
    bra = busbra_items(args.busbra, args.particion)
    train_items = busi_train + bra["entrenamiento"]
    val = {"busbra": bra["validacion"], "busi": busi_val}
    if args.smoke:
        rng = random.Random(SEED)
        train_items = rng.sample(train_items, min(args.smoke, len(train_items)))
        val = {k: v[: args.smoke] for k, v in val.items()}

    counts = np.bincount([label for _, label, _ in train_items], minlength=3)
    weights = torch.tensor(counts.sum() / (3 * np.maximum(counts, 1)), dtype=torch.float32)
    shuffle_gen = torch.Generator()
    loader = torch.utils.data.DataLoader(
        Images(train_items, train=True),
        batch_size=args.batch,
        shuffle=True,
        generator=shuffle_gen,
        num_workers=args.workers,
        drop_last=False,
    )
    val_loaders = {
        k: torch.utils.data.DataLoader(
            Images(v, train=False), batch_size=32, num_workers=args.workers
        )
        for k, v in val.items()
    }

    net, meta = load_network(args.package)
    net.to(device)
    base_sha = sha256(args.package / "model" / "busi_efficientnet_b0_v1.pt")
    loss_fn = torch.nn.CrossEntropyLoss(weight=weights.to(device))
    config = {
        "seed": SEED,
        "device": str(device),
        "train_images": len(train_items),
        "train_per_class": dict(zip(CLASSES, counts.tolist(), strict=True)),
        "class_weights": dict(zip(CLASSES, [round(float(w), 4) for w in weights], strict=True)),
        "stages": STAGES,
        "patience": PATIENCE,
        "base_checkpoint_sha256": base_sha,
        "torch": torch.__version__,
    }
    (args.out / "config.json").write_text(json.dumps(config, indent=1), encoding="utf-8")
    print(json.dumps(config, indent=1))

    ckpt_path = args.out / "checkpoint.pt"
    state = {
        "history": [],
        "best": None,
        "best_row": None,
        "best_score": -math.inf,
        "stale": 0,
        "epoch": 0,
        "stage_idx": 0,
        "stage_epoch": 0,  # épocas terminadas de la etapa en curso
        "optimizer": None,
        "done": False,
    }
    if args.resume and ckpt_path.exists():
        # Checkpoint propio, pero se carga igual de seguro (solo tensores y tipos simples)
        saved = torch.load(ckpt_path, map_location=device, weights_only=True)
        if saved.get("base_checkpoint_sha256") != base_sha or saved.get("seed") != SEED:
            raise SystemExit("El checkpoint no corresponde a este modelo base o semilla")
        net.load_state_dict(saved["model"])
        state.update({k: saved[k] for k in state if k in saved})
        print(f"Reanudando tras la época {state['epoch']} (etapa {state['stage_idx'] + 1})")
    elif ckpt_path.exists():
        raise SystemExit(f"Ya existe {ckpt_path}: usa --resume o bórralo para empezar de cero")
    else:
        initial = validation_metrics(net, val_loaders, device)
        state["history"].append({"epoch": 0, "stage": "inicial", **initial})
        print("inicial", json.dumps(initial))

    def save_checkpoint(optimizer) -> None:
        payload = {
            **state,
            "optimizer": optimizer.state_dict() if optimizer is not None else None,
            "model": net.state_dict(),
            "base_checkpoint_sha256": base_sha,
            "seed": SEED,
        }
        tmp = ckpt_path.with_suffix(".tmp")
        torch.save(payload, tmp)
        tmp.replace(ckpt_path)  # atómico: un corte nunca deja un checkpoint a medias
        (args.out / "historial.json").write_text(
            json.dumps(state["history"], indent=1), encoding="utf-8"
        )

    while not state["done"] and state["stage_idx"] < len(STAGES):
        stage_name, stage, lr, max_epochs = STAGES[state["stage_idx"]]
        trainable = set_stage(net, stage)
        optimizer = torch.optim.AdamW(trainable, lr=lr, weight_decay=1e-4)
        if state["optimizer"] is not None:  # solo al reanudar dentro de la misma etapa
            optimizer.load_state_dict(state["optimizer"])
            state["optimizer"] = None
        while state["stage_epoch"] < max_epochs:
            state["epoch"] += 1
            epoch = state["epoch"]
            loader.dataset.epoch = epoch
            shuffle_gen.manual_seed(SEED + epoch)  # orden reproducible al reanudar
            net.train()
            eval_mode_batchnorm(net)
            start, total, seen = time.time(), 0.0, 0
            for x, y in loader:
                x, y = x.to(device), y.to(device)
                optimizer.zero_grad(set_to_none=True)
                loss = loss_fn(classify(net, x), y)
                loss.backward()
                optimizer.step()
                total += float(loss) * len(y)
                seen += len(y)
            metrics = validation_metrics(net, val_loaders, device)
            row = {
                "epoch": epoch,
                "stage": stage_name,
                "loss": total / max(seen, 1),
                "seconds": round(time.time() - start, 1),
                **metrics,
            }
            state["history"].append(row)
            print(json.dumps(row), flush=True)
            score = metrics["busbra_auroc_maligno"] or 0.0
            # Desempate: menos cánceres predichos como normal
            score -= 1e-3 * metrics["busbra_canceres_como_normal"]
            if score > state["best_score"]:
                state["best_score"], state["stale"] = score, 0
                state["best"] = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
                state["best_row"] = row
            elif stage_name != STAGES[0][0]:
                state["stale"] += 1
            state["stage_epoch"] += 1
            if state["stale"] >= PATIENCE:
                print(f"Parada temprana en la época {epoch}")
                state["done"] = True
                save_checkpoint(None)
                break
            if state["stage_epoch"] >= max_epochs:  # la etapa siguiente empieza su optimizador
                state["stage_idx"] += 1
                state["stage_epoch"] = 0
                save_checkpoint(None)
                break  # sale al bucle de etapas: congelado y optimizador de la etapa siguiente
            else:
                save_checkpoint(optimizer)
    state["done"] = True
    save_checkpoint(None)
    best, best_row = state["best"], state["best_row"]

    payload = {
        "model_state_dict": best,
        "vision_version": NEW_VERSION,
        "image_size": int(meta["image_size"]),
        "num_classes": 3,
        "trained_at": datetime.now(UTC).isoformat(),
        "metrics": {
            k: float(v) for k, v in best_row.items() if isinstance(v, int | float) and v is not None
        },
        "base_checkpoint_sha256": base_sha,
    }
    path = args.out / f"{NEW_VERSION}.pt"
    torch.save(payload, path)
    print("Mejor época:", best_row["epoch"], "| checkpoint:", path, "| sha256:", sha256(path))


if __name__ == "__main__":
    main()
