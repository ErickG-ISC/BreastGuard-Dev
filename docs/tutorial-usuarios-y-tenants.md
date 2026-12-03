# Tutorial: tenants y usuarios

Cómo dar de alta instituciones (tenants), personal y pacientes en BreastGuard, y qué hacer cuando algo falla. Cada paso está tomado del código y de las pantallas reales; los textos entre comillas son los que muestra la app.

Todos los correos y contraseñas de este documento son **ejemplos falsos** (`ana@example.com`, `<contraseña-de-ejemplo>`). Nunca escribas aquí credenciales reales.

---

## 1. Roles: qué puede hacer cada uno y qué NO ve

| Rol | Dónde entra | Qué hace | Qué NO ve |
|---|---|---|---|
| **`platform_admin`** (administración de la plataforma) | `/admin/tenants`, menú "Tenants" y "Auditoría de plataforma" | Da de alta instituciones, edita su nombre y plan, las desactiva o solicita su purga, gestiona el personal de **cualquier** institución, corre el chequeo de aislamiento y lee la bitácora de toda la plataforma | **Ningún dato clínico.** No tiene tenant: la base le muestra 0 filas clínicas. Ve solo **conteos** de pacientes |
| **`tenant_admin`** (administración de la institución) | `/institucion/usuarios`, menú "Usuarios" y "Bitácora" | Invita médicas y otras administradoras **de su institución**, cambia roles, desactiva y reactiva, restablece accesos y crea traspasos de pacientes entre médicas | **Ningún dato clínico**: ni nombres de pacientes ni análisis. Ve personas del equipo y "N pacientes (solo el conteo)". No ve otras instituciones |
| **Médica** (`doctor`) | `/medico`, menú "Panel" e "Importar paquete" | Ve y revisa **solo a sus pacientes**, aquellas de las que es responsable. Da de alta fichas ("Nueva paciente"), importa paquetes compartidos, sube estudios, asigna BI-RADS y exporta PDF o HL7 | A las pacientes **de otras médicas**, aunque sean de su misma institución; a las pacientes B2C con cuenta, salvo que le compartan un paquete; y cualquier dato de otra institución |
| **Paciente** | `/paciente` | Sus análisis, su diario, su autoexploración y sus recordatorios; comparte paquetes con su médica | Datos de cualquier otra persona. No entra al panel médico ni a la administración (403) |

Así lo garantiza el sistema:
- **La base hace cumplir el aislamiento**, no la pantalla. Postgres aplica Row Level Security forzado, y el tenant, el usuario y el rol salen solo del token de sesión verificado (ADR 0002, 0003 y 0009).
- **Si alguien pide un dato ajeno de una pantalla a la que su rol sí tiene acceso** (por ejemplo, la ficha de otra médica), **recibe un 404**, el mismo que si no existiera, y el intento queda en la auditoría. **Si su rol no tiene acceso a esa pantalla** (una administradora en el panel médico), recibe un 403.

---

## 2. Crear un tenant (institución)

**Quién:** solo la `platform_admin`. **Dónde:** `/admin/tenants`, botón **"Alta de tenant"**.

| Campo | Ejemplo | Reglas |
|---|---|---|
| "Nombre de la institución" | Clínica Ejemplo Norte | Texto libre |
| "Identificador (slug)" | `clinica-ejemplo-norte` | "Minúsculas, números y guiones; por ejemplo clinica-ejemplo. **No se puede cambiar.**" De 2 a 41 caracteres. Hay slugs reservados (`b2c`, `admin`, `api`, `public`, `control`, `clinical`, `transfer`…) y el prefijo `demo-` es solo para datos de demostración |
| "Tipo" | Institución | Fijo |
| "Plan (simulado)" | Básico / Pro / Enterprise | No hay cobro real |
| "Primer administrador": "Nombre completo" | Ana Ejemplo | — |
| "Correo del primer administrador" | `ana@example.com` | "Recibirá un enlace de un solo uso para elegir su contraseña." |

Al pulsar **"Crear tenant"**, todo ocurre en **una sola transacción**: si algo falla, no se crea nada.
1. Se crea el tenant.
2. Se crea su primera `tenant_admin`, **invitada y todavía sin contraseña**.
3. Se registra en la bitácora de plataforma.
4. Se guarda una fila testigo en la auditoría del tenant nuevo.

