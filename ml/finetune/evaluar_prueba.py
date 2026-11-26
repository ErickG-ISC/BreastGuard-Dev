"""Evaluación FINAL del fine-tuning en la PRUEBA de BUS-BRA. Se usa UNA sola vez (rama ml-finetune).

Se compara el modelo ajustado con el modelo ACTUAL en los mismos pacientes de prueba
(`particion_busbra.csv`, partición `prueba`, una imagen por paciente: la primera por ID), con el
preprocesamiento exacto de BreastGuard. Al terminar escribe un SELLO (`PRUEBA_USADA.json`) con el
SHA-256 del checkpoint y los resultados; si el sello ya existe, se niega a volver a evaluar
(`--mostrar` solo vuelve a imprimir lo guardado).

Criterios de éxito (fijados ANTES de ver la prueba; versión final del 25/11/2026):
  1. AUROC de maligno (maligno contra el resto) >= 0.85, estimación puntual (IC informado);
  2. NO EMPEORA frente al modelo actual en los mismos pacientes (estimaciones puntuales): AUROC
     de maligno y recall de maligno >= los del actual, y cánceres predichos como normal <= los del
     actual. La especificidad se informa (con su IC) pero no es criterio;
  3. sin alarma de ATAJO POR LA FUENTE. Regla fijada de antemano: hay alarma si la fracción de
     lesiones predichas como normal en la prueba de BUS-BRA es menor que la mitad de la de las
     lesiones de la validación de BUSI y la diferencia absoluta supera 5 puntos (el modelo diría
     "normal" según el origen de la imagen y no por lo que ve). BUSI se usa SOLO para este
     diagnóstico, nunca para afirmar desempeño.
El criterio anterior de <= 5 % de cánceres como normal se sigue informando, pero ya no decide.
También informa recall, especificidad, matriz, resultados por equipo y el efecto de los umbrales
vigentes con la política "el modelo nunca tranquiliza". Intervalos bootstrap del 95 %.

Uso: python ml/finetune/evaluar_prueba.py --package ml/candidato/busi_standalone \
        --checkpoint ml/candidato/finetune/busi_busbra_ft_v1.pt --busi ml/datos/busi \
        --busbra ml/datos/busbra --particion ml/finetune/particion_busbra.csv \
        --out ml/candidato/finetune
"""

import argparse
import csv
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "ml"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

CLASSES = ("benign", "malignant", "normal")
CANONICAL = ("benigno", "maligno", "normal")
AUROC_MIN, CANCER_AS_NORMAL_MAX = 0.85, 0.05
BOOTSTRAP, SEED = 1000, 20261124


def test_patients(busbra: Path, particion: Path, which: str = "prueba") -> list[dict]:
    part = {r["Case"]: r["particion"] for r in csv.DictReader(particion.open(encoding="utf-8"))}
    by_case: dict[str, list] = {}
    for r in csv.DictReader((busbra / "bus_data.csv").open(encoding="utf-8-sig", newline="")):
        if part[r["Case"]] == which:
            by_case.setdefault(r["Case"], []).append(r)
    return [sorted(rs, key=lambda r: r["ID"])[0] for rs in by_case.values()]


def probabilities(net, paths: list[Path]) -> np.ndarray:
    import cv2
    import torch
    from train import classify

    from backend.app.ml.preprocess import gray3_area_imagenet

    net.eval()
    out = []
    with torch.no_grad():
        for path in paths:
            gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            x = torch.from_numpy(gray3_area_imagenet(gray, (224, 224)))
            out.append(torch.softmax(classify(net, x), dim=1).numpy()[0])
    return np.array(out)


def summary(probs: np.ndarray, malignant: np.ndarray, devices: list[str]) -> dict:
    from train import auroc

    pred = probs.argmax(axis=1)
    rng = np.random.default_rng(SEED)
    pos, neg = np.flatnonzero(malignant), np.flatnonzero(~malignant)

    def metrics(idx):
        m, p, pr = malignant[idx], pred[idx], probs[idx]
        return {
            "auroc_maligno": auroc(pr[:, 1], m),
            "canceres_como_normal": float((p[m] == 2).mean()),
            "lesiones_como_normal": float((p == 2).mean()),
            "recall_maligno": float((p[m] == 1).mean()),
            "especificidad": float((p[~m] != 1).mean()),
        }

    point = metrics(np.arange(len(pred)))
    samples = {k: [] for k in point}
    for _ in range(BOOTSTRAP):
        idx = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        for k, v in metrics(idx).items():
            samples[k].append(v)
    out = {
        k: {
            "valor": round(point[k], 4),
            "ic95": [round(float(np.percentile(s, q)), 4) for q in (2.5, 97.5)],
        }
        for k, s in samples.items()
    }
    out["matriz"] = {
        real: {
            CANONICAL[j]: int(((malignant == (real == "maligno")) & (pred == j)).sum())
            for j in range(3)
        }
        for real in ("benigno", "maligno")
    }
    out["por_equipo"] = {}
    for device in sorted(set(devices)):
        idx = np.array([i for i, d in enumerate(devices) if d == device])
        if (malignant[idx]).any() and (~malignant[idx]).any():
            out["por_equipo"][device] = {
                k: round(v, 4) for k, v in metrics(idx).items() if v is not None
            }
    return out


