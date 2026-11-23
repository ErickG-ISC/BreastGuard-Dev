"""Evaluación de un modelo candidato sobre imágenes etiquetadas (ADR 0017). NO se despliega.

Evalúa EXACTAMENTE lo que sirve el servidor: lectura con `service.prepare_image` (EXIF, tamaño),
controles de calidad (`quality.check_image`), el mismo predictor (`runtime.build_predictor`) y los
umbrales vigentes (`MLSettings`). Sin dependencias nuevas (AUROC y bootstrap en numpy).

Datos: una carpeta con subcarpetas por clase. Se EXCLUYEN las máscaras (`_mask` en el nombre).
  - BUSI (por defecto): benign/, malignant/, normal/.
  - Externa binaria (--binary, p. ej. BUS-BRA): benign/ y malignant/. Sin clase normal: se evalúa
    MALIGNO CONTRA EL RESTO (probabilidad de maligno). Es un CAMBIO DE DOMINIO (otros equipos,
    otro país): se reporta aparte y no se mezcla con BUSI.

Particiones (ajuste D de ADR 0017): `--split umbrales:reporte` (por defecto 0.5) separa las
imágenes por un hash del nombre de archivo, estratificado por clase. Los umbrales se estudian SOLO
con la partición "umbrales" (salida --csv para ml_tools/threshold_effect.py); las métricas que
irían a la ficha se miden SOLO en la partición "reporte". Nunca se ajusta sobre lo que se reporta.

ADVERTENCIA: con imágenes de BUSI las cifras pueden estar INFLADAS: no se sabe qué imágenes vio el
modelo al entrenarse, y BUSI no trae identificador de paciente (puede haber varias imágenes de la
misma paciente en particiones distintas). Una prueba externa (BUS-BRA) es más honesta.

Uso (entorno del servidor, en Linux; ver ADR 0017):
    python ml/evaluate_candidate.py --model-dir ml/candidato/serve --data ml/datos/busi \
        --csv ml/candidato/out/umbrales.csv --json ml/candidato/out/evaluacion.json
    python ml/evaluate_candidate.py --model-dir ml/candidato/serve --data ml/datos/busbra --binary
"""

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}
BOOTSTRAP = 1000
SEED = 20261123
CANONICAL = {"benign": "benigno", "malignant": "maligno", "normal": "normal"}


def list_images(root: Path, classes: tuple[str, ...]) -> tuple[list[tuple[Path, str]], dict]:
    items, counts = [], {}
    for folder in classes:
        files = sorted(
            p
            for p in (root / folder).glob("*")
            if p.suffix.lower() in IMAGE_EXTS and "_mask" not in p.stem.lower()
        )
        counts[folder] = len(files)
        items += [(p, CANONICAL[folder]) for p in files]
    return items, counts


