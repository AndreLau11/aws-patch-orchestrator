"""Flujo completo: seleccion -> revision previa -> respaldo -> parche por lotes -> verificacion."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from . import cleanup as cleanup_mod
from .backup import create_backups, plan_backup
from .config import EnvConfig
from .context import AwsContext
from .guard import WriteBlocked
from .models import (FAIL, FAILED, NOT_STARTED, PATCHED, PROTECTED, SKIPPED, WOULD_PATCH,
                     BatchSummary, EnvReport, Instance, InstanceRecord, combine_exit)  # noqa: F401
from .patching import make_batches, run_patch_batch
from .precheck import failure_reason, run_prechecks
from .targets import select_targets
from .verify import verify_instances


def _new_report(ctx: AwsContext, env: EnvConfig, command: str) -> EnvReport:
    now = ctx.now()
    return EnvReport(env=env.name, command=command, apply=ctx.apply, run_id=now.strftime("%Y%m%dT%H%M%SZ"),
                     started_at=now, region=env.region, settings=env.summary())


def _finish(ctx: AwsContext, rep: EnvReport) -> EnvReport:
    rep.finished_at = ctx.now()
    rep.writes_executed = ctx.audit.count("write")
    rep.writes_blocked = ctx.audit.count("blocked")
    return rep


def _record(inst: Instance) -> InstanceRecord:
    return InstanceRecord(id=inst.id, name=inst.name or inst.asg, platform=inst.platform, asg=inst.asg)


# ------------------------------------------------------------------ plan / run
def _select_and_check(ctx: AwsContext, env: EnvConfig, rep: EnvReport) -> list[tuple[Instance, InstanceRecord]]:
    """Etapas 1 y 2. Devuelve las instancias elegibles (con su registro)."""
    sel = select_targets(ctx, env.targets, env.protection)
    for inst, why in sel.protected:
        r = _record(inst)
        r.set(PROTECTED, "select", f"protegida: {why}")
        rep.records.append(r)
    for missing in sel.missing_ids:
        r = InstanceRecord(id=missing, name="")
        r.set(SKIPPED, "select", "pedida en la configuracion pero no existe (o esta terminada)")
        rep.records.append(r)

    checks = run_prechecks(ctx, env.precheck, sel.targets)
    eligible: list[tuple[Instance, InstanceRecord]] = []
    for inst in sel.targets:
        r = _record(inst)
        r.platform = inst.platform
        r.prechecks = checks[inst.id]
        rep.records.append(r)
        if any(c.status == FAIL for c in r.prechecks):
            r.set(SKIPPED, "precheck", failure_reason(r.prechecks))
        else:
            eligible.append((inst, r))
    return eligible


def plan_env(ctx: AwsContext, env: EnvConfig, command: str = "plan") -> EnvReport:
    """Simulacro de la corrida: solo lecturas. Dice exactamente que se haria con --apply."""
    rep = _new_report(ctx, env, command)
    if ctx.apply:
        raise WriteBlocked("plan_env no se ejecuta con apply=True; usa run_env")
    try:
        eligible = _select_and_check(ctx, env, rep)
        batches = make_batches([i.id for i, _ in eligible], env.patching.batch_size)
        by_id = {i.id: (i, r) for i, r in eligible}
        for n, ids in enumerate(batches, 1):
            rep.batches.append(BatchSummary(n, ids, note="simulacro: no se ejecuta"))
            for iid in ids:
                inst, r = by_id[iid]
                bp = plan_backup(ctx, env.backup, env.tool_tag, inst, rep.run_id)
                r.batch, r.ami_name = n, bp.name
                reboot = "sin reinicio" if env.patching.reboot_option == "NoReboot" else "reinicia si hace falta"
                r.set(WOULD_PATCH, "plan",
                      f"lote {n}: AMI '{bp.name}' (NoReboot={env.backup.no_reboot}) -> "
                      f"{env.patching.document} {env.patching.operation}, {reboot}")
    except (ClientError, BotoCoreError) as exc:
        rep.errors.append(f"error de AWS al leer: {exc}")
    return _finish(ctx, rep)


def run_env(ctx: AwsContext, env: EnvConfig) -> EnvReport:
    """Corrida real. Sin ctx.apply se comporta exactamente como el plan (simulacro)."""
    if not ctx.apply:
        return plan_env(ctx, env, command="run")
    rep = _new_report(ctx, env, "run")
    try:
        eligible = _select_and_check(ctx, env, rep)
        _patch_in_batches(ctx, env, rep, eligible)
    except (ClientError, BotoCoreError) as exc:
        rep.errors.append(f"error de AWS: {exc}")
    return _finish(ctx, rep)


def _patch_in_batches(ctx: AwsContext, env: EnvConfig, rep: EnvReport,
                      eligible: list[tuple[Instance, InstanceRecord]]) -> None:
    pc = env.patching
    batches = make_batches([i.id for i, _ in eligible], pc.batch_size)
    by_id = {i.id: (i, r) for i, r in eligible}
    failures = 0
    stopped = False
    for n, ids in enumerate(batches, 1):
        summary = BatchSummary(n, ids)
        rep.batches.append(summary)
        if stopped:
            summary.note = "no iniciado: se supero el umbral de errores"
            for iid in ids:
                by_id[iid][1].batch = n
                by_id[iid][1].set(NOT_STARTED, "patch",
                                  f"el despliegue se detuvo: {failures} fallo(s) > maximo {pc.max_errors}")
            summary.cumulative_failures = failures
            continue
        batch_fail = _process_batch(ctx, env, rep, n, [by_id[i] for i in ids])
        failures += batch_fail
        summary.failures, summary.cumulative_failures = batch_fail, failures
        if failures > pc.max_errors:
            stopped = True
            summary.note = f"umbral superado ({failures} > {pc.max_errors}): se detiene el despliegue"


def _process_batch(ctx: AwsContext, env: EnvConfig, rep: EnvReport, n: int,
                   items: list[tuple[Instance, InstanceRecord]]) -> int:
    """Respaldo -> parche -> verificacion de UN lote. Devuelve cuantas instancias fallaron."""
    failures = 0
    for _, r in items:
        r.batch = n

    # respaldo: sin AMI disponible no se parcha
    backups = create_backups(ctx, env.backup, env.tool_tag, [i for i, _ in items], rep.run_id)
    ready: list[tuple[Instance, InstanceRecord]] = []
    for inst, r in items:
        b = backups[inst.id]
        r.ami_id, r.ami_name = b.ami_id, b.name
        if b.ok:
            ready.append((inst, r))
        else:
            r.set(FAILED, "backup", f"sin respaldo no se parcha: {b.detail}")
            failures += 1
    if not ready:
        return failures

    # parche
    ids = [i.id for i, _ in ready]
    cmd_id, invs = run_patch_batch(ctx, env.patching, ids, rep.run_id)
    for _, r in ready:
        r.command_id = cmd_id
        r.command_status = invs[r.id].status

    # verificacion (siempre, incluso si el comando fallo: sirve de evidencia)
    ver = verify_instances(ctx, env.verify, ids, commands=invs, since=rep.started_at)
    for inst, r in ready:
        r.verification = ver[inst.id]
        bad = [c for c in r.verification if c.status == FAIL]
        if bad:
            r.set(FAILED, "verify" if invs[inst.id].ok else "patch", "; ".join(f"{c.name}: {c.detail}" for c in bad))
            failures += 1
        else:
            r.set(PATCHED, "verify", "parchada y verificada")
    return failures


# ------------------------------------------------------------------ verify
def verify_env(ctx: AwsContext, env: EnvConfig, previous_run: Path | None = None) -> EnvReport:
    """Solo lectura. Si hay un reporte JSON previo de `run --apply`, verifica esas instancias
    (y exige que el PatchState sea posterior a su inicio); si no, vuelve a seleccionar con la config.
    En ambos casos las instancias protegidas actuales se excluyen."""
    rep = _new_report(ctx, env, "verify")
    try:
        sel = select_targets(ctx, env.targets, env.protection)
        protected = {i.id for i, _ in sel.protected}
        for inst, why in sel.protected:
            r = _record(inst)
            r.set(PROTECTED, "select", f"protegida: {why}")
            rep.records.append(r)
        since = None
        names = {i.id: i.name or i.asg for i in sel.targets}
        platforms: dict[str, str] = {}
        ids = [i.id for i in sel.targets]
        if previous_run is not None:
            prev = json.loads(Path(previous_run).read_text(encoding="utf-8"))
            if "environments" in prev:   # formato de write_reports: {"exit_code", "environments": [...]}
                prev = next(e for e in prev["environments"] if e["env"] == env.name)
            since = datetime.fromisoformat(prev["started_at"])
            rep.settings["based_on_run"] = prev.get("run_id", "")
            ids = []
            for rec in prev["records"]:
                if rec["status"] in (PATCHED, FAILED) and rec["stage"] in ("verify", "patch") and rec["id"] not in protected:
                    ids.append(rec["id"])
                    names[rec["id"]] = rec["name"]
                    platforms[rec["id"]] = rec["platform"]
        ver = verify_instances(ctx, env.verify, ids, commands=None, since=since)
        for iid in ids:
            r = InstanceRecord(id=iid, name=names.get(iid, ""), platform=platforms.get(iid, "unknown"))
            r.verification = ver[iid]
            bad = [c for c in r.verification if c.status == FAIL]
            if bad:
                r.set(FAILED, "verify", "; ".join(f"{c.name}: {c.detail}" for c in bad))
            else:
                r.set(PATCHED, "verify", "verificada: running, SSM Online y sin parches faltantes")
            rep.records.append(r)
    except (ClientError, BotoCoreError, OSError, KeyError, ValueError, StopIteration) as exc:
        rep.errors.append(f"no se pudo verificar: {exc}")
    return _finish(ctx, rep)


# ------------------------------------------------------------------ cleanup
def cleanup_env(ctx: AwsContext, env: EnvConfig) -> EnvReport:
    rep = _new_report(ctx, env, "cleanup")
    try:
        rep.cleanup = cleanup_mod.plan_cleanup(ctx, env.cleanup, env.tool_tag)
        if ctx.apply:
            cleanup_mod.apply_cleanup(ctx, env.tool_tag, rep.cleanup)
    except (ClientError, BotoCoreError) as exc:
        rep.errors.append(f"error de AWS: {exc}")
    return _finish(ctx, rep)
