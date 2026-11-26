# Fine-tuning del modelo BUSI con BUS-BRA (rama `ml-finetune`)

Experimento **fuera de producción**: nada de esta carpeta se despliega. El objetivo es reducir los cánceres predichos como normal y mejorar el AUROC fuera de BUSI. La política "el modelo nunca tranquiliza" se mantiene en cualquier caso.

## Reglas de rigor (fijadas antes de entrenar)
- **BUS-BRA, partición por paciente** (columna `Case`):
  - 60/20/20, estratificada por patología y equipo;
  - semilla fija 20261124, guardada en `particion_busbra.csv`;
  - en la prueba, una imagen por paciente (la primera por `ID`).
- **La prueba se usa UNA sola vez,** al final, con `evaluar_prueba.py`. Al terminar escribe el sello `PRUEBA_USADA.json` y se niega a repetir. El modo `--ensayo` corre lo mismo con los pacientes de validación para probar el código.
- **BUSI** solo sirve para entrenamiento y validación (85/15 por imagen). No tiene ids de paciente, así que **no se usa para afirmar desempeño**; solo para el diagnóstico de atajo.
- **Normales** solo de BUSI; benignas y malignas, de los dos conjuntos.
- **Punto de partida:** los pesos actuales, con `weights_only=True`, torch 2.6 y SHA-256 verificado. Mismas 3 clases y mismo orden (benign, malignant, normal). Mismo preprocesamiento que el servidor (`gray3_area_imagenet`).
- **Entrenamiento:**
  - pérdida con pesos por clase;
  - descongelado en 3 etapas (clasificador; más `features[6:]`; todo);
  - aumento realista (brillo, contraste, gamma, desenfoque leve, recorte de escala, volteo horizontal, rotación de ±10°);
  - parada temprana con paciencia de 4, según el AUROC de maligno en la validación de BUS-BRA.
- **Criterios de éxito**, medidos en la prueba y comparados con el modelo actual en los mismos pacientes:
  1. AUROC de maligno ≥ 0.85;
  2. ≤ 5 % de cánceres predichos como normal;
  3. sin alarma de atajo por la fuente (regla en `evaluar_prueba.py`).

  Se evalúa la estimación puntual y se informan los intervalos bootstrap del 95 %.

## Datos (fuera de git)
- `ml/datos/busi/{benign,malignant,normal}/`. Al-Dhabyani W. et al., *Data in Brief* 28 (2020) 104863.
- `ml/datos/busbra/` (imágenes y `bus_data.csv`). Gómez-Flores W., Gregorio-Calas M. J., Pereira W. C. A., "BUS-BRA: A Breast Ultrasound Dataset for Assessing Computer-aided Diagnosis Systems", *Medical Physics* 51 (2024) 3110–3123, doi:10.1002/mp.16812. Datos: doi:10.5281/zenodo.8231412, **CC BY 4.0** (atribución obligatoria).
- Pesos de origen: `ml/candidato/busi_standalone/` (Onco AI, autoría y licencia por confirmar; el modelo derivado hereda esa nota).

## Opción A: Colab con GPU (recomendada)
1. En tu computadora, ejecuta `python ml/finetune/make_colab_bundle.py`. Genera `colab_codigo.zip` (solo código).
2. Sube a Colab `colab_codigo.zip`, un zip de `busi_standalone/`, otro de `ml/datos/busi/` y otro de `ml/datos/busbra/`.
3. En Colab, con *Entorno de ejecución → GPU T4*:
   ```
   !unzip -q colab_codigo.zip -d repo && mkdir -p repo/ml/candidato repo/ml/datos
   !unzip -q busi_standalone.zip -d repo/ml/candidato/ && unzip -q busi.zip -d repo/ml/datos/ && unzip -q busbra.zip -d repo/ml/datos/
   !pip install -q torch==2.6.0 torchvision==0.21.0 -r repo/ml/requirements-ml.txt
   %cd repo
   !python ml/finetune/train.py --package ml/candidato/busi_standalone --busi ml/datos/busi \
       --busbra ml/datos/busbra --particion ml/finetune/particion_busbra.csv \
       --out ml/candidato/finetune --batch 32 --workers 2
   ```
   Tarda unos 15–30 min.
4. Descarga `ml/candidato/finetune/` (el `.pt`, `historial.json` y `config.json`) y déjalo en la misma ruta de tu computadora, que está ignorada por git.

## Opción B: CPU local (Docker)
Esta laptop tarda unos 12 min por época, unas 2.5–3 h con parada temprana:
```
docker run --rm --memory=3.5g --shm-size=1g -v "<repo>:/repo:ro" -v "<repo>/ml/candidato/finetune:/out" -w /repo python:3.12-slim sh -c \
  "pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 torchvision==0.21.0 && pip install -r ml/requirements-ml.txt && \
   python -I ml/finetune/train.py --package ml/candidato/busi_standalone --busi ml/datos/busi --busbra ml/datos/busbra \
   --particion ml/finetune/particion_busbra.csv --out /out --batch 16 --workers 2"
```
Al terminar cada época se guarda `checkpoint.pt` en `--out`, con escritura atómica. Incluye:
- el modelo y el optimizador;
- la etapa y la época;
- el mejor estado, la paciencia y el historial.

Si el proceso se corta, se repite el mismo comando con `--resume`: se pierde como mucho la época en curso, y el barajado y el aumento de datos son los mismos.

Sin `--resume`, el script se niega a empezar si ya hay un checkpoint en esa carpeta.

## Evaluación final (una sola vez)
```
python ml/finetune/evaluar_prueba.py --package ml/candidato/busi_standalone \
    --checkpoint ml/candidato/finetune/busi_busbra_ft_v1.pt --busi ml/datos/busi \
    --busbra ml/datos/busbra --particion ml/finetune/particion_busbra.csv --out ml/candidato/finetune
```
**Si cumple los tres criterios:**
- se exporta con el flujo existente (`ml/export_busi_onnx.py`, con la huella del checkpoint nuevo);
- se verifican la equivalencia, la huella de paridad y la memoria con 512 MB;
- el `.onnx` y su ficha se entregan fuera de git.

**No se despliega.**
