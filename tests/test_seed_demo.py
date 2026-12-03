"""seed_demo.py: crea un tenant de demostración sintético y lo limpia sin tocar a nadie más."""

import pytest
from sqlalchemy import text

from backend.scripts.seed_demo import DemoError, clean_demo, create_demo
from tests.helpers import auth_headers

pytestmark = pytest.mark.usefixtures("database")


@pytest.fixture(autouse=True)
def development(monkeypatch):
    """Los scripts de demo solo corren con BREASTGUARD_ENV=development."""
    from backend.scripts.demo_env import database_ref

    monkeypatch.setenv("BREASTGUARD_ENV", "development")
    monkeypatch.setenv("DEMO_DB_REF", database_ref())


def counts(owner_engine, tenant_id) -> dict[str, int]:
    tables = [
        "clinical.patients",
        "clinical.questionnaires",
        "clinical.self_exams",
        "clinical.symptom_entries",
        "clinical.audit_log",
        "control.users",
        "control.invitations",
    ]
    with owner_engine.connect() as conn:
        return {
            t: conn.execute(
                text(f"SELECT count(*) FROM {t} WHERE tenant_id = :t"), {"t": tenant_id}
            ).scalar_one()
            for t in tables
        }


def test_crea_y_limpia_sin_afectar_otros_tenants(
    owner_engine, tenant_factory, user_factory, client
):
    other = tenant_factory("clinica-real")
    doctor = user_factory(other, role="doctor")
    other_before = counts(owner_engine, other.id)

    result = create_demo("demo-clinica", admin_email="yo@example.com")
    created = counts(owner_engine, result.tenant_id)
    assert created["control.users"] == 3
    assert created["control.invitations"] == 3
    assert created["clinical.patients"] == 5
    assert created["clinical.questionnaires"] == 5
    assert created["clinical.self_exams"] == 5
    assert created["clinical.symptom_entries"] == 5
    assert created["clinical.audit_log"] == 1  # fila testigo del chequeo de aislamiento
    assert any("yo@example.com" in who for who in result.links)
    assert all("#token=" in url for url in result.links.values())
    # El personal queda invitado: nadie tiene contraseña todavía
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM control.users "
                    "WHERE tenant_id = :t AND hashed_password IS NOT NULL"
                ),
                {"t": result.tenant_id},
            ).scalar_one()
            == 0
        )

    assert counts(owner_engine, other.id) == other_before
    with pytest.raises(DemoError, match="ya existe"):
        create_demo("demo-clinica")

    clean_demo(owner_engine, "demo-clinica")
    assert all(v == 0 for v in counts(owner_engine, result.tenant_id).values())
    assert counts(owner_engine, other.id) == other_before
    assert client.get("/api/v1/auth/me", headers=auth_headers(doctor)).status_code == 200


@pytest.mark.parametrize("slug", ["clinica-real", "b2c", "demo"])
def test_solo_slugs_de_demostracion(owner_engine, slug):
    with pytest.raises(DemoError):
        create_demo(slug)
    with pytest.raises(DemoError):
        clean_demo(owner_engine, slug)


# --- Cuenta de médico de prueba (--doctor-account) ------------------------------------------
import logging  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import uuid  # noqa: E402

from backend.scripts import seed_demo  # noqa: E402
from tests.helpers import TestUser  # noqa: E402

SEARCH = "/api/v1/doctor/patients/search"


@pytest.fixture(autouse=True)
def credentials_dir(monkeypatch):
    """Carpeta ignorada por git, propia de cada prueba (se borra al terminar).

    autouse: TODAS las pruebas de este módulo, también las que solo llaman a clean_demo, usan
    esta carpeta. clean_demo borra el archivo de credenciales y nunca debe tocar el real.
    """
    path = seed_demo.REPO / "demo-credenciales" / f"pytest-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(seed_demo, "CREDENTIALS_DIR", path)
    monkeypatch.delenv(seed_demo.PASSWORD_ENV, raising=False)
    yield path
    shutil.rmtree(path, ignore_errors=True)


