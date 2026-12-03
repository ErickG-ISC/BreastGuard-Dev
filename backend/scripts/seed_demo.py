"""Crea o limpia un tenant de DEMOSTRACIÓN con personal invitado y datos clínicos SINTÉTICOS.

Uso, desde la raíz del repo (contra la base de DESARROLLO):
    python -m backend.scripts.seed_demo --create [--slug demo-clinica] [--name "Clínica X"]
                                            [--admin-email tu@correo]
    python -m backend.scripts.seed_demo --clean  [--slug demo-clinica]

--create se conecta como app_user (nunca como dueño):
- en control: el tenant, un tenant_admin y dos médicos INVITADOS (sin contraseña); los enlaces
  de invitación se imprimen SOLO en esta terminal;
- en clinical, con el contexto de la primera médica: cinco pacientes sintéticas como fichas de
  la institución (sin cuenta, ella como responsable) con cuestionario, autoexploración y diario.
  Sin imágenes (un análisis requeriría Storage y el modelo).

--clean reutiliza purge_tenant (rol dueño de DATABASE_URL) y solo acepta slugs `demo-…`: no
puede tocar ningún otro tenant. También borra el archivo local de credenciales del tenant.

Cuenta de MÉDICO DE PRUEBA para las demos (docs/tutorial-usuarios-y-tenants.md):
    python -m backend.scripts.seed_demo --doctor-account --target local|despliegue
                                        [--slug demo-clinica] [--rotate] [--env-file RUTA]
- Crea el tenant demo si no existe (como --create) y activa a la "Dra. Demo Uno"
  (`<slug>-doctor-1@example.com`) con el MISMO servicio que la app (`invitations.issue` +
  `invitations.accept`, la contraseña validada con el esquema de la API). Es responsable de las
  cinco pacientes sintéticas; el "Dr. Demo Dos" no tiene ninguna.
- Contraseña aleatoria (24 caracteres) o la de DEMO_DOCTOR_PASSWORD (mínimo 16). Se imprime UNA
  vez y se guarda en `demo-credenciales/<slug>-medico.txt`, que debe estar ignorado por git: si
  `git check-ignore` no lo confirma, no se toca nada.
- Idempotente: si la cuenta ya tiene contraseña, no la cambia; `--rotate` la cambia por el camino
  de "Restablecer acceso" (cierra sus sesiones).
- `--target local` exige que la base sea localhost; `--target despliegue` muestra la base de
  destino (sin contraseñas) y pide teclear el slug para confirmar.
"""

import argparse
import os
import re
import secrets
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv


def _env_file_from_argv(argv: list[str]) -> Path | None:
    """--env-file se carga ANTES de importar la app (que lee SECRET_KEY al importarse)."""
    for index, arg in enumerate(argv):
        if arg == "--env-file" and index + 1 < len(argv):
            return Path(argv[index + 1])
        if arg.startswith("--env-file="):
            return Path(arg.split("=", 1)[1])
    return None


load_dotenv()
_EARLY_ENV_FILE = _env_file_from_argv(sys.argv) if __name__ == "__main__" else None
if _EARLY_ENV_FILE is not None and _EARLY_ENV_FILE.is_file():
    load_dotenv(_EARLY_ENV_FILE, override=True)

from pydantic import ValidationError  # noqa: E402
from sqlalchemy import Engine, create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.app.content.questionnaire import QUESTIONNAIRE_VERSION, AnswersV1  # noqa: E402
from backend.app.content.risk_rules import evaluate  # noqa: E402
from backend.app.content.self_exam import SELF_EXAM_VERSION  # noqa: E402
from backend.app.db import TenantContext, new_session  # noqa: E402
from backend.app.models.clinical import (  # noqa: E402
    Patient,
    Questionnaire,
    SelfExam,
    SymptomEntry,
)
from backend.app.models.control import Tenant, User  # noqa: E402
from backend.app.schemas.tenants import InvitationAcceptIn  # noqa: E402
from backend.app.services import admin_events, audit, invitations  # noqa: E402
from backend.scripts.demo_env import require_development  # noqa: E402
from backend.scripts.purge_tenant import PurgeSummary, purge_tenant  # noqa: E402

