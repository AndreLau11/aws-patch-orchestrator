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

region `us-east-1` · corrida `20261221T212025Z` · lote de 3 · maximo de errores 1 · reinicio `RebootIfNeeded` · proteccion `Patch:Protected=true`

| Estado | Cantidad |
|---|---:|
| 🔵 se parcharian | 6 |
| 🟡 omitidas | 2 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-4454db389414f8e0f` | billing-api-01 | linux | - | 🛡️ protegida | protegida: nombre coincide con el patron 'billing-*' |
| `i-dc60881180ff8693c` | db-primary-01 | linux | - | 🛡️ protegida | protegida: etiqueta Patch:Protected=true |
| `i-84b11596ce3154325` | legacy-01 | linux | - | 🟡 omitida | ssm_online: no esta registrada en SSM (sin agente o sin rol) |
| `i-3cc375acf7c157bf2` | web-05 | linux | - | 🟡 omitida | running: estado stopped: solo se parchan instancias encendidas |
| `i-ba1407eab41d893c9` | web-01 | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-web-01-20261221T212025Z-d893c9' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-6a54bf7d64b2653c2` | worker-asg | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-worker-asg-20261221T212025Z-2653c2' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-82b59cf1fd60680c1` | worker-asg | linux | 1 | 🔵 se parcharia | lote 1: AMI 'apo-prepatch-worker-asg-20261221T212025Z-0680c1' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-862b3c48094d8c532` | web-02 | linux | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-web-02-20261221T212025Z-d8c532' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-6c7cb35f3aa9ef595` | web-03 | linux | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-web-03-20261221T212025Z-9ef595' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |
| `i-d2e199df70f41ab6a` | web-04 | windows | 2 | 🔵 se parcharia | lote 2: AMI 'apo-prepatch-web-04-20261221T212025Z-41ab6a' (NoReboot=True) -> AWS-RunPatchBaseline Install, reinicia si hace falta |

#### Lotes

| Lote | Instancias | Fallos | Acumulado | Nota |
|---:|---:|---:|---:|---|
| 1 | 3 | 0 | 0 | simulacro: no se ejecuta |
| 2 | 3 | 0 | 0 | simulacro: no se ejecuta |

#### Revision previa

| Instancia | running | SSM | plataforma | plan de backup | disco |
|---|---|---|---|---|---|
| `i-84b11596ce3154325` | ✅ estado running | ❌ no esta registrada en SSM (sin agente o sin rol) | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-ba1407eab41d893c9` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-862b3c48094d8c532` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-6c7cb35f3aa9ef595` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-d2e199df70f41ab6a` | ✅ estado running | ✅ PingStatus=Online | ✅ windows | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-3cc375acf7c157bf2` | ❌ estado stopped: solo se parchan instancias encendidas | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-6a54bf7d64b2653c2` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |
| `i-82b59cf1fd60680c1` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ⏭️ saltado en simulacro (se mide por SSM al correr con --apply) |

#### Respaldos AMI

| Instancia | AMI | Nombre |
|---|---|---|
| `i-6a54bf7d64b2653c2` | (se crearia) | apo-prepatch-worker-asg-20261221T212025Z-2653c2 |
| `i-82b59cf1fd60680c1` | (se crearia) | apo-prepatch-worker-asg-20261221T212025Z-0680c1 |
| `i-ba1407eab41d893c9` | (se crearia) | apo-prepatch-web-01-20261221T212025Z-d893c9 |
| `i-862b3c48094d8c532` | (se crearia) | apo-prepatch-web-02-20261221T212025Z-d8c532 |
| `i-6c7cb35f3aa9ef595` | (se crearia) | apo-prepatch-web-03-20261221T212025Z-9ef595 |
| `i-d2e199df70f41ab6a` | (se crearia) | apo-prepatch-web-04-20261221T212025Z-41ab6a |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.


---

## 2. `run --apply` (contra el mundo simulado)


**Modo: APPLY.** Se ejecutaron operaciones de escritura (ver auditoria).

Resultado: **1** - hay fallos · 1 entorno(s)

### 🔴 prod

region `us-east-1` · corrida `20261221T212025Z` · lote de 3 · maximo de errores 1 · reinicio `RebootIfNeeded` · proteccion `Patch:Protected=true`

| Estado | Cantidad |
|---|---:|
| 🟢 parchadas | 4 |
| 🟡 omitidas | 3 |
| 🔴 con fallo | 1 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-4454db389414f8e0f` | billing-api-01 | linux | - | 🛡️ protegida | protegida: nombre coincide con el patron 'billing-*' |
| `i-dc60881180ff8693c` | db-primary-01 | linux | - | 🛡️ protegida | protegida: etiqueta Patch:Protected=true |
| `i-84b11596ce3154325` | legacy-01 | linux | - | 🟡 omitida | ssm_online: no esta registrada en SSM (sin agente o sin rol) |
| `i-d2e199df70f41ab6a` | web-04 | windows | - | 🟡 omitida | disk: 6 GB libres, minimo 10 GB |
| `i-3cc375acf7c157bf2` | web-05 | linux | - | 🟡 omitida | running: estado stopped: solo se parchan instancias encendidas |
| `i-ba1407eab41d893c9` | web-01 | linux | 1 | 🟢 parchada | parchada y verificada |
| `i-6a54bf7d64b2653c2` | worker-asg | linux | 1 | 🟢 parchada | parchada y verificada |
| `i-82b59cf1fd60680c1` | worker-asg | linux | 1 | 🔴 FALLO | command: AWS-RunPatchBaseline: Failed; patch_state: sin PatchState registrado |
| `i-862b3c48094d8c532` | web-02 | linux | 2 | 🟢 parchada | parchada y verificada |
| `i-6c7cb35f3aa9ef595` | web-03 | linux | 2 | 🟢 parchada | parchada y verificada |

