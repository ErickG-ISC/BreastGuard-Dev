# ADR 0017 — Modelo de ecografía BUSI de Onco AI, de PyTorch a ONNX

- Estado: aceptado (Semana 6, 2026-11-23)
- Reemplaza, como modelo en producción, al de demostración de los ADR 0006, 0013 y 0014. El modelo demo sigue en el bucket para volver atrás.

## Contexto
- **Qué llega:** Onco AI entrega `busi_efficientnet_b0_v1`: un EfficientNet-B0 de torchvision con una cabeza de clasificación de 3 clases y una de segmentación tipo U-Net, en PyTorch (`.pt`).
- **Restricción de servicio:** en Render (512 MB) no puede ir PyTorch.
- **Lo que trae el paquete y no se porta:** un modo "educativo" que, sin pesos, devuelve un resultado heurístico; medidas en mm, descriptores de forma, eco, margen y cuadrante; y un filtro de entrada heurístico.

## Hechos verificados por el equipo (no tomados del paquete sin comprobar)
- **Checkpoint:** leído sin deserializar, con `pickletools`. El pickle solo referencia `collections.OrderedDict`, `torch.FloatStorage`, `torch.LongStorage` y `torch._utils._rebuild_tensor_v2`.
- **Metadatos:**
  - `vision_version` = `busi_efficientnet_b0_v1`;
  - `image_size` = 224 y `num_classes` = 3;
  - `trained_at` = 2026-05-11T02:06:36Z;
  - métricas del origen: accuracy 0.8205, recall_malignant 0.8485 y dice 0.3852 (de la segmentación).
- **Orden de clases de salida:** `benign, malignant, normal` (`config.CLASSES`).
- **Preprocesamiento** (`transforms.preprocess_for_inference`):
  1. `cv2.COLOR_RGB2GRAY` si es RGB;
  2. `cv2.resize(224, 224, INTER_AREA)`, sin conservar la proporción;
  3. 3 canales, /255 y normalización con la media y la desviación de ImageNet;
  4. NCHW float32.
- **Uso:** el original carga con `weights_only=False`; **nosotros siempre con `weights_only=True`**, y solo en el entorno de conversión.

## Decisión
1. **De PyTorch a ONNX** (`ml/export_busi_onnx.py`, solo desarrollo, entorno Docker con `ml/requirements-ml.txt`).
   - **Envoltorio de exportación:** `features → avgpool → Linear`, **sin la cabeza de segmentación**.
   - **Dos salidas:**
     - `class_logits` (N, 3);
     - `class_cams` (N, 3, 7, 7) = Σ_k W[c,k]·A_k sobre el último mapa de características, sin sesgo ni ReLU.
   - **Formato:** opset 17 y lote dinámico. Las clases, la versión, el tamaño y el preprocesamiento van en `metadata_props`.
2. **Equivalencia demostrada** (`ml/check_busi_equivalence.py`, con el entorno de origen: torch 2.4.1 y cv2 4.10):

   | Prueba | Resultado (24 imágenes sintéticas) | Tolerancia |
   |---|---|---|
   | Logits ONNX contra PyTorch | máx. 2.7e-06, misma clase en todas | < 1e-4 |
   | CAM 7×7 contra el Grad-CAM original (ReLU y normalización) | máx. 3.9e-05 | ≤ 1e-4 |
   | Al tamaño de la imagen (INTER_CUBIC, como el original) | máx. 4.9e-05 | ≤ 1e-3 |

   - **Por qué coinciden:** con `avgpool` (media de 7×7) y `Linear`, el gradiente de la logit c respecto a A_k es W[c,k]/49, igual en cada posición. Así, el Grad-CAM, ReLU(Σ_k (W[c,k]/49)·A_k), es el CAM dividido entre 49, y la normalización por el máximo cancela ese factor.
   - **Con imágenes reales** (780 de BUSI: 437 benignas, 210 malignas y 133 normales, sin máscaras), la misma clase en todas. Pero con el nivel por defecto de onnxruntime (`ORT_ENABLE_ALL`), 32 imágenes quedaban fuera de tolerancia (logits hasta 1.4e-03, CAM hasta 3.8e-04).
   - **Causa:** las optimizaciones de disposición de ese nivel cambian el orden de las sumas en float32. Sin ellas, la diferencia contra PyTorch baja a 4.6e-05, y la de PyTorch float32 contra float64 es 9.7e-06.
   - **Decisión:** `OnnxPredictor` usa **`ORT_ENABLE_EXTENDED`**. Con él, 0 de 780 imágenes fuera de tolerancia (logits 4.6e-05, probabilidades 1.5e-05, CAM 3.3e-05). Cuesta unos 24 ms más por análisis (29 → 53 ms con un hilo), y una prueba exige ese nivel.
   - **BUS-BRA:** en las 8 imágenes, el original (su lectura y su `BUSIPredictor`) contra el ONNX con el preprocesamiento de BreastGuard difiere como máximo 5.3e-06.
