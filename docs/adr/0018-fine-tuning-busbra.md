# ADR 0018 — Fine-tuning del modelo BUSI con BUS-BRA (`busi_busbra_ft_v1`)

- Estado: aceptado (Semana 6, 2026-11-25). Se despliega solo con la confirmación de la responsable del proyecto.
- Parte del modelo del ADR 0017 (`busi_efficientnet_b0_v1`), que queda en el bucket (fichas v1 y v1.1) para volver atrás.

## Contexto
- **El problema:** en BUS-BRA, un conjunto de otro hospital y otros equipos, el modelo de Onco AI reconoció menos de 1 de cada 4 cánceres (ADR 0017): recall 0.228, AUROC 0.679, con 1064 pacientes.
- **La pregunta:** ¿un ajuste con datos de BUS-BRA mejora el desempeño en pacientes que el modelo nunca vio, con rigor y sin desplegar nada mientras tanto?

## Decisión
- **Datos:**
  - **BUS-BRA** (Gómez-Flores et al., *Medical Physics* 51 (2024) 3110–3123, doi:10.1002/mp.16812; datos en Zenodo, doi:10.5281/zenodo.8231412, CC BY 4.0), con su cita en `ml/finetune/README.md`;
  - **BUSI** (Al-Dhabyani et al., 2020) solo para entrenamiento y validación: 85/15 por imagen, porque no trae identificadores de paciente. Es el único origen de la clase normal.
- **Partición** (`ml/finetune/split_busbra.py`):
  - BUS-BRA por **paciente**, 60/20/20: 639, 214 y 211 pacientes;
  - estratificada por patología y equipo, con semilla 20261124;
  - todas las imágenes de un paciente van a la misma partición.

  El CSV versionado solo lleva el número de caso, la partición y la semilla; la patología y el equipo se leen de `bus_data.csv`, que no se versiona.
- **Entrenamiento** (`ml/finetune/train.py`, en CPU local, con un checkpoint reanudable por época):
  - carga segura del modelo base (SHA-256, `weights_only=True`, torch ≥ 2.6);
  - mismas 3 clases y mismo orden, y el preprocesamiento del servidor (`gray3_area_imagenet`);
  - tres etapas: clasificador, últimos bloques y toda la red;
  - pérdida con pesos por clase, BatchNorm congelado y aumento realista de ecografía;
  - parada temprana con el AUROC de maligno en la validación de BUS-BRA.

  Mejor época: **17**, con el checkpoint `81589770…44204c4c`.
- **Criterios fijados ANTES de ver la prueba** (`evaluar_prueba.py`, commit `eb3bd7a`):
  1. AUROC de maligno ≥ 0.85, como estimación puntual, siempre con su IC;
  2. no empeora frente al modelo anterior en los mismos pacientes: AUROC y recall de maligno mayores o iguales, y cánceres predichos como normal menores o iguales;
  3. sin alarma de **atajo por la fuente**: salta si en la prueba de BUS-BRA las lesiones que salen "normal" son menos de la mitad que en BUSI de validación y la diferencia supera 5 puntos.
- **Prueba de un solo uso:**
  - el sello `PRUEBA_USADA.json` impide evaluar dos veces;
  - antes, un **ensayo** sobre la validación corrió el mismo código;
  - una falla técnica forzada demostró que no se escribe sello sin resultados;
  - nada se ajustó ni se reentrenó después de ver la prueba;
  - los agregados están en `ml/finetune/resultados/prueba_busi_busbra_ft_v1.json`.

## Resultados (prueba de BUS-BRA: 211 pacientes, una imagen cada uno; 143 benignas y 68 malignas)
| Métrica | Modelo anterior | `busi_busbra_ft_v1` |
|---|---|---|
| AUROC maligno | 0.675 (IC 0.605–0.746) | **0.875 (IC 0.820–0.919)** |
| Recall maligno | 0.221 (IC 0.132–0.324) | **0.750 (IC 0.647–0.838)** |
| Especificidad | 0.881 (IC 0.825–0.930) | 0.867 (IC 0.811–0.916) |
| Cánceres predichos "normal" | 73.5 % | 0 % |

