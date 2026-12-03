"""Recorre docs/tutorial-usuarios-y-tenants.md en el navegador (local o CI; nunca Render).

Si un texto o un paso del tutorial deja de ser cierto, esta prueba falla. Datos sintéticos y
contraseñas de ejemplo generadas en la prueba.
"""

import secrets
import uuid
from urllib.parse import urlsplit

from playwright.sync_api import expect

from e2e.conftest import API, WEB
from tests.helpers import DEFAULT_PASSWORD, insert_tenant, insert_user


def password() -> str:
    return "Ejemplo-" + secrets.token_urlsafe(12)


def link_path(url: str) -> str:
    """El enlace usa PUBLIC_APP_URL; en la prueba se abre en el frontend local."""
    parts = urlsplit(url)
    return f"{WEB}{parts.path}#{parts.fragment}"


def operator_link(email: str) -> tuple[str, str]:
    """Sección 5: el enlace de un solo uso que imprime backend/scripts/invitation_link.py."""
    from backend.scripts.invitation_link import issue_link

    url, purpose = issue_link(email)
    return link_path(url), purpose


def login(page, email: str, secret: str, landing: str) -> None:
    page.goto(f"{WEB}/login")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Contraseña").fill(secret)
    page.get_by_role("button", name="Entrar").click()
    page.wait_for_url(f"**{landing}")


def accept(page, url: str, secret: str, title: str = "Activa tu cuenta") -> None:
    """Sección 3.2: fijar la contraseña con el enlace."""
    page.goto(url)
    expect(page.get_by_text(title)).to_be_visible()
    fields = page.locator("input[type=password]")
    fields.nth(0).fill(secret)
    fields.nth(1).fill(secret)
    page.get_by_role("button", name="Guardar contraseña").click()
    expect(
        page.get_by_text("Listo. Ya puedes iniciar sesión con tu nueva contraseña.")
    ).to_be_visible()


def api_login(stack, email: str, secret: str) -> int:
    return stack.http.post(
        f"{API}/auth/token", data={"username": email, "password": secret}
    ).status_code