#### Lotes

| Lote | Instancias | Fallos | Acumulado | Nota |
|---:|---:|---:|---:|---|
| 1 | 3 | 1 | 1 |  |
| 2 | 2 | 0 | 1 |  |

#### Revision previa

| Instancia | running | SSM | plataforma | plan de backup | disco |
|---|---|---|---|---|---|
| `i-84b11596ce3154325` | ✅ estado running | ❌ no esta registrada en SSM (sin agente o sin rol) | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ no se mide: la instancia ya fallo otro chequeo |
| `i-ba1407eab41d893c9` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-862b3c48094d8c532` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-6c7cb35f3aa9ef595` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-d2e199df70f41ab6a` | ✅ estado running | ✅ PingStatus=Online | ✅ windows | ✅ cubierta por daily-backup/daily-backup-seleccion | ❌ 6 GB libres, minimo 10 GB |
| `i-3cc375acf7c157bf2` | ❌ estado stopped: solo se parchan instancias encendidas | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por daily-backup/daily-backup-seleccion | ⏭️ no se mide: la instancia ya fallo otro chequeo |
| `i-6a54bf7d64b2653c2` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ✅ 40 GB libres (minimo 2) |
| `i-82b59cf1fd60680c1` | ✅ estado running | ✅ PingStatus=Online | ✅ linux | ✅ cubierta por worker-backup/worker-backup-seleccion | ✅ 40 GB libres (minimo 2) |

#### Respaldos AMI

| Instancia | AMI | Nombre |
|---|---|---|
| `i-6a54bf7d64b2653c2` | `ami-2bc3693362a204f53` | apo-prepatch-worker-asg-20261221T212025Z-2653c2 |
| `i-82b59cf1fd60680c1` | `ami-859712813a8fb9e45` | apo-prepatch-worker-asg-20261221T212025Z-0680c1 |
| `i-ba1407eab41d893c9` | `ami-94e0c331cca84b677` | apo-prepatch-web-01-20261221T212025Z-d893c9 |
| `i-862b3c48094d8c532` | `ami-26b83d5e3dbd66868` | apo-prepatch-web-02-20261221T212025Z-d8c532 |
| `i-6c7cb35f3aa9ef595` | `ami-5d3af6673ded5c3f2` | apo-prepatch-web-03-20261221T212025Z-9ef595 |

#### Verificacion

| Instancia | Comando | running | SSM | PatchState |
|---|---|---|---|---|
| `i-6a54bf7d64b2653c2` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-82b59cf1fd60680c1` | ❌ AWS-RunPatchBaseline: Failed | ✅ estado running | ✅ PingStatus=Online | ❌ sin PatchState registrado |
| `i-ba1407eab41d893c9` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-862b3c48094d8c532` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-6c7cb35f3aa9ef595` | ✅ AWS-RunPatchBaseline: Success | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |

> Auditoria de operaciones de escritura: 14 ejecutada(s), 0 bloqueada(s) por el guardia.


---

## 3. `verify` (solo lectura, sobre lo que dejo el run)


**Modo: solo lectura.** `verify` nunca escribe en AWS.

Resultado: **1** - hay fallos · 1 entorno(s)

### 🔴 prod

region `us-east-1` · corrida `20261221T212105Z`

| Estado | Cantidad |
|---|---:|
| 🟢 verificadas | 4 |
| 🔴 con fallo | 1 |
| 🛡️ protegidas (no se tocan) | 2 |

| Instancia | Nombre | SO | Lote | Resultado | Detalle |
|---|---|---|---:|---|---|
| `i-4454db389414f8e0f` | billing-api-01 | linux | - | 🛡️ protegida | protegida: nombre coincide con el patron 'billing-*' |
| `i-dc60881180ff8693c` | db-primary-01 | linux | - | 🛡️ protegida | protegida: etiqueta Patch:Protected=true |
| `i-ba1407eab41d893c9` | web-01 | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-862b3c48094d8c532` | web-02 | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-6c7cb35f3aa9ef595` | web-03 | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-6a54bf7d64b2653c2` | worker-asg | linux | - | 🟢 verificada | verificada: running, SSM Online y sin parches faltantes |
| `i-82b59cf1fd60680c1` | worker-asg | linux | - | 🔴 FALLO | patch_state: sin PatchState registrado |

#### Verificacion

| Instancia | Comando | running | SSM | PatchState |
|---|---|---|---|---|
| `i-6a54bf7d64b2653c2` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-82b59cf1fd60680c1` | - | ✅ estado running | ✅ PingStatus=Online | ❌ sin PatchState registrado |
| `i-ba1407eab41d893c9` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-862b3c48094d8c532` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |
| `i-6c7cb35f3aa9ef595` | - | ✅ estado running | ✅ PingStatus=Online | ✅ Missing=0 Failed=0 |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.


---

## 4. `cleanup` (simulacro: lista que borraria)


**Modo: SIMULACRO (dry-run).** No se ejecuto ninguna escritura en AWS.

Resultado: **0** - todo bien · 1 entorno(s)

### 🟢 prod

region `us-east-1` · corrida `20261222T212105Z` · AMIs de mas de 30 dias · se conservan 1 por instancia

#### Limpieza de AMIs de respaldo

| AMI | Nombre | Creada | Dias | Instancia origen | Accion | Motivo |
|---|---|---|---:|---|---|---|
| `ami-e45db4637c4b613ba` | apo-prepatch-web-01-old-a | 2026-10-07 21:21 | 76 | `i-ba1407eab41d893c9` | 🗑️ se borraria | creada por la herramienta, 76 dias (limite 30) |
| `ami-b4c0dbd20d2de6e9b` | apo-prepatch-web-01-old-b | 2026-11-11 21:21 | 41 | `i-ba1407eab41d893c9` | 🗑️ se borraria | creada por la herramienta, 41 dias (limite 30) |
| `ami-2bc3693362a204f53` | apo-prepatch-worker-asg-20261221T212025Z-2653c2 | 2026-12-21 21:20 | 1 | `i-6a54bf7d64b2653c2` | conservada | solo 1 dias (limite 30) |
| `ami-859712813a8fb9e45` | apo-prepatch-worker-asg-20261221T212025Z-0680c1 | 2026-12-21 21:20 | 1 | `i-82b59cf1fd60680c1` | conservada | solo 1 dias (limite 30) |
| `ami-94e0c331cca84b677` | apo-prepatch-web-01-20261221T212025Z-d893c9 | 2026-12-21 21:20 | 1 | `i-ba1407eab41d893c9` | conservada | solo 1 dias (limite 30) |
| `ami-26b83d5e3dbd66868` | apo-prepatch-web-02-20261221T212025Z-d8c532 | 2026-12-21 21:20 | 1 | `i-862b3c48094d8c532` | conservada | solo 1 dias (limite 30) |
| `ami-5d3af6673ded5c3f2` | apo-prepatch-web-03-20261221T212025Z-9ef595 | 2026-12-21 21:20 | 1 | `i-6c7cb35f3aa9ef595` | conservada | solo 1 dias (limite 30) |

> Auditoria de operaciones de escritura: 0 ejecutada(s), 0 bloqueada(s) por el guardia.
