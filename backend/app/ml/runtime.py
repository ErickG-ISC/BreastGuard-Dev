"""Predictores: LiteRT en producción (sin TensorFlow) y un doble determinista para pruebas.

Todo predictor devuelve probabilidades por clase canónica y las activaciones de la última capa
convolucional, que `heatmap.generate_heatmap` usa para el mapa de calor.
"""

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

from backend.app.ml.config import ModelCard
from backend.app.ml.preprocess import to_tensor


@dataclass(frozen=True)
class Prediction:
    probabilities: dict[str, float]  # clase canónica -> probabilidad
    features: np.ndarray  # (h, w, k) activaciones de la última capa convolucional

    @property
    def predicted_class(self) -> str:
        return max(self.probabilities, key=self.probabilities.get)

    @property
    def confidence(self) -> float:
        return self.probabilities[self.predicted_class]


class Predictor(Protocol):
    card: ModelCard

    def predict(self, image: Image.Image) -> Prediction: ...

    def class_weights(self, class_name: str) -> np.ndarray:
        """Pesos (k,) de la capa densa final para la clase: base del mapa CAM."""
        ...


def to_model_input(image: Image.Image, card: ModelCard) -> np.ndarray:
    """Imagen PIL -> tensor float32 según la ficha (ver ml/preprocess.py): NHWC para LiteRT,
    NCHW para el ONNX con `gray3_area_imagenet`."""
    return to_tensor(image, card.input_size, card.color_mode, card.preprocessing)


def _probabilities(card: ModelCard, raw) -> dict[str, float]:
    """Salida del modelo -> probabilidades CALIBRADAS por clase canónica (ADR 0014)."""
    calibrated = card.calibration.apply(np.asarray(raw, dtype=float))
    return {name: float(p) for name, p in zip(card.classes, calibrated, strict=True)}


class LiteRTPredictor:
    """Modelo TFLite con dos salidas (probabilidades y activaciones) + pesos del Dense."""

    def __init__(self, model_dir: Path, card: ModelCard) -> None:
        from ai_edge_litert.interpreter import Interpreter

        self.card = card
        self._interpreter = Interpreter(model_path=str(model_dir / "model.tflite"), num_threads=1)
        self._interpreter.allocate_tensors()
        self._input = self._interpreter.get_input_details()[0]["index"]
        outputs = self._interpreter.get_output_details()
        n_classes = len(card.classes)
        # El orden de las salidas no está garantizado: se identifican por forma
        self._probs_index = next(o["index"] for o in outputs if len(o["shape"]) == 2)
        self._features_index = next(o["index"] for o in outputs if len(o["shape"]) == 4)
        probs_shape = next(o["shape"] for o in outputs if o["index"] == self._probs_index)
        if int(probs_shape[-1]) != n_classes:
            raise ValueError("El número de clases del modelo no coincide con la ficha")
        self._lock = threading.Lock()
        head = np.load(model_dir / "head.npz", allow_pickle=False)
        self._kernel = head["kernel"].astype(np.float32)  # (k, clases)

    def predict(self, image: Image.Image) -> Prediction:
        tensor = to_model_input(image, self.card)
        # El intérprete no es seguro entre hilos: aunque se suba MAX_CONCURRENT_INFERENCES, el
        # lock evita que una paciente reciba la salida de otra
        with self._lock:
            self._interpreter.set_tensor(self._input, tensor)
            self._interpreter.invoke()
            probs = self._interpreter.get_tensor(self._probs_index)[0].astype(float).copy()
            features = self._interpreter.get_tensor(self._features_index)[0].astype(np.float32)
        return Prediction(probabilities=_probabilities(self.card, probs), features=features)

    def class_weights(self, class_name: str) -> np.ndarray:
        return self._kernel[:, self.card.classes.index(class_name)]


class ModelContractError(ValueError):
    """El archivo del modelo no coincide con su ficha (clases, salidas o formas): no se carga."""


ONNX_OUTPUTS = ("class_logits", "class_cams")


def onnx_session_options():
    """Opciones de la sesión ONNX del servidor: solo CPU, un hilo, sin arena y nivel EXTENDED.

    EXTENDED y no ALL: con ALL, las optimizaciones de disposición cambian el orden de las sumas en
    float32 y 32 de 780 imágenes de BUSI quedaban fuera de la tolerancia de equivalencia con
    PyTorch (logits hasta 1.4e-3); con EXTENDED, 0 de 780 (ADR 0017). La prueba de equivalencia
    usa esta misma función, así que lo que se verifica es lo que se sirve.
    """
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    options.enable_cpu_mem_arena = False
    options.log_severity_level = 3
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_EXTENDED
    return options


