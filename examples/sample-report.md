# Reporte de ejemplo (demo con datos simulados)

Generado por `python examples/demo_moto.py`. EC2 y Auto Scaling los simula `moto`; SSM y AWS Backup se simulan a nivel de botocore. **No hubo ninguna llamada a una cuenta de AWS real.** Las cuentas, nombres e IDs son inventados.

| Paso | Codigo de salida |
|---|---:|
| 1. `plan` (simulacro, no escribe nada) | 2 |
| 2. `run --apply` (contra el mundo simulado) | 1 |
| 3. `verify` (solo lectura, sobre lo que dejo el run) | 1 |
| 4. `cleanup` (simulacro: lista que borraria) | 0 |


---

## 1. `plan` (simulacro, no escribe nada)


**Modo: SIMULACRO (dry-run).** No se ejecuto ninguna escritura en AWS.

Resultado: **2** - hay instancias omitidas · 1 entorno(s)

### 🟡 prod

region `us-east-1` · corrida `20261221T211027Z` · lote de 3 · maximo de errores 1 · reinicio `RebootIfNeeded` · proteccion `Patch:Protected=true`

| Estado | Cantidad |
|---|---:|
| 🔵 se parcharian | 6 |
| 🟡 omitidas | 2 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-9ff1665ad7d0354e6` | billing-api-01 | linux | - | 🛡️ protegida | protegida: nombre coincide con el patron 'billing-*' |
| `i-15dd0d4de37aae14b` | db-primary-01 | linux | - | 🛡️ protegida | protegida: etiqueta Patch:Protected=true |
| `i-baa7ba8afa2510ebf` | legacy-01 | linux | - | 🟡 omitida | ssm_online: no esta registrada en SSM (sin agente o sin rol) |
| `i-1495a179e8aab199a` | web-05 | linux | - | 🟡 omitida | running: estado stopped: solo se parchan instancias encendidas |
| `i-8a8cfc5176befef9b` | web-01 | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-web-01-20261221T211027Z-efef9b' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-8e6d8b4fc5529092b` | worker-asg | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-worker-asg-20261221T211027Z-29092b' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-e4513f10d2483f6e1` | worker-asg | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-worker-asg-20261221T211027Z-83f6e1' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-692ace578250a7868` | web-02 | linux | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-web-02-20261221T211027Z-0a7868' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-07ea0f9a47a6f8eb2` | web-03 | linux | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-web-03-20261221T211027Z-6f8eb2' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-09d9e8f0e28de04aa` | web-04 | windows | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-web-04-20261221T211027Z-de04aa' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |

#### Lotes

| Lote | Instancias | Fallos | Acumulado | Nota |
|---:|---:|---:|---:|---|
| 1 | 3 | 0 | 0 | simulacro: no se ejecuta |
| 2 | 3 | 0 | 0 | simulacro: no se ejecuta |

#### Revision previa

