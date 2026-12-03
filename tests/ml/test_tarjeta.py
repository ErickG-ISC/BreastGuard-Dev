"""Tarjeta del modelo v2 (ADR 0014): calibración, versión del preprocesamiento y vista pública."""

import numpy as np
import pytest
from PIL import Image

from backend.app.ml.config import ModelCard, ModelCardError
from backend.app.ml.preprocess import PREPROCESSING_VERSION
from backend.app.ml.runtime import FakePredictor
from backend.app.ml.service import run_analysis
from backend.app.ml.settings import MLSettings

BASE = {
    "model_version": "real-1",
    "preprocessing_version": PREPROCESSING_VERSION,
    "classes": ["normal", "benign", "malignant"],
    "input_size": [224, 224],
    "preprocessing": "raw_0_255",
    "files": {"model.tflite": "a" * 64, "head.npz": "b" * 64},
}


def card(**extra) -> ModelCard:
    return ModelCard.from_dict({**BASE, **extra})


def ultrasound() -> Image.Image:
    rng = np.random.default_rng(1)
    return Image.fromarray(rng.gamma(2.0, 30.0, (300, 400)).clip(0, 255).astype(np.uint8), "L")


class TestCalibracion:
    def test_sin_calibracion_no_cambia_nada(self):
        c = card()
        probs = np.array([0.7, 0.2, 0.1])
        assert c.calibration.apply(probs) is probs
        assert not c.calibrated

    def test_temperatura_mayor_que_uno_reparte_y_conserva_la_clase(self):
        c = card(calibration={"method": "temperature", "temperature": 2.0})
        out = c.calibration.apply(np.array([0.7, 0.2, 0.1]))
        assert out.sum() == pytest.approx(1.0)
        assert int(np.argmax(out)) == 0
        assert out[0] < 0.7  # menos confianza
        # softmax(log p / T) con T = 2 es proporcional a sqrt(p)
        expected = np.sqrt([0.7, 0.2, 0.1]) / np.sqrt([0.7, 0.2, 0.1]).sum()
        assert np.allclose(out, expected)

    def test_temperatura_menor_que_uno_concentra(self):
        c = card(calibration={"method": "temperature", "temperature": 0.5})
        assert c.calibration.apply(np.array([0.7, 0.2, 0.1]))[0] > 0.7

    def test_probabilidad_cero_no_rompe(self):
        c = card(calibration={"method": "temperature", "temperature": 1.5})
        out = c.calibration.apply(np.array([1.0, 0.0, 0.0]))
        assert np.isfinite(out).all() and out.sum() == pytest.approx(1.0)

    def test_el_analisis_usa_la_confianza_calibrada(self):
        """La confianza del reporte y los umbrales se aplican a la probabilidad CALIBRADA."""
        raw = {"normal": 0.9, "benigno": 0.07, "maligno": 0.03}
        plain = run_analysis(ultrasound(), FakePredictor(card(), raw), MLSettings())
        calibrated_card = card(calibration={"method": "temperature", "temperature": 3.0})
        hot = run_analysis(ultrasound(), FakePredictor(calibrated_card, raw), MLSettings())
        assert plain.confidence == pytest.approx(0.9)
        assert hot.confidence < 0.6  # con T = 3 la confianza cae por debajo del mínimo
        assert hot.status == "inconclusive"
        assert sum(hot.probabilities.values()) == pytest.approx(1.0)


