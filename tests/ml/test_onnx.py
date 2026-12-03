"""Modelo ONNX en el servidor (ADR 0017), con el ONNX DIMINUTO de las pruebas: sin pesos reales.

- contrato de clases POR NOMBRE (el ONNX trae benign, malignant, normal; la app usa sus nombres);
- la ficha y el archivo deben coincidir (clases, orden, versión, preprocesamiento, SHA-256);
- falla cerrada: sin modelo o con uno alterado no hay análisis (503), nunca un resultado inventado;
- probabilidades que suman 1 y mapa de calor (7×7 en [0, 1], superpuesto al tamaño de la imagen);
- una prueba LENTA con el modelo real (BREASTGUARD_TEST_MODEL_DIR), que se omite en CI.

onnxruntime se importa en un proceso aparte primero: en Windows con un Visual C++
Redistributable anterior a 14.40 el import se cae (access violation) y tumbaría a pytest.
"""

import asyncio
import io
import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from backend.app.ml.config import ModelCard, softmax
from backend.app.ml.heatmap import generate_heatmap
from backend.app.ml.preprocess import gray3_area_imagenet

TINY = Path(__file__).resolve().parents[1] / "fixtures" / "onnx_tiny"


@lru_cache
def onnxruntime_loads() -> bool:
    probe = subprocess.run([sys.executable, "-c", "import onnxruntime"], capture_output=True)
    return probe.returncode == 0


requires_ort = pytest.mark.skipif(
    not onnxruntime_loads(),
    reason="onnxruntime no carga en este sistema (en Windows: Visual C++ Redistributable < 14.40)",
)


def ultrasound(size=(300, 400), seed=3) -> Image.Image:
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.gamma(2.0, 30.0, size).clip(0, 255).astype(np.uint8), "L")


def tiny_dir(tmp_path, **card_changes) -> Path:
    target = tmp_path / "modelo"
    shutil.copytree(TINY, target)
    if card_changes:
        card = json.loads((target / "model_card.json").read_text(encoding="utf-8"))
        card.update(card_changes)
        (target / "model_card.json").write_text(json.dumps(card), encoding="utf-8")
    return target


def predictor_for(directory: Path):
    from backend.app.ml.runtime import build_predictor

    return build_predictor(directory, ModelCard.load(directory / "model_card.json"))


@requires_ort
class TestContrato:
    def test_clases_por_nombre_y_probabilidades(self, tmp_path):
        predictor = predictor_for(tiny_dir(tmp_path))
        image = ultrasound()
        prediction = predictor.predict(image)
        # Lo que hace el ONNX diminuto: media de cada canal normalizado, en orden de ORIGEN
        tensor = gray3_area_imagenet(np.asarray(image), (224, 224))[0]
        expected = softmax(tensor.reshape(3, -1).mean(axis=1).astype(np.float64))
        origin = dict(zip(("benign", "malignant", "normal"), expected, strict=True))
        assert prediction.probabilities == pytest.approx(
            {
                "benigno": origin["benign"],
                "maligno": origin["malignant"],
                "normal": origin["normal"],
            },
            abs=1e-5,
        )
        assert sum(prediction.probabilities.values()) == pytest.approx(1.0)
        # El orden de la app (normal, benigno, maligno) NO se usa para leer la salida
        assert predictor.card.classes == ("benigno", "maligno", "normal")

    def test_mapa_en_ceros_si_la_clase_no_tiene_activacion_positiva(self, tmp_path):
        """Imagen oscura: en el ONNX diminuto todo queda negativo; ReLU da ceros, nunca NaN
        (lo mismo que el Grad-CAM de origen)."""
        predictor = predictor_for(tiny_dir(tmp_path))
        cam = generate_heatmap(ultrasound((360, 480)), predictor).cam
        assert np.isfinite(cam).all() and float(cam.max()) == 0.0

    def test_mapa_de_calor_forma_y_rango(self, tmp_path):
        predictor = predictor_for(tiny_dir(tmp_path))
        rng = np.random.default_rng(5)
        bright = rng.gamma(9.0, 22.0, (360, 480)).clip(0, 255).astype(np.uint8)
        bright[:180] = (bright[:180] * 0.8).astype(np.uint8)  # dos zonas: el mapa no es plano
        image = Image.fromarray(bright, "L")
        heatmap = generate_heatmap(image, predictor)
        assert heatmap.cam.shape == (7, 7)
        assert float(heatmap.cam.min()) >= 0.0 and float(heatmap.cam.max()) == pytest.approx(1.0)
        overlay = Image.open(io.BytesIO(heatmap.overlay_png))
        assert overlay.size == image.size  # al tamaño de la imagen

    def test_imagen_rgb_se_pasa_a_gris_como_el_origen(self, tmp_path):
        predictor = predictor_for(tiny_dir(tmp_path))
        gray = ultrasound()
        rgb = Image.merge("RGB", (gray, gray, gray))
        assert predictor.predict(rgb).probabilities == pytest.approx(
            predictor.predict(gray).probabilities, abs=1e-6
        )

    @pytest.mark.parametrize(
        "change",
        [
            {"classes": ["normal", "benign", "malignant"]},  # otro orden que el del archivo
            {"classes": ["benign", "malignant"]},
            {"model_version": "otro-modelo"},
        ],
    )
    def test_ficha_que_no_coincide_con_el_archivo_no_carga(self, tmp_path, change):
        from backend.app.ml.runtime import ModelContractError

        with pytest.raises((ModelContractError, ValueError)):
            predictor_for(tiny_dir(tmp_path, **change))


