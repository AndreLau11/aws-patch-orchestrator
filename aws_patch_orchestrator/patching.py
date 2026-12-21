"""Parche por lotes con SSM AWS-RunPatchBaseline."""
from __future__ import annotations

from botocore.exceptions import BotoCoreError, ClientError

from .config import PatchingCfg
from .context import AwsContext
from .ssm_utils import Invocation, chunks, send_command, wait_invocations


def make_batches(ids: list[str], batch_size: int) -> list[list[str]]:
    return list(chunks(ids, batch_size))


def patch_parameters(cfg: PatchingCfg) -> dict[str, list[str]]:
    return {"Operation": [cfg.operation], "RebootOption": [cfg.reboot_option]}


def run_patch_batch(ctx: AwsContext, cfg: PatchingCfg, ids: list[str], run_id: str) -> tuple[str, dict[str, Invocation]]:
    """Envia AWS-RunPatchBaseline a un lote y espera el resultado de cada instancia."""
    try:
        cid = send_command(ctx, cfg.document, ids, patch_parameters(cfg),
                           f"aws-patch-orchestrator {run_id}", cfg.command_timeout_seconds)
    except (ClientError, BotoCoreError) as exc:
        return "", {i: Invocation(i, "SendFailed", "", str(exc)) for i in ids}
    return cid, wait_invocations(ctx, cid, ids, cfg.command_timeout_seconds, cfg.poll_seconds)