class TestValidacion:
    @pytest.mark.parametrize(
        "calibration",
        [
            {"method": "temperature", "temperature": 0},
            {"method": "temperature", "temperature": 100},
            {"method": "temperature", "temperature": "2"},
            {"method": "temperature", "temperature": float("nan")},
            {"method": "platt", "a": 1},
            "temperature",
        ],
    )
    def test_calibracion_invalida_no_carga(self, calibration):
        with pytest.raises(ModelCardError):
            card(calibration=calibration)

    def test_modelo_real_sin_version_de_preprocesamiento_no_carga(self):
        data = {k: v for k, v in BASE.items() if k != "preprocessing_version"}
        with pytest.raises(ModelCardError, match="preprocessing_version"):
            ModelCard.from_dict(data)

    def test_demo_sin_version_si_carga(self):
        data = {k: v for k, v in BASE.items() if k != "preprocessing_version"}
        assert ModelCard.from_dict({**data, "is_demo": True}).preprocessing_version is None

    @pytest.mark.parametrize("version", [PREPROCESSING_VERSION + 1, 0, True, "1"])
    def test_otra_version_de_preprocesamiento_no_carga(self, version):
        with pytest.raises(ModelCardError):
            card(preprocessing_version=version)

    @pytest.mark.parametrize(
        "metrics",
        [
            {"confusion_matrix": [[1, 2], [3, 4]]},
            {"confusion_matrix": [[1, 2, 3], [4, 5, 6], [7, 8, 9.5]]},
            {"confusion_matrix": [[1, 2, 3], [4, 5, 6], [7, 8, -1]]},
            {"per_class": {"tumor": {"sensitivity": 0.9}}},
            {"sensitivity_malignant": "alta"},
            {"auc": float("inf")},
            ["no es objeto"],
        ],
    )
    def test_metricas_invalidas_no_cargan(self, metrics):
        with pytest.raises(ModelCardError):
            card(metrics=metrics)

    @pytest.mark.parametrize(
        "extra",
        [
            {"limitations": "una sola cadena"},
            {"limitations": ["ok", 3]},
            {"limitations": ["x"] * 31},
            {"description": "x" * 2001},
            {"intended_use": ""},
            {"training": {"dataset": ["lista"]}},
            {"recommended_thresholds": {"confidence_min": "0.6"}},
            {"model_version": "../otro"},
            {"model_version": "a/b"},
            {"model_version": ""},
            {"model_version": 3},
            {"training": {"Ruta del bucket": "x"}},
            {"training": {f"k{i}": i for i in range(31)}},
            {"metrics": {"auc mal": 0.9}},
        ],
    )
    def test_campos_informativos_invalidos_no_cargan(self, extra):
        with pytest.raises(ModelCardError):
            card(**extra)


class TestVistaPublica:
    def test_solo_lo_que_trae_la_ficha_y_sin_huellas(self):
        view = card().public_view()
        assert view == {
            "model_version": "real-1",
            "is_demo": False,
            "classes": ["normal", "benigno", "maligno"],
            "input_size": [224, 224],
            "calibrated": False,
        }

    def test_ficha_completa(self):
        view = card(
            description="EfficientNet-B0 entrenado con BUSI",
            intended_use="Apoyo en ecografía mamaria",
            training={"dataset": "BUSI", "images": 780, "split_by_patient": True},
            metrics={
                "confusion_matrix": [[30, 2, 1], [3, 40, 4], [1, 5, 20]],
                "per_class": {"malignant": {"sensitivity": 0.77, "specificity": 0.94}},
                "ece_before": 0.12,
                "ece_after": 0.04,
                "test_set": "20 % por paciente",
            },
            limitations=["No validado para mastografía"],
            calibration={"method": "temperature", "temperature": 1.4},
            recommended_thresholds={"confidence_min": 0.55},
        ).public_view()
        assert view["metrics"]["per_class"] == {
            "maligno": {"sensitivity": 0.77, "specificity": 0.94}
        }
        assert view["calibration"] == {"method": "temperature", "temperature": 1.4}
        assert view["training"]["images"] == 780
        # Los umbrales recomendados son solo para el equipo: no se publican ni se aplican
        assert "recommended_thresholds" not in view
        assert "files" not in view and "a" * 64 not in str(view)


