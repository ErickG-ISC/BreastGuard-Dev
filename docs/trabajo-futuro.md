# Trabajo futuro

Funciones que **no** entran a la versión 1.0, por el congelamiento de funciones de la Semana 6. Cada una necesitaría su propio plan, sus pruebas y, cuando aplique, validación clínica.

## Modelo
- **Validación propia del modelo BUSI (ADR 0017):**
  - medir las métricas en una partición distinta de la usada para los umbrales, con intervalos bootstrap;
  - hacer una prueba externa (BUS-BRA, maligno contra el resto, con cambio de dominio).

  Solo entonces `verified_by_team` pasa a `true`.
- **Calibración** por escalado de temperatura, en un conjunto de validación separado (ADR 0014), y revisión de los umbrales con `threshold_effect`.
- **Modelo de mastografía validado,** con otro dataset (CBIS-DDSM, INbreast, VinDr-Mammo). Hoy la mastografía es solo un prototipo con aviso.
- **Segmentación y medidas de la lesión** del modelo de Onco AI: tamaño en mm, forma, eco, margen y cuadrante. No se portan porque sus estimaciones no son fiables (el dice reportado por el origen es bajo y la escala en mm se asume con un campo de visión fijo).
- **Filtro de entrada para rechazar imágenes que no son de mama** (`breast_image_gate.py` de Onco AI). En la evaluación rechazó el 100 % de las ecografías y mastografías sintéticas como "ruido o estática". Activarlo exigiría:
  - recalibrar sus umbrales con BUSI y con mastografías reales públicas;
  - demostrar que no rechaza imágenes válidas;
  - cambiar las imágenes sintéticas de las pruebas y la demo.

## Interoperabilidad y producto
- **HL7 real** contra un HIS o RIS: MLLP con TLS, ACK y códigos LOINC y RadLex, o FHIR `DiagnosticReport` (`docs/hl7-integracion.md`).
- **Empaquetado móvil** (Capacitor) y notificaciones push.
- **Autenticación multifactor** para el personal médico y la administración.
- **Base dedicada por institución,** con aislamiento físico. Hoy el aislamiento es lógico: RLS en una sola base (ADR 0002).
- **Validación clínica y trámites regulatorios** (software como dispositivo médico) antes de cualquier uso real.