def test_tutorial_de_punta_a_punta(stack, new_page):
    tag = uuid.uuid4().hex[:6]
    slug = f"clinica-tutorial-{tag}"
    admin_email, doctor_email = f"ana-{tag}@example.com", f"laura-{tag}@example.com"
    admin_pw, doctor_pw = password(), password()

    # 2. La platform_admin crea el tenant con su primera administradora (invitada)
    root = insert_user(stack.owner, None, role="platform_admin")
    page = new_page()

    login(page, root.email, DEFAULT_PASSWORD, "/admin/tenants")
    page.get_by_role("button", name="Alta de tenant").click()
    page.get_by_label("Nombre de la institución").fill("Clínica Ejemplo Tutorial")
    page.get_by_label("Identificador (slug)").fill(slug)
    page.get_by_label("Nombre completo").fill("Ana Ejemplo")
    page.get_by_label("Correo del primer administrador").fill(admin_email)
    page.get_by_role("button", name="Crear tenant").click()
    expect(page.get_by_text("Resultado del alta: Clínica Ejemplo Tutorial")).to_be_visible()
    expect(page.get_by_role("dialog").get_by_text("Aislamiento verificado")).to_be_visible()
    # Invitada: todavía no puede entrar
    assert api_login(stack, admin_email, admin_pw) == 401

    # 5. Sin correo real: enlace de la persona operadora (48 h) y 3.2 aceptarlo
    url, purpose = operator_link(admin_email)
    assert purpose == "invite"
    accept(new_page(), url, admin_pw)
    admin = new_page()
    login(admin, admin_email, admin_pw, "/institucion/usuarios")

    # 3.1 La tenant_admin invita a una médica
    admin.get_by_role("button", name="Invitar").click()
    dialog = admin.get_by_role("dialog")
    dialog.get_by_label("Nombre completo").fill("Laura Ejemplo")
    dialog.get_by_label("Correo").fill(doctor_email)
    dialog.get_by_role("button", name="Enviar invitación").click()
    row = admin.get_by_role("row").filter(has_text=doctor_email)
    expect(row.get_by_text("Invitación pendiente")).to_be_visible()

    # 3.2 La médica acepta y entra; 3.3 da de alta una ficha propia
    url, _ = operator_link(doctor_email)
    accept(new_page(), url, doctor_pw)
    doctor = new_page()
    login(doctor, doctor_email, doctor_pw, "/medico")
    doctor.get_by_role("button", name="Nueva paciente").click()
    new_patient = doctor.get_by_role("dialog")
    new_patient.get_by_role("textbox", name="Nombre").fill("Paciente Ejemplo Tutorial")
    new_patient.get_by_label("Edad (años)").fill("44")
    new_patient.get_by_role("button", name="Dar de alta").click()
    doctor.wait_for_url("**/medico/pacientes/**")
    patient_url = doctor.url

    # 1. Aislamiento: otra médica (otro tenant) no la ve y la URL directa no la revela
    foreign = insert_user(stack.owner, insert_tenant(stack.owner, f"otra-{tag}"), role="doctor")
    outsider = new_page()
    login(outsider, foreign.email, DEFAULT_PASSWORD, "/medico")
    expect(outsider.get_by_text("No hay pacientes con este filtro.")).to_be_visible()
    outsider.goto(patient_url)
    expect(outsider.get_by_text("Paciente no encontrada")).to_be_visible()

    # Cuatro personas ya entraron desde la misma IP de prueba; en la vida real serían IPs
    # distintas y no comparten el límite de 10 inicios de sesión por minuto
    from backend.app.api.rate_limit import limiter

    limiter.reset()

    # 6. Restablecer acceso: la contraseña anterior deja de servir; nuevo enlace de 2 h
    admin.reload()
    admin.get_by_role("button", name="Acciones para Laura Ejemplo").click()
    admin.get_by_role("menuitem", name="Restablecer acceso").click()
    admin.get_by_role("dialog").get_by_role("button", name="Restablecer").click()
    expect(admin.get_by_role("dialog")).to_have_count(0)
    assert api_login(stack, doctor_email, doctor_pw) == 401
    url, purpose = operator_link(doctor_email)
    assert purpose == "reset"
    new_pw = password()
    accept(new_page(), url, new_pw, title="Restablece tu acceso")
    assert api_login(stack, doctor_email, new_pw) == 200
    # 7. Un enlace usado ya no sirve
    used = new_page()
    used.goto(url)
    expect(
        used.get_by_text("El enlace no es válido, ya se usó o venció. Pide uno nuevo.")
    ).to_be_visible()

    # 6. Desactivar: pierde el acceso (403 con el mensaje del tutorial)
    admin.get_by_role("button", name="Acciones para Laura Ejemplo").click()
    admin.get_by_role("menuitem", name="Desactivar").click()
    admin.get_by_role("dialog").get_by_role("button", name="Desactivar").click()
    expect(admin.get_by_text("Usuario desactivado.")).to_be_visible()
    response = stack.http.post(
        f"{API}/auth/token", data={"username": doctor_email, "password": new_pw}
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "La cuenta o la institución están desactivadas"

    # 1. La tenant_admin no ve nada clínico: el panel médico le responde 403
    token = stack.http.post(
        f"{API}/auth/token", data={"username": admin_email, "password": admin_pw}
    ).json()["access_token"]
    clinical = stack.http.post(
        f"{API}/doctor/patients/search", json={}, headers={"Authorization": f"Bearer {token}"}
    )
    assert clinical.status_code == 403


def test_tutorial_registro_b2c(stack, new_page):
    """4.1 Registro con consentimiento: entra directo al cuestionario."""
    page = new_page(390, 844)
    page.goto(f"{WEB}/registro")
    page.get_by_label("Nombre completo").fill("Paciente Ejemplo B2C")
    page.get_by_label("Email").fill(f"paciente-{uuid.uuid4().hex[:6]}@example.com")
    secret = password()
    fields = page.locator("input[type=password]")
    fields.nth(0).fill(secret)
    fields.nth(1).fill(secret)
    page.get_by_role("button", name="Continuar").click()
    page.get_by_label(
        "Leí y acepto el consentimiento informado. Entiendo que BreastGuard es una herramienta "
        "de apoyo y no un diagnóstico."
    ).check()
    page.get_by_role("button", name="Continuar").click()
    expect(page.get_by_text("simulación", exact=False).first).to_be_visible()
    page.get_by_role("button", name="Crear cuenta").click()
    page.wait_for_url("**/cuestionario")
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