class TestFichaOnnx:
    """Campos de ADR 0017: motor, salida, origen y métricas no verificadas."""

    ONNX = {
        **BASE,
        "classes": ["benign", "malignant", "normal"],
        "runtime": "onnx",
        "output": "logits",
        "preprocessing": "gray3_area_imagenet",
        "color_mode": "grayscale",
        "files": {"model.onnx": "a" * 64},
    }

    def test_motor_y_archivos(self):
        onnx = ModelCard.from_dict(self.ONNX)
        assert onnx.runtime == "onnx" and onnx.required_files == ("model.onnx",)
        assert onnx.source_classes == ("benign", "malignant", "normal")
        assert card().required_files == ("model.tflite", "head.npz")

    @pytest.mark.parametrize(
        "change",
        [
            {"runtime": "pytorch"},
            {"output": "scores"},
            {"preprocessing": "raw_0_255"},  # NHWC de Keras con el motor ONNX
            {"source": "Onco AI"},
            {"source": {"Origen libre": "x"}},
            {"metrics": {"verified_by_team": "no"}},
        ],
    )
    def test_combinaciones_invalidas_no_cargan(self, change):
        with pytest.raises(ModelCardError):
            ModelCard.from_dict({**self.ONNX, **change})

    def test_litert_no_acepta_el_preprocesamiento_onnx(self):
        with pytest.raises(ModelCardError):
            card(preprocessing="gray3_area_imagenet")

    def test_logits_sin_calibrar_dan_softmax(self):
        onnx = ModelCard.from_dict(self.ONNX)
        probs = onnx.calibration.apply_logits(np.array([1.0, 2.0, 3.0]))
        assert probs.sum() == pytest.approx(1.0) and int(probs.argmax()) == 2


def test_ficha_oficial_del_modelo_busi():
    """ml/cards/busi_efficientnet_b0_v1.json: válida, honesta y sin datos inventados."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "ml" / "cards" / "busi_efficientnet_b0_v1.json"
    raw = path.read_text(encoding="utf-8")
    busi = ModelCard.from_dict(json.loads(raw))
    view = busi.public_view()
    assert busi.runtime == "onnx" and not busi.calibrated and not busi.is_demo
    assert busi.classes == ("benigno", "maligno", "normal")  # orden del origen, por nombre
    assert view["metrics"]["verified_by_team"] is False
    assert "[confirmar autoría y licencia]" in view["source"]["origin"]
    assert "dice" not in view["metrics"]  # la segmentación no se porta
    assert "mastograf" in " ".join(view["limitations"]).lower()
    # El tamaño de la prueba del origen es DESCONOCIDO: se dice así y no se deduce ni se inventa
    assert "se desconocen la partición y el tamaño" in view["metrics"]["notes"].lower()
    assert not {"n", "support", "test_size", "test_set"} & set(view["metrics"])


def test_ficha_v11_con_evaluacion_externa():
    """busi_efficientnet_b0_v1.1: mismos pesos, evaluación externa verificada por el equipo."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "ml" / "cards" / "busi_efficientnet_b0_v1.1.json"
    card = ModelCard.from_dict(json.loads(path.read_text(encoding="utf-8")))
    view = card.public_view()
    assert card.model_version == "busi_efficientnet_b0_v1.1"
    assert card.artifact_version == "busi_efficientnet_b0_v1"  # el mismo .onnx
    external, internal = view["evaluations"]
    assert external["kind"] == "externa" and external["verified_by_team"] is True
    assert external["n"] == 1064
    assert external["per_class_counts"] == {"benigno": 722, "maligno": 342}
    assert external["metrics"] == {
        "recall_malignant": 0.228,
        "specificity": 0.902,
        "auroc_malignant": 0.679,
    }
    assert external["intervals_95"]["recall_malignant"] == [0.181, 0.275]
    assert internal["verified_by_team"] is False
    assert "no es una estimación sobre datos nuevos" in internal["notes"]
    # Las métricas del origen siguen sin verificar; solo la evaluación externa lo está
    assert view["metrics"]["verified_by_team"] is False
    assert "no validado clínicamente" in " ".join(view["limitations"]).lower()


