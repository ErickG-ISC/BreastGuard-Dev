"""Piezas de ml/evaluate_candidate.py (ADR 0017): AUROC, particiones, máscaras e intervalos."""

import importlib.util
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "ml" / "evaluate_candidate.py"
spec = importlib.util.spec_from_file_location("evaluate_candidate", SCRIPT)
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def test_auroc_casos_conocidos():
    positive = np.array([True, True, False, False])
    assert ev.auroc(np.array([0.9, 0.8, 0.2, 0.1]), positive) == 1.0
    assert ev.auroc(np.array([0.1, 0.2, 0.8, 0.9]), positive) == 0.0
    assert ev.auroc(np.array([0.5, 0.5, 0.5, 0.5]), positive) == 0.5  # empates
    assert ev.auroc(np.array([0.5, 0.5]), np.array([True, True])) is None


def test_auroc_igual_a_la_definicion_por_pares():
    rng = np.random.default_rng(1)
    scores = rng.integers(0, 10, 60).astype(float)  # con empates
    positive = rng.random(60) < 0.4
    pos, neg = scores[positive], scores[~positive]
    pairs = (pos[:, None] > neg[None, :]).mean() + 0.5 * (pos[:, None] == neg[None, :]).mean()
    assert ev.auroc(scores, positive) == pytest.approx(pairs)


def test_excluye_mascaras_y_cuenta_por_clase(tmp_path):
    for cls in ("benign", "malignant", "normal"):
        (tmp_path / cls).mkdir()
        (tmp_path / cls / f"{cls} (1).png").write_bytes(b"x")
        (tmp_path / cls / f"{cls} (1)_mask.png").write_bytes(b"x")
        (tmp_path / cls / f"{cls} (1)_mask_1.png").write_bytes(b"x")
    items, counts = ev.list_images(tmp_path, ("benign", "malignant", "normal"))
    assert counts == {"benign": 1, "malignant": 1, "normal": 1}
    assert all("_mask" not in p.name for p, _ in items)
    assert {label for _, label in items} == {"benigno", "maligno", "normal"}


def test_particion_estable_y_sin_cruce():
    paths = [Path(f"benign ({i}).png") for i in range(200)]
    first = [ev.partition(p, 0.5) for p in paths]
    assert first == [ev.partition(p, 0.5) for p in paths]  # mismo nombre, misma partición
    assert 60 < first.count("umbrales") < 140  # reparto razonable


def test_metricas_y_bootstrap_tres_clases():
    classes = ["benigno", "maligno", "normal"]
    labels = ["benigno"] * 20 + ["maligno"] * 20 + ["normal"] * 20
    probs = np.array([[0.8, 0.1, 0.1]] * 20 + [[0.1, 0.8, 0.1]] * 20 + [[0.1, 0.1, 0.8]] * 20)
    m = ev.metrics(labels, probs, classes, binary=False)
    assert m["exactitud"] == 1.0 and m["recall"]["maligno"] == 1.0
    assert m["auroc_uno_contra_todos"]["maligno"] == 1.0
    intervals = ev.bootstrap(labels, probs, classes, binary=False)
    assert intervals["recall_maligno"] == [1.0, 1.0]


def test_modo_binario_maligno_contra_resto():
    classes = ["benigno", "maligno", "normal"]
    labels = ["benigno", "maligno", "maligno", "benigno"]
    probs = np.array([[0.7, 0.2, 0.1], [0.2, 0.7, 0.1], [0.6, 0.3, 0.1], [0.1, 0.1, 0.8]])
    m = ev.metrics(labels, probs, classes, binary=True)
    assert m["recall_maligno"] == 0.5
    assert m["especificidad_maligno"] == 1.0
    assert "exactitud" not in m  # sin clase normal no se reporta exactitud de 3 clases