DEMO_PREFIX = "demo-"
REPO = Path(__file__).resolve().parents[2]
CREDENTIALS_DIR = REPO / "demo-credenciales"  # ignorado por git (.gitignore)
DOCTOR_INDEX = 1  # posición de la "Dra. Demo Uno" en STAFF: la responsable de las pacientes
PASSWORD_ENV = "DEMO_DOCTOR_PASSWORD"
PASSWORD_MIN = 16
PASSWORD_MAX_BYTES = 72
DEMO_SLUG = re.compile(r"demo-[a-z0-9][a-z0-9-]{0,35}")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
STAFF = (
    ("tenant_admin", "Administración Demo"),
    ("doctor", "Dra. Demo Uno"),
    ("doctor", "Dr. Demo Dos"),
)
# Respuestas y síntomas inventados; ninguna persona real
PATIENTS = (
    ("Paciente Demo A", 34, "none", [], ["sensibilidad"]),
    ("Paciente Demo B", 46, "first_degree", [], ["bulto", "dolor"]),
    ("Paciente Demo C", 52, "none", ["lump"], ["bulto"]),
    ("Paciente Demo D", 41, "second_degree", [], []),
    ("Paciente Demo E", 29, "none", [], ["dolor"]),
)


class DemoError(Exception):
    pass


@dataclass
class DemoResult:
    tenant_id: uuid.UUID
    links: dict[str, str] = field(default_factory=dict)


def _check_slug(slug: str) -> None:
    if not slug.startswith(DEMO_PREFIX):
        raise DemoError(
            f"Por seguridad, el tenant de demostración debe empezar por {DEMO_PREFIX!r}"
        )
    # Mismo formato que la base (ck_tenants_slug); además es parte de un nombre de archivo
    if not DEMO_SLUG.fullmatch(slug):
        raise DemoError("Slug inválido: demo- y luego minúsculas, números y guiones")


def _event(
    db: Session, action: str, tenant_id: uuid.UUID, target_type: str, target_id, details=None
):
    admin_events.record(
        db,
        actor_id=None,
        actor_role="system",
        action=action,
        tenant_id=tenant_id,
        target_type=target_type,
        target_id=target_id,
        ip=None,
        details=details,
    )


