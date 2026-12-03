"""Partición POR PACIENTE de BUS-BRA para el fine-tuning (rama ml-finetune). Solo desarrollo.

- Unidad: el paciente (columna `Case`); todas sus imágenes van a la misma partición (sin fuga).
- 60/20/20 (entrenamiento / validación / prueba), estratificada por `Pathology` × `Device`.
- Semilla fija; se guarda en el propio CSV (columna `semilla`) junto con la partición de cada
  paciente. El CSV se versiona y lleva SOLO el número de caso, la partición y la semilla: ni
  imágenes ni datos clínicos (la patología y el equipo se leen siempre de `bus_data.csv`, que no
  se versiona).

Uso: python ml/finetune/split_busbra.py --csv ml/datos/busbra/bus_data.csv \
        --out ml/finetune/particion_busbra.csv
"""

import argparse
import collections
import csv
import random
from pathlib import Path

SEED = 20261124
FRACTIONS = (("entrenamiento", 0.6), ("validacion", 0.2), ("prueba", 0.2))


def allocate(n: int) -> list[str]:
    """Reparto de n pacientes en las tres particiones por mayor resto (suma exacta n)."""
    raw = [(name, n * f) for name, f in FRACTIONS]
    counts = {name: int(x) for name, x in raw}
    rest = n - sum(counts.values())
    for name, _x in sorted(raw, key=lambda t: t[1] - int(t[1]), reverse=True)[:rest]:
        counts[name] += 1
    return [name for name, _ in FRACTIONS for _ in range(counts[name])]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    rows = list(csv.DictReader(args.csv.open(encoding="utf-8-sig", newline="")))
    cases: dict[str, dict] = {}
    for r in rows:
        case = cases.setdefault(r["Case"], {"pathology": r["Pathology"], "devices": set(), "n": 0})
        if case["pathology"] != r["Pathology"]:
            raise SystemExit(f"El caso {r['Case']} mezcla patologías")
        case["devices"].add(r["Device"])
        case["n"] += 1
    strata = collections.defaultdict(list)
    for case_id, c in cases.items():
        device = sorted(c["devices"])[0] if len(c["devices"]) == 1 else "mixto"
        c["device"] = device
        strata[(c["pathology"], device)].append(case_id)

    rng = random.Random(SEED)
    assignment = {}
    for key in sorted(strata):
        ids = sorted(strata[key], key=int)
        rng.shuffle(ids)
        for case_id, part in zip(ids, allocate(len(ids)), strict=True):
            assignment[case_id] = part

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["Case", "particion", "semilla"])
        for case_id in sorted(assignment, key=int):
            writer.writerow([case_id, assignment[case_id], SEED])

    summary = collections.Counter((assignment[k], cases[k]["pathology"]) for k in assignment)
    for part, _ in FRACTIONS:
        print(part, {p: summary[(part, p)] for p in ("benign", "malignant")})


if __name__ == "__main__":
    main()