def policy_effect(probs: np.ndarray, malignant: np.ndarray) -> dict:
    """Niveles con los umbrales vigentes y la política 'el modelo nunca tranquiliza'."""
    from backend.app.ml.quality import prediction_flags
    from backend.app.ml.report import build_report
    from backend.app.ml.runtime import Prediction
    from backend.app.ml.settings import MLSettings

    settings = MLSettings()
    table = {}
    for real, sel in (("benigno", ~malignant), ("maligno", malignant)):
        levels: dict[str, int] = {}
        for p in probs[sel]:
            pred = Prediction(dict(zip(CANONICAL, map(float, p), strict=True)), np.zeros((1, 1, 1)))
            flags = prediction_flags(pred, settings)
            level = build_report(pred.predicted_class, pred.confidence, flags, False, settings)[
                "level"
            ]
            levels[level] = levels.get(level, 0) + 1
        table[real] = levels
    return table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--busi", type=Path, required=True)
    parser.add_argument("--busbra", type=Path, required=True)
    parser.add_argument("--particion", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mostrar", action="store_true", help="Solo imprime el sello guardado")
    parser.add_argument(
        "--ensayo",
        action="store_true",
        help="Ensayo del código con los pacientes de VALIDACIÓN; nunca toca la prueba ni el sello",
    )
    args = parser.parse_args()
    seal = args.out / ("ENSAYO_VALIDACION.json" if args.ensayo else "PRUEBA_USADA.json")
    if args.mostrar:
        print(seal.read_text(encoding="utf-8"))
        return
    if seal.exists() and not args.ensayo:
        raise SystemExit(f"La prueba ya se usó ({seal}). No se vuelve a evaluar: usa --mostrar.")

    import torch
    from export_busi_onnx import load_network, sha256
    from train import busi_items

    base, _ = load_network(args.package)  # modelo ACTUAL (carga segura)
    tuned, _ = load_network(args.package)
    payload = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    tuned.load_state_dict(payload["model_state_dict"], strict=True)

    rows = test_patients(args.busbra, args.particion, "validacion" if args.ensayo else "prueba")
    paths = [args.busbra / f"{r['ID']}.png" for r in rows]
    malignant = np.array([r["Pathology"] == "malignant" for r in rows])
    devices = [r["Device"] for r in rows]
    _train, busi_val = busi_items(args.busi)
    busi_lesions = [p for p, label, _ in busi_val if label in (0, 1)]

    result = {
        "fecha": datetime.now(UTC).isoformat(),
        "particion_evaluada": "validacion (ENSAYO, no es la prueba)" if args.ensayo else "prueba",
        "checkpoint": str(args.checkpoint),
        "checkpoint_sha256": sha256(args.checkpoint),
        "pacientes_prueba": {
            "total": len(rows),
            "malignos": int(malignant.sum()),
            "benignos": int((~malignant).sum()),
        },
        "criterios": {
            "auroc_maligno_min": AUROC_MIN,
            "canceres_como_normal_max": CANCER_AS_NORMAL_MAX,
        },
    }
    for name, net in (("actual", base), ("ajustado", tuned)):
        probs = probabilities(net, paths)
        busi_rate = float((probabilities(net, busi_lesions).argmax(axis=1) == 2).mean())
        s = summary(probs, malignant, devices)
        bra_rate = s["lesiones_como_normal"]["valor"]
        s["diagnostico_atajo"] = {
            "lesiones_busbra_prueba_como_normal": bra_rate,
            "lesiones_busi_validacion_como_normal": round(busi_rate, 4),
            "alarma": bool(bra_rate < busi_rate / 2 and busi_rate - bra_rate > 0.05),
            "nota": "BUSI solo como diagnóstico de atajo; nunca como desempeño",
        }
        s["efecto_umbrales_y_politica"] = policy_effect(probs, malignant)
        result[name] = s
    t = result["ajustado"]
    b = result["actual"]
    result["cumple"] = {
        "auroc": t["auroc_maligno"]["valor"] >= AUROC_MIN,
        "no_empeora": (
            t["auroc_maligno"]["valor"] >= b["auroc_maligno"]["valor"]
            and t["recall_maligno"]["valor"] >= b["recall_maligno"]["valor"]
            and t["canceres_como_normal"]["valor"] <= b["canceres_como_normal"]["valor"]
        ),
        "sin_atajo": not t["diagnostico_atajo"]["alarma"],
    }
    result["cumple"]["todo"] = all(result["cumple"].values())
    result["informativo"] = {
        "canceres_como_normal_max_5": t["canceres_como_normal"]["valor"] <= CANCER_AS_NORMAL_MAX,
        "epoca_del_checkpoint": payload.get("metrics", {}).get("epoch"),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    seal.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