class TestEvaluaciones:
    BASE_EVAL = {
        "dataset": "X",
        "kind": "externa",
        "measured_by": "Equipo",
        "verified_by_team": True,
        "n": 10,
        "metrics": {"recall_malignant": 0.5},
        "intervals_95": {"recall_malignant": [0.2, 0.8]},
    }

    @pytest.mark.parametrize(
        "change",
        [
            {"kind": "otra"},
            {"verified_by_team": "si"},
            {"intervals_95": {"recall_malignant": [0.8, 0.2]}},  # bajo > alto
            {"intervals_95": {"auc": [0.1, 0.2]}},  # intervalo sin métrica
            {"metrics": {"recall_malignant": "alta"}},
            {"per_class_counts": {"tumor": 3}},
            {"url": "https://x"},  # clave no permitida
        ],
    )
    def test_evaluacion_invalida_no_carga(self, change):
        with pytest.raises(ModelCardError):
            card(evaluations=[{**self.BASE_EVAL, **change}])

    def test_artifact_version_invalida(self):
        with pytest.raises(ModelCardError):
            card(artifact_version="../x")
        assert card().artifact_version == "real-1"  # por defecto, la versión de la ficha


def test_ficha_del_fine_tuning_es_honesta():
    """busi_busbra_ft_v1 (ADR 0018): pesos nuevos, métricas del equipo verificadas en la prueba de
    BUS-BRA, pero INTERNAS (mismo hospital), con origen y licencia por confirmar y sus límites."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "ml" / "cards" / "busi_busbra_ft_v1.json"
    card = ModelCard.from_dict(json.loads(path.read_text(encoding="utf-8")))
    view = card.public_view()
    assert card.model_version == "busi_busbra_ft_v1"
    assert card.artifact_version == card.model_version  # pesos propios, no los de v1
    assert card.calibration.temperature == 1.0 and view["calibrated"] is False
    # Origen y licencia: el modelo base sigue sin confirmar; BUS-BRA citado con su licencia
    assert "[confirmar autoría y licencia]" in view["source"]["origin"]
    assert "[confirmar autoría y licencia]" in view["source"]["license"]
    assert "CC BY 4.0" in view["source"]["license"]
    assert "10.1002/mp.16812" in view["source"]["dataset"]
    assert "10.5281/zenodo.8231412" in view["source"]["dataset"]
    # Métricas MEDIDAS por el equipo: verificadas, y dicen que no es una validación externa
    assert view["metrics"]["verified_by_team"] is True
    assert view["metrics"]["auroc_malignant"] == 0.875
    assert "no es una validación externa" in view["metrics"]["notes"].lower()
    evaluations = view["evaluations"]
    assert evaluations and all(
        e["kind"] == "interna" and e["verified_by_team"] is True for e in evaluations
    )
    test = evaluations[0]
    assert test["n"] == 211 and test["per_class_counts"] == {"benigno": 143, "maligno": 68}
    assert test["intervals_95"]["auroc_malignant"] == [0.82, 0.919]
    # Límites que no pueden faltar
    text = " ".join(view["limitations"]).lower()
    for phrase in (
        "no es una validación externa",
        "0.679",
        "no está calibrada",
        "clase normal no tiene validación independiente",
        "demo estuvieron en el entrenamiento",
        "8 de 68",
        "no validado clínicamente",
        "mastografías",
    ):
        assert phrase in text, phrase


def test_render_yaml_fija_la_ficha_versionada():
    """MODEL_PREFIX y MODEL_CARD_SHA256 de render.yaml: una ficha versionada con ese SHA-256."""
    import hashlib
    import re
    from pathlib import Path

    repo = Path(__file__).resolve().parents[2]
    text = (repo / "render.yaml").read_text(encoding="utf-8")
    prefix = re.search(r"key: MODEL_PREFIX\s+value: (\S+)", text).group(1)
    pinned = re.search(r"key: MODEL_CARD_SHA256\s+value: ([0-9a-f]{64})", text).group(1)
    card = repo / "ml" / "cards" / f"{prefix}.json"
    assert card.exists(), f"render.yaml apunta a {prefix}, sin ficha en ml/cards/"
    assert hashlib.sha256(card.read_bytes()).hexdigest() == pinned
