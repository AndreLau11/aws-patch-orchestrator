"""Limpieza de AMIs de respaldo viejas (y sus snapshots). Solo las creadas por la herramienta."""
from __future__ import annotations

from datetime import datetime

from botocore.exceptions import BotoCoreError, ClientError

from .backup import TAG_SOURCE
from .config import CleanupCfg, ToolTagCfg
from .context import AwsContext
from .models import CleanupRow


def _tags(obj: dict) -> dict[str, str]:
    return {t["Key"]: t["Value"] for t in obj.get("Tags", [])}


def _images_in_use(ctx: AwsContext) -> tuple[set[str], str]:
    """AMIs que usa alguna instancia o que referencia un launch template / launch configuration.
    Si alguna lectura falla devuelve un motivo: ante la duda NO se borra nada."""
    used: set[str] = set()
    try:
        for page in ctx.ec2.get_paginator("describe_instances").paginate():
            for r in page.get("Reservations", []):
                for i in r.get("Instances", []):
                    used.add(i.get("ImageId", ""))
        for lt in ctx.ec2.describe_launch_templates().get("LaunchTemplates", []):
            vers = ctx.ec2.describe_launch_template_versions(LaunchTemplateId=lt["LaunchTemplateId"], Versions=["$Latest", "$Default"])
            for v in vers.get("LaunchTemplateVersions", []):
                used.add(v.get("LaunchTemplateData", {}).get("ImageId", ""))
        for lc in ctx.autoscaling.describe_launch_configurations().get("LaunchConfigurations", []):
            used.add(lc.get("ImageId", ""))
    except (ClientError, BotoCoreError) as exc:
        return used, f"no se pudo comprobar el uso de las AMIs ({exc})"
    return used, ""


def plan_cleanup(ctx: AwsContext, cfg: CleanupCfg, tool_tag: ToolTagCfg) -> list[CleanupRow]:
    now = ctx.now()
    resp = ctx.ec2.describe_images(Owners=["self"], Filters=[{"Name": f"tag:{tool_tag.key}", "Values": [tool_tag.value]}])
    images = [i for i in resp.get("Images", []) if _tags(i).get(tool_tag.key) == tool_tag.value]  # doble comprobacion
    used, doubt = _images_in_use(ctx)

    by_source: dict[str, list[dict]] = {}
    for img in images:
        by_source.setdefault(_tags(img).get(TAG_SOURCE, "?"), []).append(img)
    keep_latest: set[str] = set()
    for imgs in by_source.values():
        newest = sorted((i for i in imgs if i.get("State") == "available"), key=lambda i: i["CreationDate"], reverse=True)
        keep_latest.update(i["ImageId"] for i in newest[:cfg.keep_latest_per_instance])

    rows: list[CleanupRow] = []
    for img in sorted(images, key=lambda i: i["CreationDate"]):
        created = _parse(img["CreationDate"])
        age = (now - created).days
        snaps = [b["Ebs"]["SnapshotId"] for b in img.get("BlockDeviceMappings", []) if b.get("Ebs", {}).get("SnapshotId")]
        action, reason = "delete", f"creada por la herramienta, {age} dias (limite {cfg.older_than_days})"
        if img.get("State") != "available":
            action, reason = "keep", f"estado {img.get('State')}, no 'available'"
        elif age < cfg.older_than_days:
            action, reason = "keep", f"solo {age} dias (limite {cfg.older_than_days})"
        elif img["ImageId"] in keep_latest:
            action, reason = "keep", f"es la mas reciente de {_tags(img).get(TAG_SOURCE, '?')} (se conservan {cfg.keep_latest_per_instance})"
        elif doubt:
            action, reason = "keep", doubt
        elif img["ImageId"] in used:
            action, reason = "keep", "la usa una instancia, un launch template o una launch configuration"
        rows.append(CleanupRow(
            ami_id=img["ImageId"], name=img.get("Name", ""), created=created.strftime("%Y-%m-%d %H:%M"),
            age_days=age, source_instance=_tags(img).get(TAG_SOURCE, ""), snapshots=snaps,
            action=action, reason=reason, result="would_delete" if action == "delete" else "kept",
        ))
    return rows


def _parse(s) -> datetime:
    if isinstance(s, datetime):
        return s
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def apply_cleanup(ctx: AwsContext, tool_tag: ToolTagCfg, rows: list[CleanupRow]) -> None:
    """Ejecuta las filas con action=delete (el cliente guardado rechaza la escritura si no hay --apply).
    Antes de dar de baja la AMI comprueba que TODOS sus snapshots lleven la etiqueta de la herramienta;
    si alguno no la lleva no se toca nada (ni AMI ni snapshots) y la fila queda en error."""
    for row in rows:
        if row.action != "delete":
            continue
        try:
            foreign = []
            if row.snapshots:
                for snap in ctx.ec2.describe_snapshots(SnapshotIds=row.snapshots).get("Snapshots", []):
                    if _tags(snap).get(tool_tag.key) != tool_tag.value:
                        foreign.append(snap["SnapshotId"])
            if foreign:
                row.result = "error"
                row.reason = f"snapshot(s) sin la etiqueta de la herramienta {foreign}: no se borra nada"
                continue
            ctx.ec2.deregister_image(ImageId=row.ami_id)
        except (ClientError, BotoCoreError) as exc:
            row.result = "error"
            row.reason = f"no se pudo dar de baja la AMI: {exc}"
            continue
        errors = []
        for sid in row.snapshots:
            try:
                ctx.ec2.delete_snapshot(SnapshotId=sid)
            except (ClientError, BotoCoreError) as exc:
                errors.append(f"{sid}: {exc}")
        if errors:
            row.result = "error"
            row.reason = "AMI dada de baja; snapshots con problemas: " + "; ".join(errors)
        else:
            row.result = "deleted"
