"""validate_model con un modelo ONNX: usa el motor de la ficha, nunca LiteRT (antes fallaba)."""

import json
import subprocess
import sys
from pathlib import Path

from tests.ml.test_onnx import requires_ort, tiny_dir

REPO = Path(__file__).resolve().parents[2]
# Ejecuta la herramienta con las huellas en otra carpeta (el repo puede montarse solo lectura)
RUNNER = (
    "import sys; from pathlib import Path; from backend.ml_tools import validate_model as v; "
    "v.FIXTURES = Path(sys.argv[1]); sys.argv = ['validate_model', '--model-dir', sys.argv[2]]; "
    "v.main()"
)


def run(model_dir: Path, fixtures: Path) -> tuple[int, dict]:
    done = subprocess.run(
        [sys.executable, "-c", RUNNER, str(fixtures), str(model_dir)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return done.returncode, json.loads(done.stdout)


@requires_ort
def test_onnx_sin_huella_valida_y_avisa(tmp_path):
    code, report = run(tiny_dir(tmp_path), tmp_path / "sin-huellas")
    assert code == 0 and report["ok"] is True
    assert report["smoke"] == "ok"
    assert report["parity"].startswith("omitida")
    assert any("Paridad ONNX sin verificar" in w for w in report["warnings"])


@requires_ort
def test_onnx_fuera_de_la_huella_falla(tmp_path):
    """Con una huella que no corresponde al modelo, la validación termina con código 1."""
    from backend.ml_tools.parity import synthetic_set

    fixtures = tmp_path / "huellas"
    fixtures.mkdir()
    rows = [{"name": name, "probabilities": [1.0, 0.0, 0.0]} for name, _ in synthetic_set()]
    (fixtures / "parity_tiny-onnx-1.json").write_text(json.dumps({"images": rows}))
    code, report = run(tiny_dir(tmp_path), fixtures)
    assert code == 1 and report["ok"] is False
    assert report["parity"]["failures"]