| Instancia | running | SSM | plataforma | plan de backup | disco |
|---|---|---|---|---|---|
| `i-baa7ba8afa2510ebf` | ✅ estado running | ❌ no esta registrada en SSM (sin agente o sin rol) | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-8a8cfc5176befef9b` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-692ace578250a7868` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-07ea0f9a47a6f8eb2` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-09d9e8f0e28de04aa` | ✅ estado running | ✅ PingStatus=Online | ✅ windows | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-1495a179e8aab199a` | ❌ estado stopped: solo se parchan instancias encendidas | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-8e6d8b4fc5529092b` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-e4513f10d2483f6e1` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |

#### Respaldos AMI

| Instancia | AMI | Nombre |
|---|---|---|
| `i-8e6d8b4fc5529092b` | (se crearia) | apo-prepatch-worker-asg-20261221T211027Z-29092b |
| `i-e4513f10d2483f6e1` | (se crearia) | apo-prepatch-worker-asg-20261221T211027Z-83f6e1 |
| `i-8a8cfc5176befef9b` | (se crearia) | apo-prepatch-web-01-20261221T211027Z-efef9b |
| `i-692ace578250a7868` | (se crearia) | apo-prepatch-web-02-20261221T211027Z-0a7868 |
| `i-07ea0f9a47a6f8eb2` | (se crearia) | apo-prepatch-web-03-20261221T211027Z-6f8eb2 |
| `i-09d9e8f0e28de04aa` | (se crearia) | apo-prepatch-web-04-20261221T211027Z-de04aa |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.


---

## 2. `run --apply` (contra el mundo simulado)


**Modo: APPLY.** Se ejecutaron operaciones de escritura (ver auditoria).

Resultado: **1** - hay fallos · 1 entorno(s)

### 🔴 prod

region `us-east-1` · corrida `20261221T211027Z` · lote de 3 · maximo de errores 1 · reinicio `RebootIfNeeded` · proteccion `Patch:Protected=true`

| Estado | Cantidad |
|---|---:|
| 🟢 parchadas | 4 |
| 🟡 omitidas | 3 |
| 🔴 con fallo | 1 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-9ff1665ad7d0354e6` | billing-api-01 | linux | - | 🛡️ protegida | protegida: nombre coincide con el patron 'billing-*' |
| `i-15dd0d4de37aae14b` | db-primary-01 | linux | - | 🛡️ protegida | protegida: etiqueta Patch:Protected=true |
| `i-baa7ba8afa2510ebf` | legacy-01 | linux | - | 🟡 omitida | ssm_online: no esta registrada en SSM (sin agente o sin rol) |
| `i-09d9e8f0e28de04aa` | web-04 | windows | - | 🟡 omitida | disk: 6 GB libres, minimo 10 GB |
| `i-1495a179e8aab199a` | web-05 | linux | - | 🟡 omitida | running: estado stopped: solo se parchan instancias encendidas |
| `i-8a8cfc5176befef9b` | web-01 | linux | 1 | 🟢 parchada | parchada y verificada |
| `i-8e6d8b4fc5529092b` | worker-asg | linux | 1 | 🔴 FALLO | command: AWS-RunPatchBaseline: Failed; patch_state: sin PatchState registrado |
| `i-e4513f10d2483f6e1` | worker-asg | linux | 1 | 🟢 parchada | parchada y verificada |
| `i-692ace578250a7868` | web-02 | linux | 2 | 🟢 parchada | parchada y verificada |
| `i-07ea0f9a47a6f8eb2` | web-03 | linux | 2 | 🟢 parchada | parchada y verificada |

#### Lotes

| Lote | Instancias | Fallos | Acumulado | Nota |
|---:|---:|---:|---:|---|
| 1 | 3 | 1 | 1 |  |
| 2 | 2 | 0 | 1 |  |

#### Revision previa

| Instancia | running | SSM | plataforma | plan de backup | disco |
|---|---|---|---|---|---|
| `i-baa7ba8afa2510ebf` | ✅ estado running | ❌ no esta registrada en SSM (sin agente o sin rol) | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ no se mide: la instancia ya fallo otro chequeo |
| `i-8a8cfc5176befef9b` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-692ace578250a7868` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-07ea0f9a47a6f8eb2` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-09d9e8f0e28de04aa` | ✅ estado running | ✅ PingStatus=Online | ✅ windows | ✅ cubierta por daily-backup/daily-backup-seleccion | ❌ 6 GB libres, minimo 10 GB |
| `i-1495a179e8aab199a` | ❌ estado stopped: solo se parchan instancias encendidas | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ no se mide: la instancia ya fallo otro chequeo |
| `i-8e6d8b4fc5529092b` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-e4513f10d2483f6e1` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ✅ 40 GB libres (minimo 2) |

#### Respaldos AMI

| Instancia | AMI | Nombre |
|---|---|---|
| `i-8e6d8b4fc5529092b` | `ami-a9113665ddf8b1fbe` | apo-prepatch-worker-asg-20261221T211027Z-29092b |
| `i-e4513f10d2483f6e1` | `ami-e07e233c6de20d382` | apo-prepatch-worker-asg-20261221T211027Z-83f6e1 |
| `i-8a8cfc5176befef9b` | `ami-ee75d1bab36f65173` | apo-prepatch-web-01-20261221T211027Z-efef9b |
| `i-692ace578250a7868` | `ami-3ab11f3973d9d8415` | apo-prepatch-web-02-20261221T211027Z-0a7868 |
| `i-07ea0f9a47a6f8eb2` | `ami-f102e611314539ba6` | apo-prepatch-web-03-20261221T211027Z-6f8eb2 |

#### Verificacion