3. **Preprocesamiento del servidor idéntico bit a bit.**
   - `ml/preprocess.gray3_area_imagenet` replica el orden de las operaciones en float32 del origen.
   - El servidor usa **opencv-python-headless 4.14.0.94** (Apache 2.0, compatible con numpy 2), importado de forma diferida.
   - **Prueba bloqueante** (`ml/check_preprocess_cv2.py`): tensores idénticos entre cv2 4.10 (origen) y 4.14 (servidor), 804 de 804 (780 de BUSI y 24 sintéticas), en Linux con `requirements.txt`.
   - `PREPROCESSING_VERSION` pasa a 2. Los modos de la versión 1 no cambian (la huella del modelo demo lo comprueba).
4. **Servicio por configuración, sin perfil nuevo.**
   - La ficha declara `"runtime": "onnx"` y `"output": "logits"`. `runtime.build_predictor` elige el motor.
   - `OnnxPredictor` usa **onnxruntime 1.31.1** (MIT) con `CPUExecutionProvider`. La sesión se crea una sola vez en el lifespan, con un hilo y sin el arena de memoria.
   - Aplica softmax a los logits y mapea las clases **por nombre** contra los metadatos del ONNX. Si el orden o las clases no coinciden con la ficha, no carga.
   - El mapa de calor reutiliza `heatmap.class_activation_map`: los mapas de clase hacen de "features" y un vector one-hot, de pesos. La firma de `generate_heatmap` no cambia.
   - `analyses.profile` (ecografía o mastografía de prototipo) no cambia: no hay migración ni cambios en rutas, esquemas o pantallas.
   - La mastografía usa este modelo con su aviso permanente de prototipo. **Los análisis previos conservan su versión** (`demo-effb0-untrained-1`).
5. **Falla cerrada, sin modo heurístico.** Si falta el modelo, la ficha es inválida, el **SHA-256 del `.onnx`** no coincide con la ficha o el archivo no coincide con su ficha:
   - el modelo queda `unavailable`;
   - `/health` lo dice;
   - el análisis responde **503**.

   También se reemplaza un modelo de otra versión que haya quedado en disco.
6. **No se portan** la segmentación, las medidas ni los descriptores de la lesión. Son funciones nuevas (congelamiento de la Semana 6) y sus estimaciones no son fiables. Quedan en `docs/trabajo-futuro.md`.
7. **Sin calibración.** La confianza es el softmax de los logits, y la ficha y "Acerca del modelo" lo dicen. Los umbrales **no se cambian**:
   - `ml/evaluate_candidate.py` da la distribución de probabilidades y el efecto de los umbrales vigentes;
   - la decisión es del equipo;
   - se estudia con una partición y se reporta con otra.
8. **Memoria** (Docker con 512 MB, mismo arnés que el ADR 0013):

   | Escenario | LiteRT demo (ADR 0013) | ONNX BUSI |
   |---|---|---|
   | App con el modelo cargado | 156 MB | 170 MB |
   | Una ecografía | 187 MB | 188.5 MB (primer análisis 1.0 s) |
   | Mastografía 4096 px, 1 estudio | 304–357 MB | 309–362 MB |
   | 2 estudios a la vez, peor caso JPEG 2000 | 419 MB | 417 MB |

   - Como el peor caso pasa del margen de 400 MB, **`MAX_STUDIES_IN_FLIGHT` es 1 por defecto** (código y `render.yaml`): el peor caso pasa a ser el de un estudio, 362 MB.
   - TensorFlow ya no estaba en `requirements.txt` (ADR 0006).
   - `ai-edge-litert` se quita en `semana6-cierre`, solo después de verificar el ONNX en Render.
9. **Filtro de entrada (`breast_image_gate.py`): NO se activa.**
   - Rechazó el 100 % de las ecografías sintéticas (24 de 24) y de las mastografías sintéticas (3 de 3) como "ruido o estática" (`ml/evaluate_gate.py`).
   - La evaluación con BUSI queda pendiente, pero el veredicto no cambia. Está en `docs/trabajo-futuro.md`.
10. **Ficha** (`ml/cards/busi_efficientnet_b0_v1.json`):
    - origen y licencia: "Onco AI [confirmar autoría y licencia]", no verificados;
    - datos: BUSI (Al-Dhabyani et al., 2020);
    - orden de clases, entrada de 224 y fecha de entrenamiento;
    - métricas del origen, accuracy y recall maligno, con `verified_by_team: false` y la nota de que se desconocen la partición y el tamaño de la prueba, sin intervalos;
    - sin calibración, solo ecografía y no validado para mastografía.

    El dice no se publica porque la segmentación no se porta. No se deduce ni se escribe ningún tamaño de prueba. Las métricas del equipo, con bootstrap, reemplazarán a las del origen solo cuando existan, y entonces `verified_by_team` pasará a `true` con el conjunto usado.