- **Criterios:** se cumplen los tres. El extremo inferior del IC del AUROC (0.820) queda por debajo de 0.85; el criterio era la estimación puntual.
- **Matriz del modelo ajustado** (filas: real; columnas: benigno, maligno, normal): benigno 124 / 19 / 0; maligno 17 / 51 / 0.
- **Por equipo, solo estimación puntual:**
  - GE Logiq 5 (n = 98): AUROC 0.884, recall 0.643, especificidad 0.943;
  - GE Logiq 7 (n = 97): 0.844, 0.781 y 0.769.

  Toshiba (14) y U-Systems (2) son demasiado pocos para interpretarse.
- **La alarma de atajo no saltó, pero tampoco podía saltar:** en BUSI de validación solo el 1.02 % de las lesiones sale "normal", así que la diferencia nunca podía superar 5 puntos. El riesgo inverso, decir "normal" según el origen de la imagen, no lo mide esta regla.

## Límites (van en la ficha y en "Acerca del modelo")
- **No es una validación externa:** los pacientes de prueba son distintos, pero del mismo hospital y equipos que parte del entrenamiento. El modelo anterior **sí** cayó fuera de su hospital: AUROC 0.679 en BUS-BRA, frente a 0.98 en BUSI, una cifra posiblemente inflada. El desempeño en un tercer hospital es **desconocido**.
- **Sin calibrar.**
- **La clase normal no tiene validación independiente** (solo BUSI).
- **Las imágenes de BUSI de la demo estuvieron en el entrenamiento.**
- **Autoría y licencia del modelo base:** siguen "[confirmar]", y el modelo derivado las hereda.
- **Prototipo educativo no validado clínicamente.** Solo ecografía.

## Política benigno/normal
- **Normal:** sigue **no concluyente** (`normal_not_validated`, "el modelo nunca tranquiliza"). Ahora además casi no se predice en BUS-BRA.
- **Benigno:** sale como "patrón compatible con una lesión benigna… no es un diagnóstico; debe interpretarlo una médica o un médico".
- **Efecto medido en la prueba, con los umbrales vigentes:**

  | Real | Nivel | Anterior | Ajustado |
  |---|---|---|---|
  | Maligno (68) | atención | 11 | **46** |
  | | no concluyente | 56 | 14 |
  | | patrón benigno | 1 | **8** |
  | Benigno (143) | atención | 10 | 18 |
  | | no concluyente | 118 | 26 |
  | | patrón benigno | 15 | 99 |

  El modelo ajustado detecta muchos más cánceres, pero **8 de 68 se mostrarían como patrón benigno**.
- **Umbrales:** `MLSettings` **no cambia**. Cambiarlo requeriría estudiarlo en otra partición, nunca en la prueba sellada. Volver "benigno" también no concluyente es una decisión de producto abierta.

## Integración
- **Exportación:** `ml/export_busi_onnx.py --version busi_busbra_ft_v1 --checkpoint …`. Solo carga checkpoints registrados en `CHECKPOINTS`; el pickle se revisó con `pickletools` y solo referencia `torch` y `collections`.
  - `.onnx`: `40efcfaa…85a8`.
  - Ficha: `ml/cards/busi_busbra_ft_v1.json`, `702326be…cfe84c`.