def login(client, email: str, password: str):
    return client.post("/api/v1/auth/token", data={"username": email, "password": password})


def staff_user(owner_engine, email: str) -> TestUser:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text("SELECT id, tenant_id, role, email FROM control.users WHERE email = :e"),
            {"e": email},
        ).one()
    return TestUser(id=row.id, tenant_id=row.tenant_id, role=row.role, email=row.email)


def test_cuenta_de_medico_inicia_sesion_y_solo_ve_sus_pacientes(
    owner_engine, client, credentials_dir, tenant_factory, user_factory, caplog
):
    other_doctor = user_factory(tenant_factory("clinica-real"), role="doctor")
    with caplog.at_level(logging.DEBUG):
        account = seed_demo.ensure_doctor_account("demo-clinica")
    assert account.created_tenant is True
    assert account.email == "demo-clinica-doctor-1@example.com"
    assert account.password and len(account.password) >= 24
    assert account.password not in caplog.text  # nunca en los logs
    saved = account.path.read_text(encoding="utf-8")
    assert f"contrasena={account.password}" in saved and account.email in saved

    # Inicia sesión por la ruta real y ve exactamente sus cinco pacientes sintéticas
    response = login(client, account.email, account.password)
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    page = client.post(SEARCH, json={}, headers=headers).json()
    assert page["total"] == 5
    assert all(row["display_name"].startswith("Paciente Demo") for row in page["items"])
    patient_id = page["items"][0]["id"]
    assert client.get(f"/api/v1/doctor/patients/{patient_id}", headers=headers).status_code == 200

    # El otro médico del mismo tenant no ve ninguna (RLS por médica responsable)
    second = staff_user(owner_engine, "demo-clinica-doctor-2@example.com")
    assert client.post(SEARCH, json={}, headers=auth_headers(second)).json()["total"] == 0
    # Una médica de OTRO tenant ni la ve ni la abre (404 sin revelar que existe)
    assert client.post(SEARCH, json={}, headers=auth_headers(other_doctor)).json()["total"] == 0
    denied = client.get(f"/api/v1/doctor/patients/{patient_id}", headers=auth_headers(other_doctor))
    assert denied.status_code == 404


def test_es_idempotente_y_rotate_cambia_la_contrasena(owner_engine, client, credentials_dir):
    first = seed_demo.ensure_doctor_account("demo-clinica")
    before = counts(owner_engine, staff_user(owner_engine, first.email).tenant_id)

    again = seed_demo.ensure_doctor_account("demo-clinica")
    assert again.password is None and again.created_tenant is False  # no cambia nada
    assert counts(owner_engine, staff_user(owner_engine, first.email).tenant_id) == before
    assert login(client, first.email, first.password).status_code == 200

    rotated = seed_demo.ensure_doctor_account("demo-clinica", rotate=True)
    assert rotated.password and rotated.password != first.password
    assert login(client, first.email, first.password).status_code == 401
    assert login(client, first.email, rotated.password).status_code == 200
    assert f"contrasena={rotated.password}" in rotated.path.read_text(encoding="utf-8")

    clean_demo(owner_engine, "demo-clinica")  # --clean borra también el archivo local
    assert not rotated.path.exists()


def test_contrasena_elegida_debe_ser_larga(owner_engine, client, credentials_dir, monkeypatch):
    monkeypatch.setenv(seed_demo.PASSWORD_ENV, "corta-de-15-car")
    with pytest.raises(DemoError, match="al menos 16"):
        seed_demo.ensure_doctor_account("demo-clinica")
    chosen = "una-frase-de-demo-larga-" + uuid.uuid4().hex[:6]
    monkeypatch.setenv(seed_demo.PASSWORD_ENV, chosen)
    account = seed_demo.ensure_doctor_account("demo-clinica")
    assert account.password == chosen
    assert login(client, account.email, chosen).status_code == 200