La pantalla muestra "Resultado del alta", con "Tenant registrado", "Administrador invitado" (con el estado del correo) y "Bitácora registrada". Después se abre sola la ventana **"Chequeo de aislamiento"**, que verifica cinco puntos y termina con "Aislamiento verificado":
- la app no usa un superusuario;
- sin contexto se ven 0 filas;
- el tenant nuevo ve 0 filas ajenas;
- nadie ve las suyas;
- la prueba es concluyente.

Si el correo no se pudo enviar, el aviso dice: "La cuenta quedó creada, pero no se pudo enviar el correo. Usa \"Reenviar invitación\" cuando el correo esté configurado." En ese caso ve a la [sección 5](#5-si-el-correo-no-llega).

En el detalle del tenant (`/admin/tenants/:id`) puedes:
- editar el nombre y el plan;
- ver los contadores ("Equipo", "Invitaciones pendientes", "Pacientes (conteo)", "Último acceso");
- gestionar sus usuarios y ver su bitácora;
- usar la "Zona de riesgo".

---

## 3. Agregar médicas a un tenant

### 3.1 Invitar
**Quién:** la `tenant_admin` de esa institución, en `/institucion/usuarios`, o la `platform_admin`, desde el detalle del tenant. Pulsa **"Invitar"** y llena "Invitar a una persona":

| Campo | Ejemplo |
|---|---|
| "Nombre completo" | Dra. Laura Ejemplo |
| "Correo" | `laura@example.com` |
| "Rol" | "Médico/a" o "Administración" |

"Recibirá un enlace de un solo uso para elegir su contraseña. Nadie más la conoce." Pulsa **"Enviar invitación"**. La persona aparece con el estado **"Invitación pendiente"**.

### 3.2 Aceptar y activar la cuenta
1. La médica abre el enlace del correo: `https://<frontend>/invitacion#token=…`.
2. La página "Activa tu cuenta" muestra su nombre, la institución y su correo enmascarado.
3. Escribe "Contraseña nueva" ("Al menos 12 caracteres. Solo tú la conocerás.") y la repite.
4. Pulsa **"Guardar contraseña"**. Aparece "Listo. Ya puedes iniciar sesión con tu nueva contraseña.", y su estado pasa a **"Activo"**.

El enlace **sirve una sola vez** y **vence en 48 horas**.

### 3.3 Asignarle pacientes
Una médica ve solo las fichas de las que es **responsable**. Las recibe de tres maneras:
1. **Las da de alta ella misma:** en `/medico`, botón **"Nueva paciente"**, con "Nombre" y "Edad (años)" ("Se guarda la edad de hoy, no la fecha de nacimiento."), y **"Dar de alta"**. Ella queda como responsable.
2. **Importa un paquete** que le compartió una paciente B2C: "Importar paquete", con el código de un solo uso.
3. **Traspaso** desde otra médica:
   - la administración abre el menú "Acciones" de la médica de origen, elige **"Traspasar pacientes"** y luego la "Doctora de destino";
   - la médica de destino ve de inmediato esas fichas, con el aviso "La administración te traspasó las pacientes de …";
   - pulsa **"Aceptar"** para pasar a ser la responsable;
   - la administración **nunca** ve los datos clínicos del traspaso.

No existe un botón para "asignar una paciente suelta" a otra médica: siempre se hace con un traspaso de todas las fichas de la médica de origen.

---

## 4. Pacientes

### 4.1 Registro B2C (por su cuenta)
En `/registro`, "Crear cuenta", en tres pasos:
1. **"Tus datos":** nombre, email y contraseña ("Al menos 8 caracteres.").
2. **"Consentimiento":** lee el consentimiento informado y marca "Leí y acepto el consentimiento informado. Entiendo que BreastGuard es una herramienta de apoyo y no un diagnóstico." Sin esa marca no se puede seguir.
3. **"Plan":** los planes son "una **simulación** del proyecto: no se realiza ningún cobro ni se piden datos de pago".

Al pulsar "Crear cuenta" se crean en una sola transacción la cuenta, el consentimiento (con su versión y su fecha), la suscripción simulada y su ficha. Entra directamente al cuestionario. Siempre queda en el tenant compartido `b2c`, nunca en una institución.

### 4.2 Desde una institución
**Las instituciones no invitan pacientes con cuenta.** Tienen dos caminos:
- **Ficha sin cuenta:** la médica la crea con "Nueva paciente" ([3.3](#33-asignarle-pacientes)). La paciente no inicia sesión; su información la lleva la médica.
- **Copia de una paciente B2C:** la paciente comparte un paquete desde "Compartir", y la médica lo importa. Queda una **copia** en la institución, con la médica como responsable.

---

## 5. Si el correo no llega

En el plan gratuito de Resend sin dominio verificado, los correos solo llegan a la dueña de la cuenta. **La app no muestra el enlace en pantalla**, a propósito: es una credencial. Opciones:

1. **"Reenviar invitación"** (menú "Acciones" de la persona, solo con el estado "Invitación pendiente"). Emite un enlace **nuevo** y el anterior deja de servir. Sirve si el correo ya funciona.
2. **Enlace de un solo uso en la terminal de quien opera.** Desde la raíz del repo, con el `.env` de esa base:
   ```
   python -m backend.scripts.invitation_link --email laura@example.com
   ```
   - Imprime "Enlace de invitación, de un solo uso (vence en 48 horas):" y la URL, revoca el anterior y lo anota en la bitácora.
   - Si la persona ya había entrado antes y quedó sin contraseña (por ejemplo, tras "Restablecer acceso"), emite uno de **restablecimiento**, que vence en **2 horas**.
   - No sirve para cuentas **activas**, que ya tienen contraseña; para ellas responde "La cuenta ya está activa; usa 'Restablecer acceso' en la administración". Tampoco sirve para pacientes ni para `platform_admin`.
   - Pásalo por un canal privado, nunca por uno público.
   - Para que apunte a la app publicada, define `PUBLIC_APP_URL` con la URL del frontend.

| Enlace | Duración | Usos |
|---|---|---|
| Invitación | 48 h | 1 |
| Restablecimiento de acceso | 2 h | 1 |

---

## 6. Desactivar, eliminar y restablecer

- **Desactivar a una persona:**
  - "Acciones" → **"Desactivar"**: "Pierde el acceso de inmediato, incluso si tiene la sesión abierta. Si atiende pacientes, traspásalas a otra doctora desde Acciones para que no queden sin médica."
  - Se revierte con **"Reactivar"**.
  - Nadie puede desactivarse a sí mismo, y una institución siempre conserva al menos una administradora.
- **Eliminar a una persona:** **no existe**. Se desactiva y su historial queda en la auditoría.
- **Restablecer una contraseña (personal):**
  - "Acciones" → **"Restablecer acceso"**: "Su contraseña deja de servir y se cierran sus sesiones abiertas. Recibirá un enlace para elegir otra." Ese enlace vence en 2 horas.
  - No hay "olvidé mi contraseña" en el inicio de sesión: el restablecimiento lo hace su administración.
- **Restablecer la contraseña de una paciente B2C:** **hoy no hay forma** desde la app. Es una limitación conocida.
- **Desactivar una institución:** en el detalle del tenant, "Zona de riesgo" → **"Desactivar institución"**. Nadie de ella puede entrar hasta que se reactive.
- **Eliminar una institución (purga):**
  1. "Solicitar purga" → escribe el slug para confirmar → "Solicitar purga". La institución queda desactivada de inmediato y la solicitud se puede cancelar.
  2. El borrado definitivo **lo ejecuta una persona** desde su computadora, con el rol dueño de la base: `python -m backend.scripts.purge_tenant --pending`. Pide escribir otra vez el slug de cada institución.
  3. La bitácora de plataforma se conserva.
  4. El tenant compartido `b2c` no se desactiva ni se purga.

---

## 7. Problemas comunes

| Síntoma | Causa | Solución |
|---|---|---|
| "El enlace no es válido, ya se usó o venció. Pide uno nuevo." | El enlace ya se usó, venció (48 h o 2 h) o se emitió uno más nuevo | "Reenviar invitación", o `invitation_link.py` ([sección 5](#5-si-el-correo-no-llega)) |
| "El email ya está registrado" (al invitar o registrarse) | Ese correo ya tiene una cuenta, en esta institución o en otra, porque un correo es una sola cuenta | Usa otro correo, o reactiva la cuenta existente si estaba desactivada |
| "El slug ya está en uso" o "Ese slug está reservado" | El identificador lo usa otra institución o es una palabra reservada | Elige otro slug; recuerda que no se puede cambiar después |
| La médica "no ve" a una paciente | La ficha es de otra médica, es de otra institución o es una paciente B2C que no le compartió nada | Haz un traspaso o pide a la paciente que comparta un paquete. Por diseño, el sistema responde 404 sin revelar si existe |
| "Email o contraseña incorrectos" (401) | Credenciales erróneas, o la cuenta sigue invitada y aún no tiene contraseña | Revisa el estado en "Usuarios"; si dice "Invitación pendiente", la persona debe aceptar su enlace |
| "La cuenta o la institución están desactivadas" (403) | La persona o su institución están desactivadas, o hay una purga solicitada | Reactívala, o cancela la purga |
| 403 al abrir una pantalla | El rol no tiene acceso, por ejemplo una administradora en el panel médico | Es lo esperado: cada rol tiene sus rutas ([sección 1](#1-roles-qué-puede-hacer-cada-uno-y-qué-no-ve)) |
| "Demasiados intentos. Espera un momento." | Límite de 10 inicios de sesión por minuto por IP | Espera un minuto |
| La sesión se cierra sola tras un cambio | Cambiar el rol o restablecer el acceso invalida las sesiones abiertas | Vuelve a iniciar sesión |

---

## 8. Quién crea a quién

| Quién crea → | `platform_admin` | `tenant_admin` | Médica | Paciente B2C | Ficha de institución |
|---|---|---|---|---|---|
| Script `create_platform_admin.py` (en la terminal) | ✔ | — | — | — | — |
| `platform_admin` | — | ✔ (al crear el tenant o después) | ✔ | — | — |
| `tenant_admin` | — | ✔ (de su institución) | ✔ (de su institución) | — | — |
| Médica | — | — | — | — | ✔ ("Nueva paciente" o importar paquete) |
| La propia persona (`/registro`) | — | — | — | ✔ | — |

```mermaid
flowchart TD
    S[Terminal: create_platform_admin.py] --> PA[platform_admin]
    PA -->|Alta de tenant| T[Tenant + primera tenant_admin invitada]
    T --> TA[tenant_admin]
    PA -->|Invitar| M[Médica]
    TA -->|Invitar| M
    TA -->|Traspasar pacientes| M
    M -->|Nueva paciente / Importar paquete| F[Ficha de institución]
    R[Registro público /registro] --> P[Paciente B2C en el tenant b2c]
    P -->|Compartir paquete| M
```

---

## Entorno local para probarlo

Para seguir el tutorial sin tocar el despliegue:
1. `docker compose up -d db` levanta el Postgres local en el puerto 54329.
2. Crea una base vacía en ese Postgres. En un `.env.local`, que git ignora, pon `DATABASE_URL` apuntando a ella, un `APP_DB_PASSWORD` de ejemplo, `SECRET_KEY`, `BREASTGUARD_ENV=development`, `EMAIL_BACKEND=console` y `PUBLIC_APP_URL=http://localhost:5173`.
3. `alembic -c backend/alembic.ini upgrade head` crea el esquema y el rol `app_user`.
4. `python -m backend.scripts.create_platform_admin --email admin@example.com --name "Admin"` pide la contraseña sin mostrarla.
5. `uvicorn backend.app.main:app` levanta el backend, y `cd frontend && npm run dev` el frontend, con `VITE_API_URL=http://localhost:8000/api/v1`.
6. Con `EMAIL_BACKEND=console` no sale ningún correo. Los enlaces se obtienen con `invitation_link.py`.

Las pruebas automáticas recorren este mismo flujo en `e2e/test_tutorial_usuarios.py`.

## Cuenta de médico de prueba para demos

`seed_demo.py` crea, o reutiliza, el tenant de demostración `demo-clinica`:
- cinco pacientes sintéticas;
- su médica de prueba **activa**, "Dra. Demo Uno" (`demo-clinica-doctor-1@example.com`), responsable de las cinco;
- el "Dr. Demo Dos", que no ve a ninguna y sirve para mostrar el aislamiento entre médicas.

```
# Local
python -m backend.scripts.seed_demo --doctor-account --target local --env-file .env.local
# Despliegue: muestra la base de destino (sin contraseñas) y pide escribir el slug
BREASTGUARD_ENV=development DEMO_DB_REF=<ref> python -m backend.scripts.seed_demo --doctor-account --target despliegue
```

- **La contraseña** (aleatoria, de 24 caracteres) se imprime **una sola vez** y se guarda en `demo-credenciales/demo-clinica-medico.txt`. Git ignora ese archivo, y el script se niega a escribir si no lo está.
- **Si se repite el comando,** no cambia nada. `--rotate` emite una contraseña nueva y cierra las sesiones.
- **Al terminar las demos:** `python -m backend.scripts.demo_credentials --lock` desactiva las cuentas sintéticas, y `seed_demo --clean` borra el tenant completo y el archivo local.
