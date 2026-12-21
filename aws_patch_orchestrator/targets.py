"""Seleccion de objetivos (etiquetas / IDs / ASG) y exclusion de instancias protegidas."""
from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatch

from botocore.exceptions import BotoCoreError, ClientError

from .config import ProtectionCfg, TargetsCfg
from .context import AwsContext
from .models import Instance
from .ssm_utils import chunks

LIVE_STATES = ["pending", "running", "stopping", "stopped"]  # terminated no cuenta
ASG_TAG = "aws:autoscaling:groupName"


@dataclass
class Selection:
    targets: list[Instance] = field(default_factory=list)
    protected: list[tuple[Instance, str]] = field(default_factory=list)  # (instancia, motivo)
    missing_ids: list[str] = field(default_factory=list)


def _match(value: str, patterns: list[str]) -> str | None:
    for p in patterns:
        if fnmatch(value.lower(), p.lower()):
            return p
    return None


def protection_reason(inst: Instance, cfg: ProtectionCfg) -> str | None:
    """Devuelve el motivo si la instancia esta protegida, o None. Se evalua siempre, sin importar
    como llego a la seleccion (etiqueta, ID explicito o ASG)."""
    val = inst.tags.get(cfg.tag_key)
    if val is not None and val.strip().lower() == cfg.tag_value.strip().lower():
        return f"etiqueta {cfg.tag_key}={val}"
    if inst.name and (p := _match(inst.name, cfg.name_patterns)):
        return f"nombre coincide con el patron '{p}'"
    if (p := _match(inst.id, cfg.id_patterns)):
        return f"ID coincide con el patron '{p}'"
    if inst.asg and (p := _match(inst.asg, cfg.asg_patterns)):
        return f"ASG '{inst.asg}' coincide con el patron '{p}'"
    return None


def _to_instance(raw: dict, owner: str) -> Instance:
    tags = {t["Key"]: t["Value"] for t in raw.get("Tags", [])}
    plat = "windows" if str(raw.get("PlatformDetails", raw.get("Platform", ""))).lower().startswith("windows") else "linux"
    return Instance(
        id=raw["InstanceId"], name=tags.get("Name", ""), state=raw.get("State", {}).get("Name", "unknown"),
        platform=plat, asg=tags.get(ASG_TAG, ""), tags=tags, account=owner, image_id=raw.get("ImageId", ""),
    )


def _describe(ctx: AwsContext, filters: list[dict]) -> list[Instance]:
    out: list[Instance] = []
    pager = ctx.ec2.get_paginator("describe_instances")
    flt = filters + [{"Name": "instance-state-name", "Values": LIVE_STATES}]
    for page in pager.paginate(Filters=flt):
        for res in page.get("Reservations", []):
            for raw in res.get("Instances", []):
                out.append(_to_instance(raw, res.get("OwnerId", "")))
    return out


def select_targets(ctx: AwsContext, targets: TargetsCfg, protection: ProtectionCfg) -> Selection:
    found: dict[str, Instance] = {}

    if targets.tags:
        flt = [{"Name": f"tag:{k}", "Values": [str(v)]} for k, v in targets.tags.items()]
        for i in _describe(ctx, flt):
            found[i.id] = i

    ids = list(targets.instance_ids)
    asg_of: dict[str, str] = {}
    if targets.asg_names or protection.asg_patterns or ids or targets.tags:
        # Un solo describe de ASG: sirve para seleccionar por ASG y para evaluar patrones de ASG protegidos.
        try:
            groups = ctx.autoscaling.describe_auto_scaling_groups().get("AutoScalingGroups", [])
        except (ClientError, BotoCoreError):
            if targets.asg_names or protection.asg_patterns:
                raise  # se necesita de verdad: mejor fallar que seleccionar a ciegas
            groups = []
        for g in groups:
            for m in g.get("Instances", []):
                asg_of[m["InstanceId"]] = g["AutoScalingGroupName"]
        wanted = set(targets.asg_names)
        for g in groups:
            if g["AutoScalingGroupName"] in wanted:
                ids.extend(m["InstanceId"] for m in g.get("Instances", []))
        absent = wanted - {g["AutoScalingGroupName"] for g in groups}
    else:
        absent = set()

    missing: list[str] = []
    ids = sorted(set(ids) - set(found))
    for part in chunks(ids, 100):
        got = _describe(ctx, [{"Name": "instance-id", "Values": part}])
        seen = set()
        for i in got:
            found[i.id] = i
            seen.add(i.id)
        missing.extend(x for x in part if x not in seen)

    sel = Selection(missing_ids=sorted(missing) + [f"asg:{a}" for a in sorted(absent)])
    for inst in sorted(found.values(), key=lambda x: (x.name, x.id)):
        if not inst.asg:
            inst.asg = asg_of.get(inst.id, "")
        why = protection_reason(inst, protection)
        if why:
            sel.protected.append((inst, why))
        else:
            sel.targets.append(inst)
    return sel