def create_demo(
    slug: str = "demo-clinica",
    admin_email: str | None = None,
    name: str = "Clínica de Demostración",
) -> DemoResult:
    require_development()
    _check_slug(slug)
    with new_session() as db:
        if db.scalars(select(Tenant.id).where(Tenant.slug == slug)).first():
            raise DemoError(f"El tenant {slug!r} ya existe; límpialo antes con --clean")
        tenant = Tenant(slug=slug, name=name, kind="institucion", plan="pro")
        db.add(tenant)
        db.flush()
        _event(db, "tenant.create", tenant.id, "tenant", tenant.id, {"plan": "pro"})

        result = DemoResult(tenant_id=tenant.id)
        staff: list[User] = []
        for index, (role, name) in enumerate(STAFF):
            email = (
                admin_email
                if role == "tenant_admin" and admin_email
                else f"{slug}-{role}-{index}@example.com"
            )
            user = User(tenant_id=tenant.id, email=email, full_name=name, role=role)
            db.add(user)
            db.flush()
            token = invitations.issue(db, user, "invite", None)
            _event(db, "user.invite", tenant.id, "user", user.id, {"role": role})
            result.links[f"{role} <{email}>"] = invitations.invitation_url(token)
            staff.append(user)

        db.commit()
        tenant_id, admin_id, doctor_id = tenant.id, staff[0].id, staff[1].id

    # Fila testigo del chequeo de aislamiento, como la administradora del tenant
    with new_session(TenantContext(tenant_id, admin_id, "tenant_admin")) as db:
        audit.record(
            db,
            tenant_id=tenant_id,
            actor_id=admin_id,
            actor_role="tenant_admin",
            action="tenant.create",
            resource_type="tenant",
            resource_id=tenant_id,
        )
        db.commit()

    # Pacientes de la institución: fichas sin cuenta, con la primera médica como responsable
    # (ADR 0009). Se crean con el contexto de esa médica: RLS solo deja escribir sus pacientes.
    with new_session(TenantContext(tenant_id, doctor_id, "doctor")) as db:
        today = date.today()
        for name, age, family, current, symptoms in PATIENTS:
            patient = Patient(
                display_name=name,
                origin="creado",
                responsible_doctor_id=doctor_id,
                age_years=age,
                age_recorded_on=today,
                status="pendiente",
            )
            db.add(patient)
            db.flush()
            answers = AnswersV1(
                age=age,
                family_history_breast=family,
                family_history_ovarian=False,
                brca_mutation="unknown",
                previous_biopsy=False,
                hormone_therapy=False,
                current_symptoms=current,
                last_checkup="1_to_2y",
            )
            evaluation = evaluate(answers)
            db.add(
                Questionnaire(
                    patient_id=patient.id,
                    version=QUESTIONNAIRE_VERSION,
                    answers=answers.model_dump(),
                    risk_factors=evaluation.factors,
                    summary_level=evaluation.level,
                )
            )
            finished = datetime.now(UTC) - timedelta(days=10)
            exam = SelfExam(
                patient_id=patient.id,
                created_by=doctor_id,
                content_version=SELF_EXAM_VERSION,
                started_at=finished - timedelta(minutes=8),
                finished_at=finished,
                noticed_change="si" if symptoms else "no",
            )
            db.add(exam)
            db.flush()
            for offset, symptom in enumerate(symptoms):
                db.add(
                    SymptomEntry(
                        patient_id=patient.id,
                        created_by=doctor_id,
                        entry_date=today - timedelta(days=10 - offset * 3),
                        side="izquierdo",
                        zone="superior_externo",
                        symptoms=[symptom],
                        intensity=3 + offset,
                        self_exam_id=exam.id if offset == 0 else None,
                        in_period=offset == 1,
                    )
                )
        db.commit()
    return result


def clean_demo(engine: Engine, slug: str = "demo-clinica") -> PurgeSummary:
    require_development()
    _check_slug(slug)
    summary = purge_tenant(engine, slug)
    credentials_path(slug).unlink(missing_ok=True)  # la cuenta ya no existe
    return summary


# --- Cuenta de médico de prueba ------------------------------------------------------------
@dataclass
class DoctorAccount:
    email: str
    slug: str
    password: str | None  # None: ya existía y no se cambió
    created_tenant: bool
    path: Path


def doctor_email(slug: str) -> str:
    return f"{slug}-doctor-{DOCTOR_INDEX}@example.com"


def credentials_path(slug: str) -> Path:
    return CREDENTIALS_DIR / f"{slug}-medico.txt"


def ensure_ignored(path: Path) -> None:
    """Se niega a escribir credenciales en un archivo que git podría subir."""
    try:
        result = subprocess.run(
            ["git", "check-ignore", "-q", str(path)], cwd=REPO, capture_output=True, check=False
        )
    except FileNotFoundError:
        raise DemoError("No se encontró git para comprobar que el archivo está ignorado") from None
    if result.returncode != 0:
        raise DemoError(f"{path.relative_to(REPO)} no está ignorado por git: no se escribe")


