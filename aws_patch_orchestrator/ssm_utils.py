"""Envio de comandos SSM y espera de resultados (con timeout y reloj inyectable)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from botocore.exceptions import ClientError

from .context import AwsContext

TERMINAL_OK = {"Success"}
TERMINAL_BAD = {"Failed", "Cancelled", "TimedOut", "Cancelling", "Undeliverable", "Terminated",
                "DeliveryTimedOut", "ExecutionTimedOut", "AccessDenied", "NoInstancesInScope",
                "InvalidPlatform", "ConnectionLost"}
TERMINAL = TERMINAL_OK | TERMINAL_BAD
POLL_TIMEOUT = "PollTimeout"  # estado propio: se agoto la espera de la herramienta


@dataclass
class Invocation:
    instance_id: str
    status: str
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.status in TERMINAL_OK


def chunks(items: list, size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def send_command(ctx: AwsContext, document: str, ids: list[str], parameters: dict[str, list[str]],
                 comment: str, timeout_seconds: int) -> str:
    resp = ctx.ssm.send_command(
        DocumentName=document,
        InstanceIds=ids,
        Parameters=parameters,
        Comment=comment[:99],
        TimeoutSeconds=max(30, int(timeout_seconds)),
    )
    return resp["Command"]["CommandId"]


def wait_invocations(ctx: AwsContext, command_id: str, ids: list[str], timeout_seconds: float,
                     poll_seconds: float) -> dict[str, Invocation]:
    """Espera a que cada instancia tenga un estado terminal. Las que no terminen: PollTimeout."""
    deadline = ctx.monotonic() + timeout_seconds
    done: dict[str, Invocation] = {}
    while True:
        for iid in ids:
            if iid in done:
                continue
            try:
                r: dict[str, Any] = ctx.ssm.get_command_invocation(CommandId=command_id, InstanceId=iid)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "InvocationDoesNotExist":
                    continue  # SSM aun no la registra
                raise
            status = r.get("Status", "")
            if status in TERMINAL:
                done[iid] = Invocation(iid, status, r.get("StandardOutputContent", ""),
                                       r.get("StandardErrorContent", ""))
        if len(done) == len(ids) or ctx.monotonic() >= deadline:
            break
        ctx.sleep(poll_seconds)
    for iid in ids:
        done.setdefault(iid, Invocation(iid, POLL_TIMEOUT, "", "sin estado final dentro del tiempo de espera"))
    return done
