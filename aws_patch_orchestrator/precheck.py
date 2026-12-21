"""Revision previa por instancia. Si algo falla, la instancia se omite con motivo (no se parcha)."""
from __future__ import annotations

import re
from fnmatch import fnmatch

from botocore.exceptions import BotoCoreError, ClientError

from .config import PrecheckCfg
from .context import AwsContext
from .guard import assert_read_only_script
from .models import FAIL, OK, SKIP, Check, Instance
from .ssm_utils import chunks, send_command, wait_invocations

# Scripts de SOLO LECTURA para medir el disco. Pasan assert_read_only_script antes de enviarse.
DISK_SCRIPT_LINUX = "echo \"FREE_GB=$(df -BG --output=avail / | tail -n 1 | tr -dc '0-9')\""
DISK_SCRIPT_WINDOWS = "Write-Output (\"FREE_GB=\" + [math]::Round((Get-PSDrive -Name C).Free / 1GB, 2))"
_FREE_RE = re.compile(r"FREE_GB=([0-9]+(?:\.[0-9]+)?)")


# ------------------------------------------------------------------ SSM
def ssm_inventory(ctx: AwsContext, ids: list[str]) -> dict[str, dict]:
    """PingStatus / PlatformType por instancia (lectura)."""
    info: dict[str, dict] = {}
    for part in chunks(ids, 50):
        pager = ctx.ssm.get_paginator("describe_instance_information")
        for page in pager.paginate(Filters=[{"Key": "InstanceIds", "Values": part}]):
            for x in page.get("InstanceInformationList", []):
                info[x["InstanceId"]] = x
    return info


# ------------------------------------------------------------------ AWS Backup
def backup_coverage(ctx: AwsContext, instances: list[Instance]) -> dict[str, str]:
    """Devuelve id -> descripcion del plan/seleccion que cubre la instancia (solo las cubiertas).

    Interpreta las selecciones de AWS Backup: Resources (ARN o comodin), NotResources,
    ListOfTags (STRINGEQUALS, se evalua como 'cualquiera') y Conditions.StringEquals con
    claves aws:ResourceTag/<clave>. Es una aproximacion de lectura: no reemplaza a AWS Backup.
    """
    plans = []
    pager = ctx.backup.get_paginator("list_backup_plans")
    for page in pager.paginate():
        plans.extend(page.get("BackupPlansList", []))
    selections: list[tuple[str, dict]] = []
    for plan in plans:
        pid, pname = plan["BackupPlanId"], plan.get("BackupPlanName", plan["BackupPlanId"])
        sp = ctx.backup.get_paginator("list_backup_selections")
        for page in sp.paginate(BackupPlanId=pid):
            for s in page.get("BackupSelectionsList", []):
                full = ctx.backup.get_backup_selection(BackupPlanId=pid, SelectionId=s["SelectionId"])
                selections.append((f"{pname}/{s.get('SelectionName', s['SelectionId'])}", full["BackupSelection"]))
    covered: dict[str, str] = {}
    for inst in instances:
        arn = ctx.instance_arn(inst.account, inst.id)
        for label, sel in selections:
            if _selection_matches(sel, arn, inst.tags):
                covered[inst.id] = label
                break
    return covered


def _selection_matches(sel: dict, arn: str, tags: dict[str, str]) -> bool:
    if any(fnmatch(arn, pat) for pat in sel.get("NotResources", [])):
        return False
    if any(fnmatch(arn, pat) for pat in sel.get("Resources", [])):
        return True
    for t in sel.get("ListOfTags", []):
        if t.get("ConditionType", "STRINGEQUALS") == "STRINGEQUALS" and tags.get(t["ConditionKey"]) == t["ConditionValue"]:
            return True
    for c in sel.get("Conditions", {}).get("StringEquals", []):
        key = c["ConditionKey"].replace("aws:ResourceTag/", "", 1)
        if tags.get(key) == c["ConditionValue"]:
            return True
    return False


# ------------------------------------------------------------------ disco (por SSM, solo escritura de "comando")
def measure_free_disk(ctx: AwsContext, cfg: PrecheckCfg, by_platform: dict[str, list[str]]) -> dict[str, tuple[float | None, str]]:
    """Ejecuta el script de lectura por SSM. Devuelve id -> (GB libres | None, detalle)."""
    out: dict[str, tuple[float | None, str]] = {}
    for platform, ids in by_platform.items():
        if not ids:
            continue
        if platform == "windows":
            doc, script = "AWS-RunPowerShellScript", DISK_SCRIPT_WINDOWS
        else:
            doc, script = "AWS-RunShellScript", DISK_SCRIPT_LINUX
        assert_read_only_script(script)
        cid = send_command(ctx, doc, ids, {"commands": [script]}, "aws-patch-orchestrator: medir disco (solo lectura)",
                           cfg.command_timeout_seconds)
        for iid, inv in wait_invocations(ctx, cid, ids, cfg.command_timeout_seconds, cfg.poll_seconds).items():
            m = _FREE_RE.search(inv.stdout or "")
            if inv.ok and m:
                out[iid] = (float(m.group(1)), "")
            else:
                out[iid] = (None, f"no se pudo medir el disco (estado {inv.status})")
    return out