def new_password() -> str:
    chosen = os.environ.get(PASSWORD_ENV)
    if chosen is not None:
        if len(chosen) < PASSWORD_MIN:
            raise DemoError(f"{PASSWORD_ENV} debe tener al menos {PASSWORD_MIN} caracteres")
        if len(chosen.encode("utf-8")) > PASSWORD_MAX_BYTES:  # límite de bcrypt; sin el valor
            raise DemoError(f"{PASSWORD_ENV} no puede superar {PASSWORD_MAX_BYTES} bytes")
        return chosen
    return secrets.token_urlsafe(18)  # 24 caracteres


def check_target(target: str) -> str:
    """Comprueba que la base (la del dueño y la de app_user) es la del destino pedido.

    Devuelve una descripción de la base SIN contraseñas, para mostrarla antes de confirmar.
    """
    from sqlalchemy.engine import make_url

    from backend.app.db import app_database_url
    from backend.scripts.demo_env import database_ref

    hosts = {make_url(os.environ["DATABASE_URL"]).host, app_database_url().host}
    local = hosts <= LOCAL_HOSTS
    if target == "local" and not local:
        raise DemoError("--target local, pero la base no es localhost: no se toca nada")
    if target == "despliegue" and local:
        raise DemoError("--target despliegue, pero la base es localhost: usa --target local")
    owner = make_url(os.environ["DATABASE_URL"])
    return f"{owner.host}:{owner.port}/{owner.database} (ref {database_ref()})"


def ensure_doctor_account(
    slug: str = "demo-clinica",
    *,
    rotate: bool = False,
    name: str = "Clínica de Demostración",
    admin_email: str | None = None,
) -> DoctorAccount:
    """Crea (o reutiliza) el tenant demo y deja ACTIVA a su médica de prueba.

    Idempotente: si ya tiene contraseña, no la cambia salvo con `rotate`. La contraseña se fija
    con el mismo servicio que `POST /auth/invitations/accept`.
    """
    require_development()
    _check_slug(slug)
    path = credentials_path(slug)
    ensure_ignored(path)  # antes de cambiar nada

    with new_session() as db:
        exists = db.scalars(select(Tenant.id).where(Tenant.slug == slug)).first() is not None
    created = False
    if not exists:
        create_demo(slug, admin_email, name)
        created = True

    email = doctor_email(slug)
    with new_session() as db:
        row = db.execute(
            select(User, Tenant)
            .join(Tenant, Tenant.id == User.tenant_id)
            .where(Tenant.slug == slug, func.lower(User.email) == email, User.role == "doctor")
            .with_for_update(of=User)
        ).first()
        if row is None:
            raise DemoError(
                f"El tenant {slug!r} no tiene a la médica de prueba {email}; límpialo con --clean "
                "y vuelve a crearlo"
            )
        user, tenant = row
        if not user.is_active or not tenant.is_active:
            raise DemoError(
                "La cuenta o el tenant demo están desactivados (p. ej. por demo_credentials "
                "--lock); reactívalos desde la administración o límpialo con --clean"
            )
        if user.hashed_password is not None and not rotate:
            return DoctorAccount(email, slug, None, created, path)

        password = new_password()
        purpose = "invite"
        if user.hashed_password is not None:  # --rotate: el camino de "Restablecer acceso"
            now = datetime.now(UTC)
            user.hashed_password = None
            user.sessions_valid_after = now
            user.updated_at = now
            purpose = "reset"
            _event(db, "user.access_reset", tenant.id, "user", user.id)
        token = invitations.issue(db, user, purpose, None)
        try:
            data = InvitationAcceptIn(token=token, password=password)  # validación de la API
        except ValidationError:
            # Nunca el mensaje de pydantic: incluye el valor (la contraseña) en input_value
            db.rollback()
            raise DemoError("La contraseña no cumple las reglas (12 a 72 bytes)") from None
        invitations.accept(db, data.token, data.password, None)  # hace commit

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "# Cuenta de médico de PRUEBA (datos sintéticos). Archivo local: nunca lo subas.\n"
            f"tenant={slug}\ncorreo={email}\ncontrasena={password}\n"
            f"emitida={datetime.now(UTC).isoformat(timespec='seconds')}\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise DemoError(
            f"La contraseña quedó fijada, pero no se pudo guardar el archivo ({type(exc).__name__}"
            "). Arregla la carpeta y emite otra con --rotate."
        ) from None
    try:
        path.chmod(0o600)
    except OSError:  # en Windows no aplica
        pass
    return DoctorAccount(email, slug, password, created, path)