## Evaluación externa y política "el modelo nunca tranquiliza" (Semana 6)
- **Evaluación externa con BUS-BRA**, medida por el equipo:
  - 1064 pacientes, una imagen por paciente (la primera por `ID`): 722 benignas y 342 malignas;
  - maligno contra el resto, porque BUS-BRA no tiene clase normal.

  | Métrica | Valor | IC 95 % bootstrap |
  |---|---|---|
  | Recall maligno | 0.228 | 0.181 – 0.275 |
  | Especificidad | 0.902 | 0.880 – 0.924 |
  | AUROC maligno | 0.679 | 0.645 – 0.711 |

  En BUSI, posiblemente inflado: recall 0.93 y AUROC 0.98. **El desempeño cae fuera del hospital de entrenamiento.**

  Con los umbrales vigentes, 160 de 342 cánceres salían como "normal" completado, sin ninguna marca. La caída se repite en los cuatro equipos.
- **Política:** cuando la clase predicha es normal (`MLSettings.never_reassure_classes`), el resultado es **no concluyente** con la razón propia **`normal_not_validated`**, nunca "sin hallazgos". El texto dice que el modelo no puede descartar hallazgos y que se consulte a una médica o un médico.
  - No cambia ningún otro umbral.
  - La razón es texto libre en el contrato de marcas (JSONB y `list[str]` en el paquete compartido), así que no rompe la importación de paquetes.
- **Compatibilidad:** los análisis anteriores conservan su nivel (`no_findings`) y su texto; el frontend los sigue mostrando. Ningún análisis nuevo puede quedar en `no_findings`.
- **Efecto informativo de la política:** pasan a no concluyentes los resultados que antes eran "normal" completado.
  - BUSI: 130 (120 normales, 10 benignos y 0 malignos).
  - BUS-BRA: 525 (365 benignos y 160 malignos).
- **Ficha `busi_efficientnet_b0_v1.1`**, con los mismos pesos y `artifact_version: busi_efficientnet_b0_v1`:
  - agrega `evaluations`: la externa con `verified_by_team: true` y la de BUSI con `false`, porque no es una estimación sobre datos nuevos;
  - dice que es un prototipo educativo no validado clínicamente;
  - las métricas del origen siguen como reportadas y no verificadas.

  "Acerca del modelo" las muestra desde la ficha.

## Umbrales y textos (decisión del equipo, Semana 6)
- **Los umbrales no cambian.** Los datos disponibles no sirven para ajustarlos: BUSI probablemente incluye imágenes del entrenamiento, y la prueba externa de BUS-BRA fueron 8 imágenes.
- **Textos del resultado** (`ml/report.py`; los análisis previos conservan su texto):
  - **normal:** desde la política anterior ya no hay "normal completado". Es no concluyente con `normal_not_validated`;
  - **patrón benigno:** "compatible con una lesión benigna", no es un diagnóstico y debe interpretarlo una médica o un médico.
- **"Acerca del modelo":** muestra las evaluaciones desde la ficha v1.1. La nota provisional de 8 imágenes se retiró.

## Entrega al despliegue
- `upload_model.py --model-dir <carpeta con model.onnx y model_card.json>` sube al bucket privado, al prefijo `busi_efficientnet_b0_v1`, sin sobrescribir.
- Después se cambia `MODEL_PREFIX` (en `render.yaml` y en Render). El arranque descarga el modelo, verifica el SHA-256 y carga.
- **El `.pt` y el `.onnx` nunca van al repositorio** (`.gitignore`). La única excepción es el ONNX diminuto de las pruebas (`tests/fixtures/onnx_tiny/`, 443 bytes y sin pesos).

## Consecuencias
- El CI prueba el motor ONNX con el modelo diminuto: contrato de clases, falla cerrada, probabilidades y mapa de calor. La huella de paridad del modelo BUSI comprueba que el preprocesamiento del servidor reproduce los tensores del origen.
- Las pruebas lentas con el ONNX real (`BREASTGUARD_TEST_MODEL_DIR`) se omiten en CI.
- **En Windows, onnxruntime 1.31 necesita Visual C++ Redistributable 14.40 o superior.** Con uno anterior, el import se cae (access violation) y las pruebas de ONNX se omiten con ese aviso. En Linux (Render y CI) no aplica.
- Evaluar con imágenes de BUSI puede dar cifras infladas: no se sabe qué imágenes vio el modelo. Una prueba externa (BUS-BRA, solo benigno y maligno, evaluada como maligno contra el resto y con cambio de dominio) es más honesta.
