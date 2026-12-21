"""CLI: python -m aws_patch_orchestrator plan|run|verify|cleanup --config config.yaml [--env X] [--apply]."""
from __future__ import annotations

import argparse
import sys
from typing import Callable, Sequence

from botocore.exceptions import BotoCoreError, ClientError

from . import __version__
from .config import ConfigError, EnvConfig, load_config, select_envs
from .context import AwsContext, build_context
from .models import EnvReport, combine_exit
from .orchestrator import cleanup_env, plan_env, run_env, verify_env
from .report import latest_run_json, render_json, render_markdown, write_reports

EXIT_CONFIG = 3
APPLY_COMMANDS = ("run", "cleanup")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aws-patch-orchestrator",
        description="Orquestador seguro de parches EC2 via SSM. SIMULACRO por defecto: sin --apply no se escribe nada en AWS.",
    )
    p.add_argument("command", choices=["plan", "run", "verify", "cleanup"],
                   help="plan: simulacro detallado | run: parchar | verify: verificar | cleanup: limpiar AMIs viejas")
    p.add_argument("--config", required=True, help="ruta al config.yaml")
    p.add_argument("--env", action="append", help="entorno a procesar (repetible); por omision, todos")
    p.add_argument("--apply", action="store_true", help="ejecutar de verdad (solo run y cleanup). Sin esto es simulacro")
    p.add_argument("--format", choices=["md", "json"], default="md", help="formato de la salida por pantalla")
    p.add_argument("--out", help="carpeta donde guardar los reportes (md y json); por omision, output_dir de la config")
    p.add_argument("--no-files", action="store_true", help="no guardar archivos de reporte")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


ContextFactory = Callable[[EnvConfig, bool], AwsContext]


def _default_factory(env: EnvConfig, apply: bool) -> AwsContext:
    return build_context(env.profile, env.region, apply)


def main(argv: Sequence[str] | None = None, context_factory: ContextFactory | None = None) -> int:
    args = build_parser().parse_args(argv)
    factory = context_factory or _default_factory

    if args.apply and args.command not in APPLY_COMMANDS:
        print(f"error: --apply solo aplica a {', '.join(APPLY_COMMANDS)}; '{args.command}' nunca escribe", file=sys.stderr)
        return EXIT_CONFIG
    try:
        cfg = load_config(args.config)
        envs = select_envs(cfg, args.env)
    except ConfigError as exc:
        print(f"configuracion invalida: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    apply = bool(args.apply)
    out_dir = args.out or cfg.output_dir
    reports: list[EnvReport] = []
    for env in envs:
        try:
            ctx = factory(env, apply)
            if args.command == "plan":
                rep = plan_env(ctx, env)
            elif args.command == "run":
                rep = run_env(ctx, env)
            elif args.command == "verify":
                prev = latest_run_json(out_dir, env.name)
                rep = verify_env(ctx, env, prev)
            else:
                rep = cleanup_env(ctx, env)
        except (ClientError, BotoCoreError) as exc:
            # p. ej. credenciales ausentes o vencidas: el entorno falla, los demas siguen
            from .models import EnvReport as _R
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            rep = _R(env=env.name, command=args.command, apply=apply, run_id=now.strftime("%Y%m%dT%H%M%SZ"),
                     started_at=now, region=env.region, settings=env.summary())
            rep.errors.append(f"no se pudo iniciar sesion o leer AWS: {exc}")
        reports.append(rep)

    print(render_json(reports) if args.format == "json" else render_markdown(reports))
    if not args.no_files:
        for path in write_reports(reports, out_dir):
            print(f"reporte guardado: {path}", file=sys.stderr)
    return combine_exit([r.exit_code() for r in reports])


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