def _doctor_account(args) -> int:
    where = check_target(args.target)
    print(f"Base de destino: {where}")
    if args.target == "despliegue":
        typed = input(
            f"Se creará o activará la médica de prueba del tenant {args.slug!r} en ESA base. "
            "Escribe el slug para confirmar: "
        )
        if typed.strip() != args.slug:
            print("Confirmación incorrecta; no se cambió nada.", file=sys.stderr)
            return 1
    account = ensure_doctor_account(
        args.slug, rotate=args.rotate, name=args.name, admin_email=args.admin_email
    )
    if account.created_tenant:
        print(f"Tenant de demostración creado: {args.slug} (el resto del personal sigue invitado)")
    if account.password is None:
        print(f"La médica de prueba {account.email} ya tiene contraseña: no se cambió.")
        print(f"Está en {account.path} (si lo borraste, usa --rotate para emitir otra).")
        return 0
    print("Médica de prueba lista (la contraseña se muestra UNA vez; no la pegues en el repo):")
    print(f"  correo:     {account.email}")
    print(f"  contraseña: {account.password}")
    print(f"  guardada en {account.path} (ignorado por git)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--create", action="store_true")
    action.add_argument("--clean", action="store_true")
    action.add_argument("--doctor-account", action="store_true", help="Médica de prueba activa")
    parser.add_argument("--slug", default="demo-clinica")
    parser.add_argument("--name", default="Clínica de Demostración", help="Nombre visible")
    parser.add_argument("--admin-email", help="Correo del tenant_admin (p. ej. el tuyo)")
    parser.add_argument("--target", choices=["local", "despliegue"], help="Con --doctor-account")
    parser.add_argument("--rotate", action="store_true", help="Cambia la contraseña existente")
    parser.add_argument("--env-file", type=Path, help="Otro archivo de variables (p. ej. local)")
    args = parser.parse_args()
    if args.env_file:
        if not args.env_file.is_file():
            print(f"No existe {args.env_file}", file=sys.stderr)
            return 1
        load_dotenv(args.env_file, override=True)
    if args.doctor_account and not args.target:
        print("--doctor-account necesita --target local o --target despliegue", file=sys.stderr)
        return 1

    try:
        if args.doctor_account:
            return _doctor_account(args)
        if args.create:
            result = create_demo(args.slug, args.admin_email, args.name)
            print(f"Tenant de demostración creado: {args.slug} ({result.tenant_id})")
            print("Enlaces de invitación (de un solo uso; no los compartas por canales públicos):")
            for who, url in result.links.items():
                print(f"  {who}: {url}")
            return 0
        from sqlalchemy.engine import make_url

        target = make_url(os.environ["DATABASE_URL"])
        print(f"Base de destino: {target.host}:{target.port}/{target.database}")
        typed = input(f"Esto borra TODOS los datos de {args.slug!r}. Escribe el slug: ")
        if typed.strip() != args.slug:
            print("Confirmación incorrecta; no se borró nada.", file=sys.stderr)
            return 1
        engine = create_engine(os.environ["DATABASE_URL"])
        try:
            summary = clean_demo(engine, args.slug)
        finally:
            engine.dispose()
        for table, count in summary.deleted.items():
            print(f"Borradas {count} filas de {table}")
        return 0
    except Exception as exc:  # mensajes claros para el operador, sin trazas con datos
        print(f"No se pudo completar: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
