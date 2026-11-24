# Integración de un modelo

Cómo se cambia el modelo de BreastGuard **sin tocar rutas, esquemas ni pantallas**. Decisiones
en los ADR 0006, 0013, 0014 y 0017. El modelo vigente es `busi_efficientnet_b0_v1` (ONNX).

## Reglas
- **Los pesos (`.pt`, `.onnx`, `.tflite`…) nunca van al repositorio.** Viven fuera de git (`ml/candidato/`, ignorado) y se entregan al despliegue por el **bucket privado** `ml-models`.
- **La ficha (`model_card.json`) es la única fuente de verdad:** versión, motor, clases y su orden, entrada, preprocesamiento, calibración y SHA-256 de cada archivo. Si algo no cuadra, el modelo no carga y el análisis responde 503. No hay modo heurístico.
- **Los análisis previos conservan su versión y su reporte;** nunca se recalculan.
- **Los umbrales viven solo en `backend/app/ml/settings.py` (`MLSettings`).** "Sospechoso" y "consulta a tu médico" salen de ahí. Un modelo nuevo **no** los cambia: el equipo los decide con `ml/evaluate_candidate.py` y `backend/ml_tools/threshold_effect.py`.

## 1. Dónde va el archivo
```
ml/candidato/<paquete de origen>/     # fuera de git
ml/candidato/out/model.onnx           # lo que produce la conversión
ml/candidato/serve/                   # model.onnx + model_card.json, listos para subir
ml/datos/busi/{benign,malignant,normal}/   # datos de evaluación (fuera de git)
```

## 2. Ficha del modelo
Plantilla, con un ejemplo real en `ml/cards/busi_efficientnet_b0_v1.json`.

| Campo | Obligatorio | Contenido |
|---|---|---|
| `model_version` | sí | Letras, números, `.`, `-`, `_`. Es también el prefijo del bucket. **Nunca se reutiliza.** |
| `runtime` | sí | `onnx` (`model.onnx`) o `litert` (`model.tflite` + `head.npz`) |
| `output` | sí | `logits` (el servidor aplica softmax) o `probabilities` |
| `classes` | sí | Los nombres **tal como los da el modelo, en su orden**. Se mapean **por nombre** (`benign` → benigno, `malignant` → maligno, `normal`). En ONNX deben coincidir con `metadata_props.classes` |
| `input_size` | sí | `[alto, ancho]` |
| `preprocessing` | sí | `gray3_area_imagenet` (ONNX) o un modo de Keras (`raw_0_255`…) |
| `preprocessing_version` | sí | Igual a `backend/app/ml/preprocess.PREPROCESSING_VERSION` (hoy 2) |
| `files` | sí | `{"model.onnx": "<sha256>"}`; se verifica al cargar |
| `calibration` | no | `{"method": "temperature", "temperature": T}`. Sin ella, la confianza **no está calibrada** y la ficha lo dice |
| `source` | sí | `origin`, `license`, `dataset`. Si no se conocen: `"[confirmar …]"`. **Nunca inventar** |
| `trained_at` | sí | Fecha de entrenamiento, tal como consta en el origen |
| `training` | sí | Dataset y lo que conste del entrenamiento. Si no consta, se omite |
| `metrics` | sí | Métricas **con quién las midió**: `reported_by`, `verified_by_team` (true/false) y `notes` (partición, tamaño, intervalos; si se desconocen, se dice) |
| `limitations` | sí | Lista. Incluir siempre: solo ecografía y no validado para mastografía |
| `evaluations` | no | Evaluaciones del equipo: `dataset`, `kind` (`externa` o `interna`), `measured_by`, `date`, `verified_by_team`, `n`, `per_class_counts`, `metrics` e `intervals_95`, y `notes`. Una evaluación sobre el conjunto del entrenamiento lleva `verified_by_team: false` |
| `artifact_version` | no | Versión del ARCHIVO (metadatos del `.onnx`). Permite publicar una ficha nueva (otra `model_version`, otro prefijo) con los mismos pesos sin reexportar. La huella de paridad se busca por esta versión |
| `description`, `intended_use` | sí | Texto breve |