def partition(path: Path, fraction: float) -> str:
    """Asignación estable por hash del nombre (no depende del orden ni de la semilla global)."""
    digest = int(hashlib.sha256(path.name.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "umbrales" if digest < fraction else "reporte"


def auroc(scores: np.ndarray, positive: np.ndarray) -> float | None:
    """AUROC por Mann-Whitney con rangos promedio (empates). None si falta una de las clases."""
    n_pos, n_neg = int(positive.sum()), int((~positive).sum())
    if not n_pos or not n_neg:
        return None
    order = scores.argsort(kind="mergesort")
    ranks = np.empty(len(scores))
    sorted_scores = scores[order]
    i = 0
    while i < len(scores):
        j = i
        while j + 1 < len(scores) and sorted_scores[j + 1] == sorted_scores[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    return float((ranks[positive].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def metrics(labels: list[str], probs: np.ndarray, classes: list[str], binary: bool) -> dict:
    y = np.array(labels)
    pred = np.array(classes)[probs.argmax(axis=1)]
    out: dict = {"n": len(y)}
    malignant = probs[:, classes.index("maligno")]
    if binary:
        positive = y == "maligno"
        predicted = pred == "maligno"
        out["recall_maligno"] = _ratio((predicted & positive).sum(), positive.sum())
        out["especificidad_maligno"] = _ratio((~predicted & ~positive).sum(), (~positive).sum())
        out["auroc_maligno_vs_resto"] = auroc(malignant, positive)
        out["matriz_maligno_vs_resto"] = {
            "real_maligno": {
                "pred_maligno": int((predicted & positive).sum()),
                "pred_otro": int((~predicted & positive).sum()),
            },
            "real_otro": {
                "pred_maligno": int((predicted & ~positive).sum()),
                "pred_otro": int((~predicted & ~positive).sum()),
            },
        }
        return out
    out["exactitud"] = _ratio((pred == y).sum(), len(y))
    out["matriz_confusion"] = {
        real: {p: int(((y == real) & (pred == p)).sum()) for p in classes} for real in classes
    }
    out["recall"] = {c: _ratio(((y == c) & (pred == c)).sum(), (y == c).sum()) for c in classes}
    out["auroc_uno_contra_todos"] = {c: auroc(probs[:, classes.index(c)], y == c) for c in classes}
    return out


def _ratio(num, den) -> float | None:
    return float(num) / float(den) if den else None


def bootstrap(labels: list[str], probs: np.ndarray, classes: list[str], binary: bool) -> dict:
    """Intervalos percentil 2.5–97.5 con remuestreo estratificado por clase real."""
    rng = np.random.default_rng(SEED)
    y = np.array(labels)
    groups = [np.flatnonzero(y == c) for c in sorted(set(labels))]
    keys = (
        ("recall_maligno", "auroc_maligno_vs_resto")
        if binary
        else ("exactitud", "recall_maligno", "auroc_maligno")
    )
    samples: dict[str, list[float]] = {k: [] for k in keys}
    for _ in range(BOOTSTRAP):
        idx = np.concatenate([rng.choice(g, size=len(g), replace=True) for g in groups])
        m = metrics(list(y[idx]), probs[idx], classes, binary)
        values = {
            "exactitud": m.get("exactitud"),
            "recall_maligno": m.get("recall_maligno", (m.get("recall") or {}).get("maligno")),
            "auroc_maligno": (m.get("auroc_uno_contra_todos") or {}).get("maligno"),
            "auroc_maligno_vs_resto": m.get("auroc_maligno_vs_resto"),
        }
        for k in keys:
            if values[k] is not None:
                samples[k].append(values[k])
    return {
        k: [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)]
        for k, v in samples.items()
        if v
    }


def distribution(labels: list[str], probs: np.ndarray, classes: list[str]) -> dict:
    """Probabilidad máxima y de maligno por clase real (cuartiles), sin tocar nada."""
    y = np.array(labels)
    out = {}
    for c in sorted(set(labels)):
        sel = probs[y == c]
        out[c] = {
            "n": int(len(sel)),
            "confianza_max_cuartiles": np.round(
                np.percentile(sel.max(axis=1), [0, 25, 50, 75, 100]), 3
            ).tolist(),
            "p_maligno_cuartiles": np.round(
                np.percentile(sel[:, classes.index("maligno")], [0, 25, 50, 75, 100]), 3
            ).tolist(),
        }
    return out


def current_thresholds_effect(labels, probs, classes) -> dict:
    """Niveles del reporte y "sospechoso" con los umbrales VIGENTES (misma regla que el panel)."""
    sys.path.insert(0, str(REPO))
    from backend.app.ml.settings import MLSettings
    from backend.ml_tools.threshold_effect import evaluate

    settings = MLSettings()
    table: dict = {}
    for label, p in zip(labels, probs, strict=True):
        result = evaluate(classes, p, 1.0, settings)
        row = table.setdefault(label, {"niveles": {}, "sospechoso": 0, "n": 0})
        row["n"] += 1
        row["niveles"][result["level"]] = row["niveles"].get(result["level"], 0) + 1
        row["sospechoso"] += int(result["suspicious"])
    return table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--binary", action="store_true", help="Solo benign/ y malignant/ (BUS-BRA)")
    parser.add_argument("--split", type=float, default=0.5, help="Fracción para 'umbrales'")
    parser.add_argument(
        "--csv", type=Path, help="CSV de la partición 'umbrales' para threshold_effect"
    )
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()

    sys.path.insert(0, str(REPO))
    from backend.app.ml.config import ModelCard
    from backend.app.ml.quality import ImageQualityError, check_image
    from backend.app.ml.runtime import build_predictor
    from backend.app.ml.service import prepare_image
    from backend.app.ml.settings import MLSettings

    card = ModelCard.load(args.model_dir / "model_card.json")
    predictor = build_predictor(args.model_dir, card)
    settings = MLSettings()
    folders = ("benign", "malignant") if args.binary else ("benign", "malignant", "normal")
    items, counts = list_images(args.data, folders)
    if not items:
        raise SystemExit(f"No hay imágenes en {args.data} ({', '.join(folders)})")

    classes = list(card.classes)
    rows, rejected = [], {}
    for path, label in items:
        try:
            image = prepare_image(path.read_bytes(), settings)
            issues = check_image(image, settings)
            if issues:
                raise ImageQualityError(issues)
        except ImageQualityError as exc:
            code = exc.issues[0].code if getattr(exc, "issues", None) else "rechazo"
            rejected[code] = rejected.get(code, 0) + 1
            continue
        probs = predictor.predict(image).probabilities
        rows.append(
            (path, label, np.array([probs[c] for c in classes]), partition(path, args.split))
        )

    report = {
        "modelo": card.model_version,
        "datos": str(args.data),
        "modo": "maligno contra resto (externa, cambio de dominio)" if args.binary else "3 clases",
        "imagenes_por_clase": counts,
        "rechazadas_por_calidad": rejected,
        "advertencia": (
            "Prueba externa: cambio de dominio respecto de BUSI; sin clase normal."
            if args.binary
            else "Con BUSI las cifras pueden estar infladas: no se sabe qué imágenes vio el modelo."
        ),
        "particiones": {},
    }
    for name in ("umbrales", "reporte"):
        part = [r for r in rows if r[3] == name]
        if not part:
            continue
        labels = [r[1] for r in part]
        probs = np.stack([r[2] for r in part])
        entry = {
            "metricas": metrics(labels, probs, classes, args.binary),
            "intervalos_bootstrap_95": bootstrap(labels, probs, classes, args.binary),
        }
        if name == "umbrales":
            entry["distribucion"] = distribution(labels, probs, classes)
            entry["efecto_umbrales_vigentes"] = current_thresholds_effect(labels, probs, classes)
        report["particiones"][name] = entry

    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["label", *classes])
            for _path, label, probs, part in rows:
                if part == "umbrales":
                    writer.writerow([label, *[f"{p:.6f}" for p in probs]])
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
