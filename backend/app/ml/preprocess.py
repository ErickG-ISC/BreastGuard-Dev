"""Preprocesamiento ÚNICO de la imagen al tensor del modelo, compartido con el entrenamiento.

Este archivo solo depende de numpy, Pillow y (para el modo de OpenCV) cv2, para que el
entrenamiento (fuera de este repo) lo importe o lo copie TAL CUAL. Entrenar con otro
preprocesamiento da un modelo que en el servidor ve imágenes distintas a las que aprendió, sin
ningún error visible.

Reglas:
- Si cambia el comportamiento (tamaño, interpolación, color o escala), se sube
  PREPROCESSING_VERSION. La huella de paridad (tests/fixtures/parity_*.json) falla en el CI ante
  cualquier cambio de los tensores, así que nadie lo cambia sin darse cuenta.
- La ficha del modelo declara `preprocessing_version`; si no coincide con la de aquí, el modelo
  NO se carga (ADR 0014).

Versiones:
- 1: modos de Keras (NHWC, Pillow bilineal): raw_0_255, scale_0_1, scale_minus1_1.
- 2: agrega `gray3_area_imagenet` (modelo BUSI de Onco AI, ADR 0017) SIN cambiar los modos de la
  versión 1 (la huella del modelo de demostración lo comprueba).
"""

import numpy as np
from PIL import Image

PREPROCESSING_VERSION = 2
KERAS_MODES = ("raw_0_255", "scale_0_1", "scale_minus1_1")
GRAY3_AREA_IMAGENET = "gray3_area_imagenet"
MODES = (*KERAS_MODES, GRAY3_AREA_IMAGENET)
COLOR_MODES = ("rgb", "grayscale")

# Normalización de ImageNet, idéntica a busi_standalone/transforms.py
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


def to_tensor(
    image: Image.Image,
    input_size: tuple[int, int],
    color_mode: str = "rgb",
    preprocessing: str = "raw_0_255",
) -> np.ndarray:
    """Imagen PIL -> tensor float32 listo para el modelo.

    Modos de Keras (versión 1): (1, alto, ancho, canales). Convierte a RGB (o a gris),
    redimensiona a `input_size` (alto, ancho) con interpolación bilineal de Pillow, sin
    conservar la proporción. `raw_0_255`: píxeles 0–255 (el EfficientNet de Keras normaliza
    DENTRO del modelo); `scale_0_1`: entre 255; `scale_minus1_1`: a [-1, 1].

    `gray3_area_imagenet` (versión 2): (1, 3, alto, ancho), NCHW. Ver `gray3_area_imagenet`.
    """
    if color_mode not in COLOR_MODES:
        raise ValueError(f"color_mode no soportado: {color_mode}")
    if preprocessing not in MODES:
        raise ValueError(f"Preprocesamiento no soportado: {preprocessing}")
    if preprocessing == GRAY3_AREA_IMAGENET:
        return gray3_area_imagenet(np.asarray(image), input_size)
    height, width = input_size
    mode = "RGB" if color_mode == "rgb" else "L"
    resized = image.convert(mode).resize((width, height), Image.Resampling.BILINEAR)
    array = np.asarray(resized, dtype=np.float32)
    if array.ndim == 2:
        array = array[..., np.newaxis]
    if preprocessing == "scale_0_1":
        array = array / 255.0
    elif preprocessing == "scale_minus1_1":
        array = array / 127.5 - 1.0
    return array[np.newaxis, ...]


def gray3_area_imagenet(pixels: np.ndarray, input_size: tuple[int, int]) -> np.ndarray:
    """Réplica EXACTA de `preprocess_for_inference` de busi_standalone/transforms.py.

    uint8 (gris HxW o RGB HxWx3) -> gris con cv2.COLOR_RGB2GRAY -> resize con cv2.INTER_AREA
    (sin conservar proporción) -> 3 canales -> float32 / 255 -> (x - media) / desviación de
    ImageNet por canal -> (1, 3, alto, ancho). El orden de las operaciones en float32 es el del
    origen, para que los tensores salgan idénticos (prueba de ml/check_preprocess_cv2.py).
    """
    import cv2  # diferido: solo lo carga el modelo que lo necesita (memoria, ADR 0017)

    if pixels.dtype != np.uint8:
        raise ValueError("La imagen debe ser uint8")
    if pixels.ndim == 3:
        pixels = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
    height, width = input_size
    resized = cv2.resize(pixels, (width, height), interpolation=cv2.INTER_AREA)
    array = np.stack([resized, resized, resized], axis=-1).astype(np.float32) / 255.0
    for c in range(3):
        array[..., c] = (array[..., c] - IMAGENET_MEAN[c]) / IMAGENET_STD[c]
    return np.ascontiguousarray(array.transpose(2, 0, 1))[np.newaxis, ...]