| Instancia | Comando | running | SSM | PatchState |
|---|---|---|---|---|
| `i-8e6d8b4fc5529092b` | ❌ AWS-RunPatchBaseline: Failed | ✅ estado running | ✅ PingStatus=Online | ❌ sin PatchState registrado |
| `i-e4513f10d2483f6e1` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-8a8cfc5176befef9b` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-692ace578250a7868` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-07ea0f9a47a6f8eb2` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |

> Auditoria de operaciones de escritura: 14 ejecutada(s), 0 bloqueada(s) por el guardia.


---

## 3. `verify` (solo lectura, sobre lo que dejo el run)


**Modo: solo lectura.** `verify` nunca escribe en AWS.

Resultado: **1** - hay fallos · 1 entorno(s)

### 🔴 prod

region `us-east-1` · corrida `20261221T211107Z`

| Estado | Cantidad |
|---|---:|
| 🟢 verificadas | 4 |
| 🔴 con fallo | 1 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-9ff1665ad7d0354e6` | billing-api-01 | linux | - | 🛡️ protegida | protegida: nombre coincide con el patron 'billing-*' |
| `i-15dd0d4de37aae14b` | db-primary-01 | linux | - | 🛡️ protegida | protegida: etiqueta Patch:Protected=true |
| `i-8a8cfc5176befef9b` | web-01 | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-692ace578250a7868` | web-02 | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-07ea0f9a47a6f8eb2` | web-03 | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-8e6d8b4fc5529092b` | worker-asg | linux | - | 🔴 FALLO | patch_state: sin PatchState registrado |
| `i-e4513f10d2483f6e1` | worker-asg | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |

#### Verificacion

| Instancia | Comando | running | SSM | PatchState |
|---|---|---|---|---|
| `i-8e6d8b4fc5529092b` | - | ✅ estado running | ✅ PingStatus=Online | ❌ sin PatchState registrado |
| `i-e4513f10d2483f6e1` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-8a8cfc5176befef9b` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-692ace578250a7868` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-07ea0f9a47a6f8eb2` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.


---

## 4. `cleanup` (simulacro: lista que borraria)


**Modo: SIMULACRO (dry-run).** No se ejecuto ninguna escritura en AWS.

Resultado: **0** - todo bien · 1 entorno(s)

### 🟢 prod

region `us-east-1` · corrida `20261222T211107Z` · AMIs de mas de 30 dias · se conservan 1 por instancia

#### Limpieza de AMIs de respaldo

| AMI | Nombre | Creada | Dias | Instancia origen | Accion | Motivo |
|---|---|---|---:|---|---|---|
| `ami-b1f86b1ac818904e7` | apo-prepatch-web-01-old-a | 2026-10-07 21:11 | 76 | `i-8a8cfc5176befef9b` | 🗑️ se borraria | creada por la herramienta, 76 dias (limite 30) |
| `ami-748bc97aaa99bb4d9` | apo-prepatch-web-01-old-b | 2026-11-11 21:11 | 41 | `i-8a8cfc5176befef9b` | 🗑️ se borraria | creada por la herramienta, 41 dias (limite 30) |
| `ami-a9113665ddf8b1fbe` | apo-prepatch-worker-asg-20261221T211027Z-29092b | 2026-12-21 21:10 | 1 | `i-8e6d8b4fc5529092b` | conservada | solo 1 dias (limite 30) |
| `ami-e07e233c6de20d382` | apo-prepatch-worker-asg-20261221T211027Z-83f6e1 | 2026-12-21 21:10 | 1 | `i-e4513f10d2483f6e1` | conservada | solo 1 dias (limite 30) |
| `ami-ee75d1bab36f65173` | apo-prepatch-web-01-20261221T211027Z-efef9b | 2026-12-21 21:10 | 1 | `i-8a8cfc5176befef9b` | conservada | solo 1 dias (limite 30) |
| `ami-3ab11f3973d9d8415` | apo-prepatch-web-02-20261221T211027Z-0a7868 | 2026-12-21 21:10 | 1 | `i-692ace578250a7868` | conservada | solo 1 dias (limite 30) |
| `ami-f102e611314539ba6` | apo-prepatch-web-03-20261221T211027Z-6f8eb2 | 2026-12-21 21:10 | 1 | `i-07ea0f9a47a6f8eb2` | conservada | solo 1 dias (limite 30) |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.
