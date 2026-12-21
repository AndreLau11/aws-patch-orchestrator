"""Reportes Markdown (amigable con Obsidian) y JSON."""
from __future__ import annotations

import json
from pathlib import Path

from .models import (FAILED, NOT_STARTED, PATCHED, PROTECTED, SKIPPED, WOULD_PATCH, EnvReport,
                     InstanceRecord, combine_exit)

ICON = {PATCHED: "🟢", WOULD_PATCH: "🔵", FAILED: "🔴", NOT_STARTED: "🔴", SKIPPED: "🟡", PROTECTED: "🛡️"}
CHECK_ICON = {"ok": "✅", "fail": "❌", "skipped": "⏭️"}
EXIT_TEXT = {0: "todo bien", 1: "hay fallos", 2: "hay instancias omitidas"}


def _label(rec: InstanceRecord, command: str) -> str:
    if rec.status == PATCHED and command == "verify":
        return "verificada"
    return {PATCHED: "parchada", WOULD_PATCH: "se parcharia", FAILED: "FALLO", NOT_STARTED: "no iniciada",
            SKIPPED: "omitida", PROTECTED: "protegida"}.get(rec.status, rec.status)


def _esc(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def render_markdown(reports: list[EnvReport]) -> str:
    out: list[str] = []
    worst = combine_exit([r.exit_code() for r in reports])
    first = reports[0] if reports else None
    mode = first.mode if first else "dry-run"
    cmd = first.command if first else "plan"
    out += ["---", f"tags: [patching, aws, {cmd}]", f"date: {first.started_at.strftime('%Y-%m-%d') if first else ''}",
            f"mode: {mode}", f"exit_code: {worst}", "---", ""]
    out.append(f"# Reporte de parches ({cmd}) - {first.started_at.strftime('%Y-%m-%d %H:%M UTC') if first else ''}")
    out.append("")
    if cmd == "verify":
        banner = "**Modo: solo lectura.** `verify` nunca escribe en AWS."
    elif mode == "dry-run":
        banner = "**Modo: SIMULACRO (dry-run).** No se ejecuto ninguna escritura en AWS."
    else:
        banner = "**Modo: APPLY.** Se ejecutaron operaciones de escritura (ver auditoria)."
    out += [banner, "", f"Resultado: **{worst}** - {EXIT_TEXT[worst]} · {len(reports)} entorno(s)", ""]

    for rep in reports:
        c = rep.counts()
        out.append(f"## {ICON.get(PATCHED if rep.exit_code() == 0 else FAILED if rep.exit_code() == 1 else SKIPPED)} {rep.env}")
        out.append("")
        if rep.command == "cleanup":
            out.append(f"region `{rep.region}` · corrida `{rep.run_id}` · AMIs de mas de {rep.settings.get('cleanup_older_than_days')} dias · "
                       f"se conservan {rep.settings.get('cleanup_keep_latest')} por instancia")
        elif rep.command == "verify":
            out.append(f"region `{rep.region}` · corrida `{rep.run_id}`")
        else:
            out.append(f"region `{rep.region}` · corrida `{rep.run_id}` · lote de {rep.settings.get('batch_size')} · "
                       f"maximo de errores {rep.settings.get('max_errors')} · reinicio `{rep.settings.get('reboot_option')}` · "
                       f"proteccion `{rep.settings.get('protection_tag')}`")
        out.append("")
        for e in rep.errors:
            out.append(f"> 🔴 **Error:** {_esc(e)}")
        if rep.errors:
            out.append("")
        if rep.records:
            out.append("| Estado | Cantidad |")
            out.append("|---|---:|")
            for st in (PATCHED, WOULD_PATCH, SKIPPED, FAILED, NOT_STARTED, PROTECTED):
                if c.get(st):
                    lab = "verificadas" if (st == PATCHED and rep.command == "verify") else {
                        PATCHED: "parchadas", WOULD_PATCH: "se parcharian", SKIPPED: "omitidas", FAILED: "con fallo",
                        NOT_STARTED: "no iniciadas", PROTECTED: "protegidas (no se tocan)"}[st]
                    out.append(f"| {ICON[st]} {lab} | {c[st]} |")
            out += ["", "| Instancia | Nombre | SO | Lote | Resultado | Detalle |", "|---|---|---|---:|---|---|"]
            for r in sorted(rep.records, key=lambda x: (x.batch or 0, x.name, x.id)):
                out.append(f"| `{r.id}` | {_esc(r.name)} | {r.platform} | {r.batch or '-'} | "
                           f"{ICON.get(r.status, '')} {_label(r, rep.command)} | {_esc(r.reason)} |")
            out.append("")
        if rep.batches:
            out += ["### Lotes", "", "| Lote | Instancias | Fallos | Acumulado | Nota |", "|---:|---:|---:|---:|---|"]
            for b in rep.batches:
                out.append(f"| {b.number} | {len(b.instance_ids)} | {b.failures} | {b.cumulative_failures} | {_esc(b.note)} |")
            out.append("")
        checked = [r for r in rep.records if r.prechecks]
        if checked:
            out += ["### Revision previa", "", "| Instancia | running | SSM | plataforma | plan de backup | disco |",
                    "|---|---|---|---|---|---|"]
            for r in sorted(checked, key=lambda x: (x.name, x.id)):
                m = {c.name: c for c in r.prechecks}
                cells = []
                for k in ("running", "ssm_online", "platform", "backup_plan", "disk"):
                    c_ = m.get(k)
                    cells.append(f"{CHECK_ICON[c_.status]} {_esc(c_.detail)}" if c_ else "-")
                out.append(f"| `{r.id}` | " + " | ".join(cells) + " |")
            out.append("")
        backed = [r for r in rep.records if r.ami_id or (r.ami_name and r.status == WOULD_PATCH)]
        if backed:
            out += ["### Respaldos AMI", "", "| Instancia | AMI | Nombre |", "|---|---|---|"]
            for r in backed:
                out.append(f"| `{r.id}` | {('`' + r.ami_id + '`') if r.ami_id else '(se crearia)'} | {_esc(r.ami_name)} |")
            out.append("")
        verified = [r for r in rep.records if r.verification]
        if verified:
            out += ["### Verificacion", "", "| Instancia | Comando | running | SSM | PatchState |", "|---|---|---|---|---|"]
            for r in verified:
                m = {c.name: c for c in r.verification}
                cells = []
                for k in ("command", "running", "ssm_online", "patch_state"):
                    c_ = m.get(k)
                    cells.append(f"{CHECK_ICON[c_.status]} {_esc(c_.detail)}" if c_ else "-")
                out.append(f"| `{r.id}` | " + " | ".join(cells) + " |")
            out.append("")
        if rep.cleanup:
            out += ["### Limpieza de AMIs de respaldo", "",
                    "| AMI | Nombre | Creada | Dias | Instancia origen | Accion | Motivo |", "|---|---|---|---:|---|---|---|"]
            for row in rep.cleanup:
                res = {"would_delete": "🗑️ se borraria", "deleted": "🗑️ borrada", "error": "🔴 error",
                       "kept": "conservada"}.get(row.result, row.result)
                out.append(f"| `{row.ami_id}` | {_esc(row.name)} | {row.created} | {row.age_days} | `{row.source_instance}` "
                           f"| {res} | {_esc(row.reason)} |")
            out.append("")
        out.append(f"> Auditoria de operaciones de escritura: {rep.writes_executed} ejecutada(s), "
                   f"{rep.writes_blocked} bloqueada(s) por el guardia.")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_json(reports: list[EnvReport]) -> str:
    return json.dumps({"exit_code": combine_exit([r.exit_code() for r in reports]),
                       "environments": [r.to_dict() for r in reports]}, indent=2, ensure_ascii=False)


def write_reports(reports: list[EnvReport], out_dir: str | Path, fmt: str = "both") -> list[Path]:
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for rep in reports:
        stem = f"{rep.env}_{rep.command}_{rep.mode}_{rep.run_id}"
        if fmt in ("md", "both"):
            p = d / f"{stem}.md"
            p.write_text(render_markdown([rep]), encoding="utf-8")
            written.append(p)
        if fmt in ("json", "both"):
            p = d / f"{stem}.json"
            p.write_text(render_json([rep]), encoding="utf-8")
            written.append(p)
    return written


def latest_run_json(out_dir: str | Path, env: str) -> Path | None:
    """Ultimo reporte JSON de `run --apply` de ese entorno (para `verify`)."""
    files = sorted(Path(out_dir).glob(f"{env}_run_apply_*.json"))
    return files[-1] if files else None