- **Equivalencia** con las opciones de sesión del servidor (`runtime.onnx_session_options`, EXTENDED). Se revisaron 2306 imágenes: 24 sintéticas, 780 de BUSI y 1502 de BUS-BRA de entrenamiento y validación (la prueba sellada no se usa).
  - **Resultados:**
    - la misma clase en las 2306;
    - CAM 7×7 contra Grad-CAM: máx. 8.1e-5 (tolerancia 1e-4);
    - CAM a tamaño completo: máx. 8.7e-5 (tolerancia 1e-3);
    - logits: mediana 9.5e-6, percentil 99 de 6.4e-5 y **máximo 3.3e-4**. **12 imágenes superaron la tolerancia original de 1e-4.**
  - **Diagnóstico**, con PyTorch en float64 como referencia exacta:
    - DISABLE, BASIC y EXTENDED dan el mismo error (de 1.1e-4 a 3.3e-4), y ALL lo multiplica por 3 o 4. El error está en los núcleos float32 de ONNX Runtime, no en las optimizaciones ni en el grafo exportado.
    - PyTorch en float32 se aleja de la referencia solo de 3e-6 a 1.5e-5.
    - Los logits del modelo ajustado son de 2 a 5 veces más grandes que los de v1, y el error crece con ellos. El error relativo va de 1.1e-5 a 8.5e-5.
  - **Efecto en el reporte** (las 2306, con las funciones del servidor `prediction_flags` y `build_report`, comparando los logits exactos con los de ONNX Runtime):
    - **0 cambios** en clase, marcas, nivel, palabras de confianza, porcentaje mostrado y "sospechoso";
    - diferencia máxima de probabilidad: 1.6e-5;
    - margen mínimo a un umbral: 2.3e-4 (confianza 0.60), mayor que esa diferencia.
  - **Decisión** de la responsable del proyecto, tomada **después de ver estos datos**:
    - para este modelo, la tolerancia de logits es **5e-4 absoluta**, siempre con la misma clase y el mismo CAM;
    - se aplica con `--logit-tol 5e-4`, y un modelo nuevo empieza otra vez en 1e-4;
    - los agregados están en `ml/finetune/resultados/equivalencia_busi_busbra_ft_v1.json`;
    - **límite:** el porcentaje mostrado se redondea a entero, y en teoría una imagen nueva a menos de 1.6e-5 de un ".5" podría mostrar un punto distinto. No pasó en ninguna de las 2306.
- **Tensores entre versiones de cv2** (`ml/check_preprocess_cv2.py`): de las mismas 2306 imágenes, **2306 son idénticas bit a bit** entre la conversión (cv2 4.10, numpy 1.26) y el servidor (cv2 4.14, numpy 2.5.4).
- **Huella de paridad:** `tests/fixtures/parity_busi_busbra_ft_v1.json`, con las 24 imágenes sintéticas; la generó la equivalencia con `--write-parity`.
- **Memoria** (Docker con 512 MB, el arnés del ADR 0017 y los dos modelos en la misma corrida), en pico de RSS:

  | Escenario | Anterior (v1.1) | `busi_busbra_ft_v1` |
  |---|---|---|
  | App con el modelo cargado | 151.2 MB | 149.5 MB |
  | Una ecografía | 182.0 MB | 180.2 MB |
  | Mastografía de 4096 px, 1 estudio (RLE, sin compresión, JPEG 2000) | 304.8–360.2 MB | 303.8–357.7 MB |
  | 2 estudios a la vez, peor caso JPEG 2000 | 406.9 MB | 415.7 MB |

  - Es la misma arquitectura y el mismo tamaño, así que no cambia nada.
  - Con `MAX_STUDIES_IN_FLIGHT=1` (el valor por defecto), el peor caso es 357.7 MB.
- **Entrega:**
  - bucket privado, prefijo `busi_busbra_ft_v1`, pesos primero y la ficha al final; verificado al descargarlo (los dos SHA-256 coinciden, la URL pública da 400, y v1 y v1.1 siguen intactos);
  - el código de `main` (`5dfc113`) carga el modelo desde el bucket con la huella fijada, dentro de 512 MB, y con una huella incorrecta falla cerrado;
  - el código desplegado ya carga esta ficha, así que no hace falta código nuevo para el modelo;
  - las dos variables de Render se cambian juntas;
  - para volver atrás: `MODEL_PREFIX=busi_efficientnet_b0_v1.1` y su SHA.

## Consecuencias
- Los análisis anteriores conservan su versión y su reporte; nunca se recalculan.
- "Acerca del modelo" marca cada evaluación interna como "no es una validación externa", y el aviso de prototipo sale siempre.
- **Siguiente paso honesto:** una validación externa de verdad, con datos de otro hospital, y una calibración estudiada en una partición propia.
