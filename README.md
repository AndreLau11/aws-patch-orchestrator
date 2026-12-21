<div align="center">

# 🩹 aws-patch-orchestrator

**Parches mensuales para tus servidores EC2, sin sustos: revisa, respalda, parcha por lotes, verifica y limpia. Y por defecto, solo te muestra lo que haría.**

Orquesta el parchado de instancias EC2 con AWS Systems Manager (SSM): primero comprueba que cada servidor esté en condiciones, luego saca una copia de seguridad (AMI), instala los parches por lotes pequeños, confirma que todo quedó bien y te entrega un reporte. Lo que marques como **protegido** nunca se toca.

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![boto3](https://img.shields.io/badge/boto3-AWS%20SDK-FF9900?logo=amazonaws&logoColor=white)
[![tests](https://github.com/AndreLau11/aws-patch-orchestrator/actions/workflows/tests.yml/badge.svg)](https://github.com/AndreLau11/aws-patch-orchestrator/actions/workflows/tests.yml)
![dry-run por defecto](https://img.shields.io/badge/dry--run-por%20defecto-2ea44f)
![Tests](https://img.shields.io/badge/tests-143%20offline-success)

[Qué hace](#-qué-hace-en-30-segundos) · [Salvaguardas](#-salvaguardas) · [Ejemplo](#-así-se-ve-la-salida) · [Inicio rápido](#-inicio-rápido) · [Configuración](#%EF%B8%8F-configuración) · [Cómo funciona](#-cómo-funciona) · [Permisos](#-permisos-iam-mínimos) · [FAQ](#-faq)

</div>

---

> 🇬🇧 **TL;DR (English):** A safe EC2 patch orchestrator driven by SSM. Pipeline: **pre-checks** (running, SSM Online, platform, free disk, AWS Backup plan membership) → **AMI backup** (tagged with retention) → **batched** `AWS-RunPatchBaseline` with a configurable error threshold that halts the rollout → **verification** (command result, patch compliance, instance running, SSM Online) → **Markdown + JSON report** with exit codes (0 ok, 1 failures, 2 skipped, 3 invalid config) → **cleanup** of old backup AMIs and their snapshots, restricted to what the tool itself created. **Everything is a dry-run unless you pass `--apply`**: a guarded client blocks every write in dry-run mode, and even with `--apply` only a closed list of five write operations is allowed. Instances tagged `Patch:Protected=true` (or matching your name/ID/ASG patterns) are never touched. Python 3.10+, boto3, 143 tests running offline with `moto` and botocore-level fakes.

## 🧭 Qué hace, en 30 segundos

Imagina el parchado mensual de tus servidores: hay que elegir cuáles, asegurarse de que se pueden tocar, hacer una copia por si algo sale mal, instalar, esperar, comprobar y dejar constancia. Este programa hace esa rutina por ti, en orden y sin saltarse pasos:

1. **Elige los servidores** por etiqueta, por ID o por grupo de Auto Scaling (lo que pongas en `config.yaml`).
2. **Aparta los protegidos**. Si un servidor lleva la etiqueta `Patch:Protected=true` (o su nombre, ID o grupo coincide con tus patrones), queda fuera aunque también cumpla los criterios de selección.
3. **Revisa cada servidor antes de tocarlo**:
   - 🟢 ¿Está encendido?
   - 📡 ¿El agente de SSM responde (`Online`)?
   - 💾 ¿Tiene espacio en disco suficiente?
   - 🛟 ¿Pertenece a un plan de AWS Backup?
   Si falla algo, **no se parcha** y el reporte dice por qué.
4. **Saca una copia de seguridad (AMI)** con etiquetas de retención y espera a que esté lista. Sin copia, no hay parche.
5. **Parcha por lotes** (por ejemplo, de 5 en 5) con `AWS-RunPatchBaseline`. Si los fallos acumulados **superan** tu umbral, **se detiene** y los lotes que faltan ni siquiera empiezan.
6. **Verifica**: el comando terminó bien, la instancia sigue encendida, SSM vuelve a `Online` y ya no faltan parches.
7. **Te entrega un reporte** en Markdown (listo para Obsidian) y JSON, más un código de salida para automatizarlo.
8. **Limpia** después las copias viejas: solo las que creó esta herramienta, más antiguas que N días, y sus snapshots.

Todo lo anterior, **sin `--apply`, es un simulacro**: lee lo necesario y te muestra qué haría, pero no escribe nada en AWS.

## 😩 → 😌 Antes y después

| Sin esta herramienta | Con `aws-patch-orchestrator` |
|---|---|
| Se parcha "a ojo", servidor por servidor, desde la consola. | Un solo comando; el mismo orden y los mismos criterios cada mes. |
| Alguien se olvida de la copia de seguridad, o la hizo hace semanas. | No hay AMI disponible → no hay parche. Queda registrada con su retención. |
| Un servidor crítico entra en la ventana por error. | La lista de protegidos se evalúa siempre, incluso si lo pides por ID. |
| Un parche malo se despliega a toda la flota antes de notarlo. | Lotes pequeños y un umbral de errores que frena el despliegue. |
| "¿Quedó bien?" se contesta con un vistazo al servidor. | Verificación automática y reporte por instancia. |
| Las copias viejas se acumulan y cuestan dinero. | Limpieza por antigüedad, solo de lo que la herramienta creó. |

> [!WARNING]
> ### ⚠️ Esta herramienta SÍ modifica AWS, pero solo si se lo pides con `--apply`
> Con `run --apply` **crea AMIs, instala parches (y puede reiniciar servidores según `reboot_option`)**; con `cleanup --apply` **da de baja AMIs y borra snapshots**. Sin `--apply` es un simulacro: `plan`, `run` y `cleanup` solo leen. Empieza siempre con `plan`, revisa el reporte y prueba primero en un entorno de staging.

## 🛡️ Salvaguardas

| # | Salvaguarda | Cómo se garantiza |
|---|---|---|
| 1 | **Simulacro por defecto** | Sin `--apply`, un cliente envuelto (`GuardedClient`) lanza `WriteBlocked` ante cualquier escritura. Hay tests que lo prueban con cada operación de escritura. |
| 2 | **Lista cerrada de escrituras** | Aun con `--apply` solo se permiten `ec2:CreateImage`, `ec2:CreateTags`, `ec2:DeregisterImage`, `ec2:DeleteSnapshot` y `ssm:SendCommand`. Terminar, detener o reiniciar instancias **no está en la lista**: el cliente lo rechaza. |
| 3 | **Protegidas intocables** | Etiqueta configurable (`Patch:Protected=true`) y patrones por nombre, ID y ASG. Se evalúan siempre, aunque la instancia coincida con la selección o se pida por ID. |
| 4 | **Nunca selecciona "todo"** | Una configuración sin `tags`, `instance_ids` ni `asg_names` es inválida (código 3). |
| 5 | **Revisión previa** | Encendida, SSM `Online`, plataforma conocida, espacio en disco y plan de AWS Backup. Un fallo omite la instancia con su motivo. |
| 6 | **Sin copia no hay parche** | Si `create_image` falla o la AMI no queda `available` a tiempo, la instancia no se parcha. |
| 7 | **Lotes y freno de emergencia** | Tamaño de lote y máximo de errores configurables; al superar el umbral se detiene y el resto queda `no iniciada`. |
| 8 | **Verificación real** | Estado del comando, `PatchState` (posterior a la corrida), instancia `running` y SSM `Online` con espera tras reinicios. |
| 9 | **Scripts de medición de solo lectura** | El comando SSM que mide el disco pasa un validador que rechaza `rm`, `>`, `yum install`, `Remove-Item`, etc. |
| 10 | **Limpieza acotada** | Solo AMIs con la etiqueta propia, `available`, más viejas que N días, no usadas por instancias ni plantillas de lanzamiento, y se conserva la más reciente de cada instancia. Ante la duda, no borra. |
| 11 | **Snapshots propios** | Antes de dar de baja una AMI se comprueba que *todos* sus snapshots lleven la etiqueta de la herramienta; si no, no se toca nada. |
| 12 | **Pruebas sin red** | Los tests corren con `--disable-socket`, sin credenciales reales (limpian `AWS_PROFILE` y apuntan a archivos de configuración inexistentes). |

## 📸 Así se ve la salida

<details open>
<summary><b>Reporte de ejemplo</b> (simulacro, datos inventados)</summary>

```markdown
# Reporte de parches (plan) - 2026-12-21 09:00 UTC

**Modo: SIMULACRO (dry-run).** No se ejecuto ninguna escritura en AWS.

Resultado: **2** - hay instancias omitidas · 1 entorno(s)

## 🟡 prod

region `us-east-1` · lote de 3 · maximo de errores 1 · reinicio `RebootIfNeeded` · proteccion `Patch:Protected=true`

| Estado | Cantidad |
|---|---:|
| 🔵 se parcharian | 4 |
| 🟡 omitidas | 1 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-0a11…` | billing-api-01 | linux | - | 🛡️ protegida | nombre coincide con el patron 'billing-*' |
| `i-0a12…` | db-primary-01 | linux | - | 🛡️ protegida | etiqueta Patch:Protected=true |
| `i-0a13…` | legacy-01 | linux | - | 🟡 omitida | ssm_online: no esta registrada en SSM |
| `i-0a14…` | web-01 | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-web-01-…' -> AWS-RunPatchBaseline Install |
| `i-0a15…` | web-02 | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-web-02-…' -> AWS-RunPatchBaseline Install |
| `i-0a16…` | web-03 | windows | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-web-03-…' -> AWS-RunPatchBaseline Install |
| `i-0a17…` | worker-asg | linux | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-worker-asg-…' -> AWS-RunPatchBaseline Install |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.
```

</details>

**Cómo leerlo:**

- **Resultado `2`** significa "sin fallos, pero hay instancias omitidas". Mira la columna *Detalle* de las 🟡: ahí está el motivo exacto.
- Las 🛡️ **protegidas** no cuentan como omitidas ni como fallo: son una decisión tuya y se listan para que quede constancia de que se respetaron.
- Cada 🔵 dice **en qué lote iría**, **qué AMI crearía** y **qué haría**: es exactamente lo que ocurrirá con `--apply`.
- La última línea es la **auditoría**: cuántas escrituras se hicieron y cuántas bloqueó el guardia. En un simulacro, ambas deben ser 0.

La salida completa de la demo (plan, `run --apply` simulado, verify y cleanup, con fallos y omisiones incluidos) está en [`examples/sample-report.md`](examples/sample-report.md). Con `--format json` obtienes lo mismo para integrarlo con otras herramientas.

## 🚀 Inicio rápido

```bash
git clone https://github.com/AndreLau11/aws-patch-orchestrator.git
cd aws-patch-orchestrator
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# ¿Quieres verlo funcionar sin cuenta de AWS? Demo con datos simulados:
python examples/demo_moto.py         # genera examples/sample-report.md

# Con tus cuentas:
cp config.example.yaml config.yaml   # ajusta perfiles, objetivos y umbrales
aws sso login --profile example-prod

python -m aws_patch_orchestrator plan    --config config.yaml --env prod           # 1) qué haría (solo lectura)
python -m aws_patch_orchestrator run     --config config.yaml --env prod           # igual que plan: simulacro
python -m aws_patch_orchestrator run     --config config.yaml --env prod --apply   # 2) parcha de verdad
python -m aws_patch_orchestrator verify  --config config.yaml --env prod           # 3) vuelve a comprobar (solo lectura)
python -m aws_patch_orchestrator cleanup --config config.yaml --env prod           # 4) qué copias viejas borraría
python -m aws_patch_orchestrator cleanup --config config.yaml --env prod --apply   #    y borrarlas
```

Opciones útiles: `--format json`, `--out carpeta` (guarda `.md` y `.json`), `--no-files`, `--env` repetible. `--apply` solo se acepta en `run` y `cleanup`; en `plan` o `verify` devuelve el código 3.

**Código de salida**, para cron, el Programador de tareas o un pipeline:

| Código | Significado |
|:---:|---|
| `0` | Todo bien. |
| `1` | Hubo fallos (respaldo, parche o verificación), un despliegue detenido por el umbral, o un error de AWS. |
| `2` | Sin fallos, pero alguna instancia se omitió en la revisión previa. |
| `3` | Configuración inválida (o `--apply` en un comando de solo lectura). |

## ⚙️ Configuración

`config.example.yaml` viene comentado línea por línea. Lo esencial:

```yaml
defaults:                         # vale para todos los entornos
  protection:
    tag_key: "Patch:Protected"    # etiqueta que protege a una instancia
    tag_value: "true"
    name_patterns: ["billing-*"]  # además, por nombre, ID o ASG
    asg_patterns: ["payments-*"]
  precheck: { min_free_gb_linux: 2, min_free_gb_windows: 10, require_backup_plan: true }
  backup:   { no_reboot: true, retention_days: 7 }
  patching: { batch_size: 5, max_errors: 1, reboot_option: RebootIfNeeded }
  cleanup:  { older_than_days: 30, keep_latest_per_instance: 1 }

environments:
  prod:
    profile: example-prod         # perfil de ~/.aws/config (opcional)
    region: us-east-1
    targets:
      tags: { "Patch:Group": monthly }
    patching: { batch_size: 3 }
  staging:
    profile: example-staging
    targets:
      asg_names: [worker-asg]
    patching: { reboot_option: NoReboot }
```

Las opciones se resuelven en capas (valores de fábrica → `defaults:` → entorno) y **cualquier clave desconocida se rechaza**, así un error de tipeo no pasa en silencio. `max_errors` significa "se detiene cuando los fallos acumulados **superan** este número" (con `0`, al primer fallo).

## 🔍 Cómo funciona

```mermaid
flowchart LR
    CFG[config.yaml] --> SEL[1. selección<br/>etiquetas · IDs · ASG]
    SEL --> PROT{¿protegida?<br/>etiqueta o patrón}
    PROT -- sí --> OUTP[🛡️ se lista y no se toca]
    PROT -- no --> PRE[2. revisión previa<br/>running · SSM · disco · AWS Backup]
    PRE -- falla --> OMIT[🟡 omitida con motivo]
    PRE -- ok --> DRY{¿--apply?}
    DRY -- no --> SIM[🔵 simulacro:<br/>muestra qué haría]
    DRY -- sí --> LOT[3. lote N]
    LOT --> AMI[respaldo AMI<br/>espera available]
    AMI -- falla --> FAIL[🔴 no se parcha]
    AMI -- ok --> PATCH[AWS-RunPatchBaseline<br/>Install]
    PATCH --> VER[4. verificación<br/>comando · PatchState · running · SSM]
    VER --> THR{¿fallos acumulados<br/>> max_errors?}
    THR -- sí --> STOP[⛔ se detiene:<br/>lotes restantes no inician]
    THR -- no --> LOT
    VER --> REP[5. reporte md + json<br/>código 0 / 1 / 2]
    SIM --> REP
    OMIT --> REP
    STOP --> REP
    REP -.más tarde.-> CLN[6. cleanup<br/>AMIs propias y viejas]
```

<details>
<summary><b>Estructura del código</b></summary>

```
aws_patch_orchestrator/
  cli.py            # argumentos y código de salida
  config.py         # YAML en capas, validación estricta
  guard.py          # GuardedClient: simulacro y lista cerrada de escrituras
  context.py        # clientes envueltos + reloj inyectable
  targets.py        # selección por etiquetas/IDs/ASG y protegidas
  precheck.py       # running, SSM, plataforma, AWS Backup, disco
  backup.py         # AMI previa con etiquetas de retención
  patching.py       # lotes con AWS-RunPatchBaseline
  verify.py         # comando, PatchState, running, SSM Online
  cleanup.py        # retiro de AMIs propias y sus snapshots
  orchestrator.py   # el flujo completo por entorno
  report.py         # Markdown (Obsidian) y JSON
  simulation.py     # SSM y AWS Backup simulados para tests y demo
tests/              # pytest + moto (+ Stubber y fakes de botocore donde moto no modela la API)
examples/           # demo_moto.py y sample-report.md
```
</details>

## 🔒 Permisos IAM mínimos

Separa lo que lee de lo que escribe: puedes dar solo la parte de **lectura** a quien ejecute `plan` y `verify`, y la de **escritura** únicamente al rol que corre con `--apply`.

**Lectura** (`plan`, `verify`, y la parte de lectura de `run`/`cleanup`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "PatchOrchestratorRead",
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ec2:DescribeImages",
        "ec2:DescribeSnapshots",
        "ec2:DescribeLaunchTemplates",
        "ec2:DescribeLaunchTemplateVersions",
        "autoscaling:DescribeAutoScalingGroups",
        "autoscaling:DescribeLaunchConfigurations",
        "ssm:DescribeInstanceInformation",
        "ssm:DescribeInstancePatchStates",
        "ssm:GetCommandInvocation",
        "backup:ListBackupPlans",
        "backup:ListBackupSelections",
        "backup:GetBackupSelection"
      ],
      "Resource": "*"
    }
  ]
}
```

**Escritura** (solo con `--apply`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "BackupAmiAndCleanup",
      "Effect": "Allow",
      "Action": [
        "ec2:CreateImage",
        "ec2:CreateTags",
        "ec2:DeregisterImage",
        "ec2:DeleteSnapshot"
      ],
      "Resource": "*"
    },
    {
      "Sid": "RunPatchCommands",
      "Effect": "Allow",
      "Action": "ssm:SendCommand",
      "Resource": [
        "arn:*:ssm:*::document/AWS-RunPatchBaseline",
        "arn:*:ssm:*::document/AWS-RunShellScript",
        "arn:*:ssm:*::document/AWS-RunPowerShellScript",
        "arn:*:ec2:*:*:instance/*"
      ]
    }
  ]
}
```

Afina los `Resource` y añade condiciones (por ejemplo, `ec2:ResourceTag/Patch:Group`) para limitar el alcance a tu flota. Tu cuenta puede exigir permisos adicionales para crear AMIs (por ejemplo, sobre snapshots); si falta alguno, la instancia aparece como fallo de respaldo y **no se parcha**.

## 🧩 Decisiones de diseño

| Decisión | Por qué |
|---|---|
| **Simulacro por defecto, y con doble candado** | Un cliente envuelto bloquea las escrituras sin `--apply`, y con `--apply` solo deja pasar una lista cerrada de cinco operaciones. Olvidar un flag nunca debería costar un servidor. |
| **El plan es el mismo código que la corrida** | `plan` y `run` sin `--apply` comparten selección y revisión previa; lo que ves es lo que se ejecutará, no una aproximación. |
| **"Sin respaldo, sin parche"** | Un parche sin vuelta atrás es una apuesta. Si la AMI no está `available` a tiempo, esa instancia no se toca. |
| **Lotes pequeños y umbral acumulado** | Un parche defectuoso se nota en el primer lote y no llega a toda la flota. El umbral cuenta fallos acumulados entre lotes. |
| **Protección independiente de la selección** | Se evalúa sobre cada instancia al final, venga de una etiqueta, de un ID explícito o de un ASG, para que no exista un camino que la salte. |
| **Verificar con evidencia posterior a la corrida** | El `PatchState` debe ser más reciente que el inicio de la corrida; un estado viejo "limpio" no cuenta. |
| **Disco medido con un comando SSM de solo lectura** | Es la forma portable de saber el espacio libre; por eso en simulacro se **salta y se marca** (enviar un comando cuenta como escritura para el guardia) y se mide al correr con `--apply`. |
| **Limpieza conservadora** | Etiqueta propia, antigüedad, no en uso y la más reciente por instancia. Ante cualquier duda (una lectura falla, un snapshot no es propio) no borra y lo dice. |
| **Reloj inyectable** | Las esperas con timeout (AMI, SSM, reinicios) se prueban en milisegundos con un reloj falso, sin `sleep` real. |
| **Pruebas 100 % offline** | `moto` simula EC2 y Auto Scaling; SSM y AWS Backup, que moto no modela por completo, se simulan sobre botocore con el mismo mecanismo que `Stubber` y se validan los parámetros contra el modelo oficial de la API. |

## ❓ FAQ

<details>
<summary><b>¿Puede modificar algo en mi cuenta sin que yo lo pida?</b></summary>

No. Sin `--apply` no ejecuta ninguna escritura, y con `--apply` solo las cinco operaciones de la lista cerrada. No termina, detiene ni reinicia instancias por la API de EC2; un reinicio solo ocurre si el propio documento de parches lo hace según `reboot_option`.
</details>

<details>
<summary><b>¿Por qué en el simulacro el disco aparece como "saltado"?</b></summary>

Medir el disco requiere enviar un comando SSM (de solo lectura), y el guardia trata cualquier `send_command` como escritura. Para no relajar la regla, en simulacro ese chequeo se salta y se marca claramente; con `--apply` se mide antes de respaldar y parchar.
</details>

<details>
<summary><b>¿Qué pasa si un servidor se reinicia durante el parche?</b></summary>

La verificación espera (hasta `verify.wait_online_seconds`) a que SSM vuelva a `Online` antes de dar la instancia por buena. Si no vuelve, queda como fallo y cuenta para el umbral.
</details>

<details>
<summary><b>¿Cómo sabe si una instancia está en un plan de AWS Backup?</b></summary>

Lee los planes y sus selecciones y evalúa recursos (ARN o comodín), exclusiones y etiquetas. Es una aproximación de lectura: confirma la cobertura, no sustituye a AWS Backup. Si no la necesitas, pon `require_backup_plan: false`.
</details>

<details>
<summary><b>¿Qué AMIs borra la limpieza?</b></summary>

Solo las que llevan la etiqueta de la herramienta (`ManagedBy=aws-patch-orchestrator` por defecto), están `available`, tienen más de `older_than_days`, no las usa ninguna instancia ni plantilla de lanzamiento y no son la más reciente de su instancia. Las AMIs manuales ajenas ni siquiera aparecen en el reporte.
</details>

<details>
<summary><b>¿Y si tengo una sola cuenta, sin perfiles con nombre?</b></summary>

Omite `profile` y se usa la cadena de credenciales por defecto de boto3 (variables de entorno, rol de instancia, etc.).
</details>

<details>
<summary><b>¿Cómo lo programo para que corra solo?</b></summary>

Con cron, el Programador de tareas o un pipeline: `plan` de forma recurrente es seguro; `run --apply` conviene lanzarlo solo en tu ventana de mantenimiento. El código de salida distingue fallos (1) de omitidas (2).
</details>

<details>
<summary><b>¿Cómo corro los tests?</b></summary>

`pip install -e ".[dev]"` y luego `pytest`. No hace falta ninguna credencial real: son 143 pruebas que corren sin conexión y sin tocar tus perfiles.
</details>

## 📈 En uso real

Nació para parchar cada mes servidores Windows y Linux de varias cuentas AWS sin tocar los que están protegidos. Esta versión es una reescritura genérica y abierta de ese flujo: las mismas salvaguardas, sin nada específico de ninguna organización.

---

<div align="center">

Hecho por **Hector Lau** · automatización de infraestructura en la nube con Python

</div>