@requires_ort
def test_nivel_de_optimizacion_es_extended(tmp_path):
    """ORT_ENABLE_ALL rompía la equivalencia con PyTorch en 32 de 780 imágenes de BUSI (logits
    hasta 1.4e-3); EXTENDED la cumple en las 780 (ADR 0017). No subirlo sin repetir la prueba."""
    import onnxruntime as ort

    from backend.app.ml.runtime import onnx_session_options

    extended = ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
    assert onnx_session_options().graph_optimization_level == extended
    # Y el predictor del servidor usa esas opciones (las mismas que la prueba de equivalencia)
    predictor = predictor_for(tiny_dir(tmp_path))
    options = predictor._session.get_session_options()
    assert options.graph_optimization_level == extended
    assert options.intra_op_num_threads == 1 and not options.enable_cpu_mem_arena


@requires_ort
class TestFallaCerrada:
    def test_archivo_alterado_no_carga(self, tmp_path, monkeypatch):
        from backend.app.ml.loader import ModelUnavailableError, load_predictor
        from backend.app.ml.settings import MLSettings

        directory = tiny_dir(tmp_path)
        with (directory / "model.onnx").open("ab") as f:
            f.write(b"\0")  # el SHA-256 ya no coincide con la ficha
        settings = MLSettings(model_dir=str(directory), model_prefix="tiny-onnx-1")
        monkeypatch.setattr("backend.app.ml.loader._download", _no_download)
        with pytest.raises(ModelUnavailableError):
            load_predictor(settings)

    def test_modelo_integro_carga_por_el_cargador(self, tmp_path, monkeypatch):
        from backend.app.ml.loader import load_predictor
        from backend.app.ml.runtime import OnnxPredictor
        from backend.app.ml.settings import MLSettings

        settings = MLSettings(model_dir=str(tiny_dir(tmp_path)), model_prefix="tiny-onnx-1")
        monkeypatch.setattr("backend.app.ml.loader._download", _no_download)
        assert isinstance(load_predictor(settings), OnnxPredictor)

    def test_sin_modelo_el_analisis_responde_503_y_no_inventa(self):
        from fastapi import HTTPException

        from backend.app.ml.service import InferenceService
        from backend.app.ml.settings import MLSettings

        service = InferenceService(None, MLSettings())
        buffer = io.BytesIO()
        ultrasound().save(buffer, format="PNG")
        with pytest.raises(HTTPException) as exc:
            asyncio.run(service.analyze(buffer.getvalue()))
        assert exc.value.status_code == 503


def _no_download(settings, model_dir):
    from backend.app.ml.loader import ModelUnavailableError

    raise ModelUnavailableError("sin bucket en pruebas")


@pytest.mark.slow
@requires_ort
def test_modelo_real_busi():
    """Con el ONNX real: BREASTGUARD_TEST_MODEL_DIR=<carpeta con model_card.json y model.onnx>."""
    model_dir = os.environ.get("BREASTGUARD_TEST_MODEL_DIR")
    if not model_dir or not (Path(model_dir) / "model.onnx").exists():
        pytest.skip("Sin el ONNX real (BREASTGUARD_TEST_MODEL_DIR)")
    predictor = predictor_for(Path(model_dir))
    prediction = predictor.predict(ultrasound())
    assert set(prediction.probabilities) == {"normal", "benigno", "maligno"}
    assert sum(prediction.probabilities.values()) == pytest.approx(1.0, abs=1e-5)
    assert generate_heatmap(ultrasound(), predictor).cam.shape == (7, 7)


@requires_ort
def test_ficha_nueva_con_el_mismo_archivo(tmp_path):
    """Otra versión de ficha (artifact_version) usa el mismo .onnx sin reexportarlo."""
    ok = tiny_dir(tmp_path / "a", model_version="tiny-onnx-1.1", artifact_version="tiny-onnx-1")
    assert predictor_for(ok).card.model_version == "tiny-onnx-1.1"
    from backend.app.ml.runtime import ModelContractError

    wrong = tiny_dir(tmp_path / "b", model_version="tiny-onnx-1.1", artifact_version="otro")
    with pytest.raises(ModelContractError):
        predictor_for(wrong)