class OnnxPredictor:
    """Modelo ONNX (ADR 0017): logits (N, C) y mapas de activación de clase (N, C, h, w).

    - Las opciones de la sesión salen de `onnx_session_options()`, las MISMAS que usa la prueba
      de equivalencia (ml/check_busi_equivalence.py).

    - Sesión ÚNICA (se crea en el lifespan), solo CPU, un hilo y sin el arena de memoria de
      onnxruntime (en 512 MB pesa más la memoria retenida que la velocidad).
    - Las clases se comparan POR NOMBRE con los metadatos del ONNX: si el archivo trae otro orden
      u otras clases que la ficha, no se carga (falla cerrado).
    - Las probabilidades salen de softmax(logits / T) (sin calibración, T = 1).
    - El mapa de calor reutiliza `heatmap.class_activation_map`: los "features" son los mapas de
      clase (h, w, C) y los pesos de cada clase, un vector one-hot. CAM = ReLU + normalización,
      que es exactamente el Grad-CAM del modelo de origen.
    """

    def __init__(self, model_dir: Path, card: ModelCard) -> None:
        import onnxruntime as ort

        self.card = card
        self._session = ort.InferenceSession(
            str(model_dir / "model.onnx"),
            sess_options=onnx_session_options(),
            providers=["CPUExecutionProvider"],
        )
        self._check_contract()
        self._lock = threading.Lock()
        self._onehot = np.eye(len(card.classes), dtype=np.float32)

    def _check_contract(self) -> None:
        meta = self._session.get_modelmeta().custom_metadata_map
        classes = tuple(c.strip().lower() for c in meta.get("classes", "").split(",") if c.strip())
        if classes != self.card.source_classes:
            raise ModelContractError("Las clases del modelo no coinciden con la ficha")
        if meta.get("model_version") != self.card.artifact_version:
            raise ModelContractError("La versión del modelo no coincide con la ficha")
        if meta.get("preprocessing") != self.card.preprocessing:
            raise ModelContractError("El preprocesamiento del modelo no coincide con la ficha")
        outputs = {o.name: o.shape for o in self._session.get_outputs()}
        if set(outputs) != set(ONNX_OUTPUTS):
            raise ModelContractError(f"El modelo debe tener las salidas {ONNX_OUTPUTS}")
        n = len(self.card.classes)
        logits_shape, cams_shape = outputs["class_logits"], outputs["class_cams"]
        if (
            len(logits_shape) != 2
            or logits_shape[1] != n
            or len(cams_shape) != 4
            or cams_shape[1] != n
        ):
            raise ModelContractError("Las salidas del modelo no tienen la forma esperada")
        [model_input] = self._session.get_inputs()
        height, width = self.card.input_size
        if list(model_input.shape[1:]) != [3, height, width]:
            raise ModelContractError("La entrada del modelo no coincide con la ficha")
        self._input_name = model_input.name

    def predict(self, image: Image.Image) -> Prediction:
        tensor = to_model_input(image, self.card)
        with self._lock:
            logits, cams = self._session.run(list(ONNX_OUTPUTS), {self._input_name: tensor})
        probs = self.card.calibration.apply_logits(logits[0])
        return Prediction(
            probabilities={
                name: float(p) for name, p in zip(self.card.classes, probs, strict=True)
            },
            features=np.ascontiguousarray(cams[0].transpose(1, 2, 0), dtype=np.float32),
        )

    def class_weights(self, class_name: str) -> np.ndarray:
        return self._onehot[self.card.classes.index(class_name)]


def build_predictor(model_dir: Path, card: ModelCard) -> Predictor:
    """El motor lo decide la ficha: cambiar de modelo no toca rutas, esquemas ni pantallas."""
    if card.runtime == "onnx":
        return OnnxPredictor(model_dir, card)
    return LiteRTPredictor(model_dir, card)


class FakePredictor:
    """Doble determinista para pruebas: no carga ningún modelo."""

    def __init__(self, card: ModelCard, probabilities: dict[str, float] | None = None) -> None:
        self.card = card
        self.probabilities = probabilities
        rng = np.random.default_rng(7)
        self._features = rng.random((7, 7, 8), dtype=np.float32)
        self._kernel = rng.normal(size=(8, len(card.classes))).astype(np.float32)
        self.calls = 0

    def predict(self, image: Image.Image) -> Prediction:
        self.calls += 1
        to_model_input(image, self.card)  # ejercita el preprocesamiento real
        probs = self.probabilities or {
            name: 1.0 / len(self.card.classes) for name in self.card.classes
        }
        if not self.card.calibrated:
            return Prediction(probabilities=dict(probs), features=self._features)
        raw = [probs[name] for name in self.card.classes]
        return Prediction(probabilities=_probabilities(self.card, raw), features=self._features)

    def class_weights(self, class_name: str) -> np.ndarray:
        return self._kernel[:, self.card.classes.index(class_name)]
