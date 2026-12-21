"""Verificacion posterior: estado del comando, PatchState, instancia running y SSM Online."""
from __future__ import annotations

from datetime import datetime

from botocore.exceptions import BotoCoreError, ClientError

from .config import VerifyCfg
from .context import AwsContext
from .models import FAIL, OK, Check
from .ssm_utils import Invocation, chunks


def _wait_online(ctx: AwsContext, cfg: VerifyCfg, ids: list[str]) -> dict[str, str]:
    """Espera (con timeout) a que cada instancia tenga PingStatus=Online. Devuelve id -> ultimo estado visto."""
    deadline = ctx.monotonic() + cfg.wait_online_seconds
    seen: dict[str, str] = {}
    while True:
        for part in chunks([i for i in ids if seen.get(i) != "Online"], 50):
            pager = ctx.ssm.get_paginator("describe_instance_information")
            for page in pager.paginate(Filters=[{"Key": "InstanceIds", "Values": part}]):
                for x in page.get("InstanceInformationList", []):
                    seen[x["InstanceId"]] = x.get("PingStatus", "")
        pending = [i for i in ids if seen.get(i) != "Online"]
        if not pending or ctx.monotonic() >= deadline:
            return seen
        ctx.sleep(cfg.poll_seconds)


def _patch_states(ctx: AwsContext, ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for part in chunks(ids, 50):
        pager = ctx.ssm.get_paginator("describe_instance_patch_states")
        for page in pager.paginate(InstanceIds=part):
            for s in page.get("InstancePatchStates", []):
                out[s["InstanceId"]] = s
    return out


def verify_instances(ctx: AwsContext, cfg: VerifyCfg, ids: list[str],
                     commands: dict[str, Invocation] | None = None,
                     since: datetime | None = None) -> dict[str, list[Check]]:
    """Devuelve una lista de Check por instancia. `commands` = resultado del comando de parche (si lo hay);
    `since` = inicio de la corrida (el PatchState debe ser posterior)."""
    res: dict[str, list[Check]] = {i: [] for i in ids}
    if not ids:
        return res

    # 1) comando de parche
    if commands is not None:
        for i in ids:
            inv = commands.get(i)
            if inv is None:
                res[i].append(Check("command", FAIL, "sin resultado del comando"))
            elif inv.ok:
                res[i].append(Check("command", OK, "AWS-RunPatchBaseline: Success"))
            else:
                res[i].append(Check("command", FAIL, f"AWS-RunPatchBaseline: {inv.status}"))

    # 2) EC2 running
    states: dict[str, str] = {}
    try:
        for part in chunks(ids, 100):
            pager = ctx.ec2.get_paginator("describe_instances")
            for page in pager.paginate(Filters=[{"Name": "instance-id", "Values": part}]):
                for r in page.get("Reservations", []):
                    for inst in r.get("Instances", []):
                        states[inst["InstanceId"]] = inst["State"]["Name"]
    except (ClientError, BotoCoreError) as exc:
        for i in ids:
            res[i].append(Check("running", FAIL, f"no se pudo leer EC2: {exc}"))
        return res
    for i in ids:
        st = states.get(i, "no encontrada")
        res[i].append(Check("running", OK if st == "running" else FAIL, f"estado {st}"))

    # 3) SSM Online (tras un reinicio puede tardar)
    try:
        ping = _wait_online(ctx, cfg, [i for i in ids if states.get(i) == "running"])
    except (ClientError, BotoCoreError) as exc:
        ping = {}
        for i in ids:
            res[i].append(Check("ssm_online", FAIL, f"no se pudo leer SSM: {exc}"))
        return res
    for i in ids:
        p = ping.get(i, "sin registrar")
        res[i].append(Check("ssm_online", OK if p == "Online" else FAIL, f"PingStatus={p}"))

    # 4) cumplimiento (PatchState)
    try:
        ps = _patch_states(ctx, ids)
    except (ClientError, BotoCoreError) as exc:
        for i in ids:
            res[i].append(Check("patch_state", FAIL, f"no se pudo leer PatchState: {exc}"))
        return res
    for i in ids:
        s = ps.get(i)
        if s is None:
            res[i].append(Check("patch_state", FAIL, "sin PatchState registrado"))
            continue
        problems = []
        missing = int(s.get("MissingCount", 0))
        failed = int(s.get("FailedCount", 0))
        pending_reboot = int(s.get("InstalledPendingRebootCount", 0))
        end = s.get("OperationEndTime")
        if since is not None and end is not None and end < since:
            problems.append("el estado es anterior a esta corrida")
        if failed > 0:
            problems.append(f"FailedCount={failed}")
        if missing > cfg.max_missing:
            problems.append(f"MissingCount={missing} (maximo {cfg.max_missing})")
        if pending_reboot > 0 and cfg.fail_on_pending_reboot:
            problems.append(f"InstalledPendingRebootCount={pending_reboot}")
        extra = f" (pendientes de reinicio: {pending_reboot})" if pending_reboot else ""
        if problems:
            res[i].append(Check("patch_state", FAIL, "; ".join(problems)))
        else:
            res[i].append(Check("patch_state", OK, f"Missing=0 Failed=0{extra}" if missing == 0 else f"Missing={missing}{extra}"))
    return res