def test_no_escribe_en_un_archivo_que_git_podria_subir(owner_engine, monkeypatch):
    monkeypatch.setattr(seed_demo, "CREDENTIALS_DIR", seed_demo.REPO / "tests" / "no-ignorado")
    with pytest.raises(DemoError, match="no está ignorado"):
        seed_demo.ensure_doctor_account("demo-clinica")
    with owner_engine.connect() as conn:  # se niega ANTES de crear nada
        assert not conn.execute(
            text("SELECT count(*) FROM control.tenants WHERE slug = 'demo-clinica'")
        ).scalar_one()


def test_el_destino_debe_coincidir(monkeypatch):
    assert "localhost" in seed_demo.check_target("local")  # la base de pruebas es local
    with pytest.raises(DemoError, match="es localhost"):
        seed_demo.check_target("despliegue")
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://app_user:x@db.ejemplo.invalid:5432/app")
    with pytest.raises(DemoError, match="no es localhost"):
        seed_demo.check_target("local")


def test_main_imprime_la_contrasena_una_vez(owner_engine, credentials_dir, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["seed_demo", "--doctor-account", "--target", "local"])
    assert seed_demo.main() == 0
    out = capsys.readouterr()
    password = seed_demo.credentials_path("demo-clinica").read_text(encoding="utf-8")
    password = password.split("contrasena=", 1)[1].splitlines()[0]
    assert out.out.count(password) == 1 and password not in out.err
    # Segunda vez: no la vuelve a mostrar
    assert seed_demo.main() == 0
    assert password not in capsys.readouterr().out


def test_sin_destino_no_hace_nada(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["seed_demo", "--doctor-account"])
    assert seed_demo.main() == 1
    assert "--target" in capsys.readouterr().err


def test_env_file_se_lee_de_los_argumentos():
    """--env-file se carga antes de importar la app; aquí solo se comprueba el análisis."""
    assert seed_demo._env_file_from_argv(["x", "--env-file", "a/.env"]) == seed_demo.Path("a/.env")
    assert seed_demo._env_file_from_argv(["x", "--env-file=b.env"]) == seed_demo.Path("b.env")
    assert seed_demo._env_file_from_argv(["x", "--doctor-account"]) is None


def test_contrasena_demasiado_larga_no_se_filtra(credentials_dir, monkeypatch, capsys):
    """Más de 72 bytes: error claro, SIN el valor, y no se crea nada."""
    chosen = "ñ" * 40  # 80 bytes en UTF-8
    monkeypatch.setenv(seed_demo.PASSWORD_ENV, chosen)
    monkeypatch.setattr(sys, "argv", ["seed_demo", "--doctor-account", "--target", "local"])
    assert seed_demo.main() == 1
    out = capsys.readouterr()
    assert "72 bytes" in out.err
    assert chosen not in out.err and chosen not in out.out


@pytest.mark.parametrize("slug", ["demo-/../x", "demo-Mayus", "demo-a b", "demo-"])
def test_slug_con_formato_invalido(owner_engine, slug):
    with pytest.raises(DemoError, match="Slug inválido"):
        seed_demo.ensure_doctor_account(slug)
    with pytest.raises(DemoError, match="Slug inválido"):
        clean_demo(owner_engine, slug)


def test_rotate_cierra_la_sesion_abierta(owner_engine, client, credentials_dir):
    first = seed_demo.ensure_doctor_account("demo-clinica")
    token = login(client, first.email, first.password).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    seed_demo.ensure_doctor_account("demo-clinica", rotate=True)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_las_pruebas_no_tocan_las_credenciales_reales():
    """Guarda: ninguna prueba de este módulo apunta a la carpeta real demo-credenciales/."""
    assert seed_demo.CREDENTIALS_DIR != seed_demo.REPO / "demo-credenciales"
    assert seed_demo.CREDENTIALS_DIR.parent == seed_demo.REPO / "demo-credenciales"