Si el origen o las métricas no se conocen, la página "Acerca del modelo" muestra **"No verificado por el equipo"**. Las métricas del equipo, con intervalos bootstrap y medidas en una partición distinta de la usada para los umbrales, reemplazan a las del origen solo cuando existan.

## 3. Procedimiento, de punta a punta
1. **Conversión** (si viene de PyTorch), en Docker con `ml/requirements-ml.txt` y torch:
   ```
   python ml/export_busi_onnx.py --package ml/candidato/busi_standalone --out ml/candidato/out
   ```
   Carga siempre con `weights_only=True`. Produce `model.onnx` y `export_meta.json` con el SHA-256.
2. **Equivalencia** con el original:
   ```
   python ml/check_busi_equivalence.py --package ml/candidato/busi_standalone \
       --onnx ml/candidato/out/model.onnx --out ml/candidato/out --busi ml/datos/busi
   ```
   Comprueba logits (< 1e-4 y la misma clase) y mapa de calor contra Grad-CAM (≤ 1e-4 a 7×7). Si falla, **no se sigue**.
3. **Preprocesamiento idéntico** con las versiones del servidor (prueba bloqueante):
   ```
   python ml/check_preprocess_cv2.py --reference ml/candidato/out/reference_tensors.npz --busi ml/datos/busi
   ```
4. **Ficha:** completar `ml/cards/<version>.json` con la plantilla y copiarla, junto con el `.onnx`, a `ml/candidato/serve/model_card.json`.
5. **Validación y memoria** en Docker con 512 MB:
   ```
   python -m backend.ml_tools.validate_model --model-dir ml/candidato/serve
   python -m backend.ml_tools.measure_memory --mode model --model-dir /m --dicom x.dcm --concurrent 2
   ```
   Si el peor caso pasa de 400 MB, `MAX_STUDIES_IN_FLIGHT=1`.
6. **Evaluación y umbrales** (el equipo decide; no se cambian solos):
   ```
   python ml/evaluate_candidate.py --model-dir ml/candidato/serve --data ml/datos/busi \
       --csv ml/candidato/out/umbrales.csv --json ml/candidato/out/evaluacion.json
   python -m backend.ml_tools.threshold_effect --predictions ml/candidato/out/umbrales.csv --set confidence_min=0.55
   ```
7. **Huella de paridad para el CI:** generar `tests/fixtures/parity_<version>.json` con las salidas de referencia de las imágenes sintéticas.
8. **Entrega:**
   ```
   python -m backend.ml_tools.upload_model --model-dir ml/candidato/serve
   ```
   Sube al bucket privado, al prefijo `<model_version>`, sin sobrescribir.
9. **Activación:** `MODEL_PREFIX=<model_version>` en `render.yaml` y en Render. Despliega y revisa `/api/v1/health` (`"model": "loaded"`, `"model_version"`). **Volver atrás** es regresar `MODEL_PREFIX`.

## 4. Datos de evaluación: BUSI
- **Cita:** Al-Dhabyani W., Gomaa M., Khaled H., Fahmy A. *Dataset of breast ultrasound images*. Data in Brief 28 (2020) 104863.
- **Instalación:** descargarlo de la fuente pública y dejarlo en `ml/datos/busi/` con `benign/`, `malignant/` y `normal/`. **No se versiona.**
- **Máscaras:** los scripts excluyen los archivos con `_mask` en el nombre y reportan cuántas imágenes tomaron por clase.
- **Cifras infladas:** con BUSI pueden estar infladas, porque no se sabe qué imágenes vio el modelo. Una prueba externa (BUS-BRA, `--binary`, maligno contra el resto) es más honesta.