# ------------------------------------------------------------------ orquestacion de la revision
def run_prechecks(ctx: AwsContext, cfg: PrecheckCfg, instances: list[Instance]) -> dict[str, list[Check]]:
    """Una lista de Check por instancia. Un solo Check 'fail' basta para omitirla."""
    result: dict[str, list[Check]] = {i.id: [] for i in instances}
    if not instances:
        return result
    ids = [i.id for i in instances]

    # 1) estado EC2
    for i in instances:
        if i.state == "running":
            result[i.id].append(Check("running", OK, "estado running"))
        else:
            result[i.id].append(Check("running", FAIL, f"estado {i.state}: solo se parchan instancias encendidas"))

    # 2) SSM Online + plataforma
    try:
        info = ssm_inventory(ctx, ids)
        ssm_error = ""
    except (ClientError, BotoCoreError) as exc:
        info, ssm_error = {}, str(exc)
    for i in instances:
        x = info.get(i.id)
        if ssm_error:
            result[i.id].append(Check("ssm_online", FAIL, f"no se pudo leer SSM: {ssm_error}"))
            continue
        if x is None:
            result[i.id].append(Check("ssm_online", FAIL, "no esta registrada en SSM (sin agente o sin rol)"))
        elif x.get("PingStatus") != "Online":
            result[i.id].append(Check("ssm_online", FAIL, f"PingStatus={x.get('PingStatus')}"))
        else:
            result[i.id].append(Check("ssm_online", OK, "PingStatus=Online"))
        ptype = (x or {}).get("PlatformType", "")
        if ptype:
            i.platform = ptype.lower()
        if i.platform in ("linux", "windows"):
            result[i.id].append(Check("platform", OK, i.platform))
        else:
            result[i.id].append(Check("platform", FAIL, f"plataforma no soportada o desconocida ({i.platform})"))

    # 3) plan de AWS Backup
    if cfg.require_backup_plan:
        try:
            cov = backup_coverage(ctx, instances)
            for i in instances:
                if i.id in cov:
                    result[i.id].append(Check("backup_plan", OK, f"cubierta por {cov[i.id]}"))
                else:
                    result[i.id].append(Check("backup_plan", FAIL, "no pertenece a ningun plan de AWS Backup"))
        except (ClientError, BotoCoreError) as exc:
            for i in instances:
                result[i.id].append(Check("backup_plan", FAIL, f"no se pudo leer AWS Backup: {exc}"))
    else:
        for i in instances:
            result[i.id].append(Check("backup_plan", SKIP, "desactivado en la configuracion"))

    # 4) disco: en simulacro se SALTA (hace falta un send-command, que es una escritura para el guardia)
    if not cfg.check_disk:
        for i in instances:
            result[i.id].append(Check("disk", SKIP, "desactivado en la configuracion"))
    elif not ctx.apply:
        for i in instances:
            result[i.id].append(Check("disk", SKIP, "saltado en simulacro (se mide por SSM al correr con --apply)"))
    else:
        ok_so_far = [i for i in instances if all(c.status != FAIL for c in result[i.id])]
        for i in instances:
            if i not in ok_so_far:
                result[i.id].append(Check("disk", SKIP, "no se mide: la instancia ya fallo otro chequeo"))
        by_platform: dict[str, list[str]] = {"linux": [], "windows": []}
        for i in ok_so_far:
            by_platform[i.platform].append(i.id)
        try:
            measured = measure_free_disk(ctx, cfg, by_platform)
        except (ClientError, BotoCoreError) as exc:
            measured = {i.id: (None, f"no se pudo medir el disco: {exc}") for i in ok_so_far}
        for i in ok_so_far:
            free, why = measured.get(i.id, (None, "sin medicion"))
            minimum = cfg.min_free_gb_windows if i.platform == "windows" else cfg.min_free_gb_linux
            if free is None:
                result[i.id].append(Check("disk", FAIL, why))
            elif free < minimum:
                result[i.id].append(Check("disk", FAIL, f"{free:g} GB libres, minimo {minimum:g} GB"))
            else:
                result[i.id].append(Check("disk", OK, f"{free:g} GB libres (minimo {minimum:g})"))
    return result


def failure_reason(checks: list[Check]) -> str:
    return "; ".join(f"{c.name}: {c.detail}" for c in checks if c.status == FAIL)
