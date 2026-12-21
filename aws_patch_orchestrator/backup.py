"""Respaldo AMI previo al parche (create_image) con etiquetas de retencion."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta

from botocore.exceptions import BotoCoreError, ClientError

from .config import BackupCfg, ToolTagCfg
from .context import AwsContext
from .models import Instance

TAG_SOURCE = "apo:source-instance"
TAG_RUN = "apo:run-id"
TAG_CREATED = "apo:created-at"
TAG_EXPIRES = "apo:expires-at"


@dataclass
class BackupPlan:
    instance_id: str
    name: str
    description: str
    tags: list[dict]


@dataclass
class BackupResult:
    instance_id: str
    ami_id: str = ""
    name: str = ""
    ok: bool = False
    detail: str = ""


def ami_name(cfg: BackupCfg, inst: Instance, run_id: str) -> str:
    base = re.sub(r"[^A-Za-z0-9\-_.]", "-", inst.name or inst.asg or inst.id).strip("-") or inst.id
    return f"{cfg.name_prefix}-{base}-{run_id}-{inst.id[-6:]}"[:127]


def plan_backup(ctx: AwsContext, cfg: BackupCfg, tool_tag: ToolTagCfg, inst: Instance, run_id: str) -> BackupPlan:
    now = ctx.now()
    tags = [
        {"Key": "Name", "Value": f"prepatch {inst.name or inst.id}"[:255]},
        {"Key": tool_tag.key, "Value": tool_tag.value},
        {"Key": TAG_SOURCE, "Value": inst.id},
        {"Key": TAG_RUN, "Value": run_id},
        {"Key": TAG_CREATED, "Value": now.strftime("%Y-%m-%dT%H:%M:%SZ")},
        {"Key": TAG_EXPIRES, "Value": (now + timedelta(days=cfg.retention_days)).strftime("%Y-%m-%d")},
    ]
    return BackupPlan(
        instance_id=inst.id,
        name=ami_name(cfg, inst, run_id),
        description=f"Respaldo previo al parche de {inst.id} (aws-patch-orchestrator {run_id})",
        tags=tags,
    )


def create_backups(ctx: AwsContext, cfg: BackupCfg, tool_tag: ToolTagCfg, instances: list[Instance],
                   run_id: str) -> dict[str, BackupResult]:
    """Crea una AMI por instancia y espera a que queden disponibles. Sin AMI disponible NO se parcha."""
    results: dict[str, BackupResult] = {}
    pending: dict[str, str] = {}  # ami_id -> instance_id
    plans: dict[str, BackupPlan] = {}
    for inst in instances:
        plan = plan_backup(ctx, cfg, tool_tag, inst, run_id)
        res = BackupResult(inst.id, name=plan.name)
        results[inst.id] = res
        try:
            r = ctx.ec2.create_image(
                InstanceId=inst.id, Name=plan.name, Description=plan.description, NoReboot=cfg.no_reboot,
                TagSpecifications=[{"ResourceType": "image", "Tags": plan.tags}],
            )
            res.ami_id = r["ImageId"]
            pending[res.ami_id] = inst.id
            plans[inst.id] = plan
        except (ClientError, BotoCoreError) as exc:
            res.detail = f"create_image fallo: {exc}"
    if pending:
        states = wait_images(ctx, list(pending), cfg.wait_timeout_seconds, cfg.poll_seconds)
        for ami, iid in pending.items():
            st = states.get(ami, "unknown")
            res = results[iid]
            if st == "available":
                res.ok, res.detail = True, "AMI disponible"
                note = tag_snapshots(ctx, ami, plans[iid].tags)
                if note:
                    res.detail += f" ({note})"
            elif st == "timeout":
                res.detail = f"la AMI {ami} no estuvo disponible en {cfg.wait_timeout_seconds} s"
            else:
                res.detail = f"la AMI {ami} quedo en estado '{st}'"
    return results


def wait_images(ctx: AwsContext, ami_ids: list[str], timeout_seconds: float, poll_seconds: float) -> dict[str, str]:
    """Sondea describe_images hasta que todas salgan de 'pending'. Estado 'timeout' si se agota la espera."""
    deadline = ctx.monotonic() + timeout_seconds
    states: dict[str, str] = {}
    while True:
        try:
            for img in ctx.ec2.describe_images(ImageIds=ami_ids).get("Images", []):
                states[img["ImageId"]] = img.get("State", "unknown")
        except ClientError:
            pass  # una AMI recien creada puede tardar un instante en ser visible
        still = [a for a in ami_ids if states.get(a, "pending") == "pending"]
        if not still:
            return states
        if ctx.monotonic() >= deadline:
            for a in still:
                states[a] = "timeout"
            return states
        ctx.sleep(poll_seconds)


def tag_snapshots(ctx: AwsContext, ami_id: str, tags: list[dict]) -> str:
    """Etiqueta los snapshots de la AMI con las mismas etiquetas (la limpieza solo borra snapshots propios).
    Devuelve un aviso si no se pudo; no bloquea el parche porque la AMI ya existe."""
    try:
        img = ctx.ec2.describe_images(ImageIds=[ami_id])["Images"][0]
        snaps = [b["Ebs"]["SnapshotId"] for b in img.get("BlockDeviceMappings", []) if b.get("Ebs", {}).get("SnapshotId")]
        if snaps:
            ctx.ec2.create_tags(Resources=snaps, Tags=tags)
    except (ClientError, BotoCoreError, IndexError) as exc:
        return f"aviso: no se pudieron etiquetar los snapshots: {exc}"
    return ""
