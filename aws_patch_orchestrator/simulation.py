"""Simulacion de SSM y AWS Backup para tests y demo (moto no modela estas partes).

Usa el mismo mecanismo que ``botocore.stub.Stubber``: engancha ``before-parameter-build`` y
``before-call`` en un cliente REAL de botocore. Asi los parametros que envia la herramienta se
validan contra el modelo oficial de la API, pero la respuesta la fabrica una funcion Python con
estado (no una cola fija), lo que permite simular sondeos, fallos y reintentos.
No hace ninguna llamada de red.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import boto3
from botocore.awsrequest import AWSResponse


class FakeAwsError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class FakeClock:
    """Reloj que avanza solo cuando alguien 'duerme': los sondeos con timeout no esperan de verdad."""

    def __init__(self, start: datetime | None = None):
        self.start = start or datetime.now(timezone.utc)
        self.elapsed = 0.0

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.elapsed)

    def monotonic(self) -> float:
        return self.elapsed

    def sleep(self, seconds: float) -> None:
        self.elapsed += seconds

    def advance_days(self, days: float) -> None:
        self.elapsed += days * 86400


def attach(client: Any, handlers: dict[str, Callable[[dict], dict]]) -> None:
    """Hace que las operaciones de `handlers` (nombre de API en CamelCase) las responda Python.
    Si el cliente ya estaba enganchado, los handlers nuevos reemplazan a los anteriores (util para inyectar fallos)."""
    existing = getattr(client, "_sim_handlers", None)
    if existing is not None:
        existing.update(handlers)
        return
    handlers = dict(handlers)
    client._sim_handlers = handlers

    def stash(params, context, **kw):
        context["_sim_params"] = params

    def respond(model, params, context, **kw):
        fn = handlers.get(model.name)
        if fn is None:
            raise AssertionError(f"operacion no simulada: {model.name}")
        try:
            body = fn(context.get("_sim_params", {}))
            status = 200
        except FakeAwsError as exc:
            body, status = {"Error": {"Code": exc.code, "Message": exc.message}}, 400
        body = dict(body)
        body.setdefault("ResponseMetadata", {"HTTPStatusCode": status})
        return AWSResponse(None, status, {}, io.BytesIO(b"")), body

    client.meta.events.register("before-parameter-build.*.*", stash)
    client.meta.events.register_first("before-call.*.*", respond)


def _client(service: str, region: str):
    return boto3.client(service, region_name=region, aws_access_key_id="testing",
                        aws_secret_access_key="testing", aws_session_token="testing")


# ------------------------------------------------------------------ SSM
class FakeSsm:
    """SSM con estado: inventario de instancias administradas, comandos y PatchState."""

    def __init__(self, now: Callable[[], datetime] | None = None, pending_polls: int = 1):
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.pending_polls = pending_polls      # veces que get_command_invocation devuelve InProgress
        self.managed: dict[str, dict] = {}      # id -> {ping, platform}
        self.disk_free_gb: dict[str, float] = {}
        self.patch_result: dict[str, str] = {}  # id -> estado final de RunPatchBaseline (defecto Success)
        self.missing_after: dict[str, int] = {}  # id -> MissingCount tras instalar (defecto 0)
        self.patch_states: dict[str, dict] = {}
        self.commands: dict[str, dict] = {}
        self.sent: list[dict] = []
        self._polls: dict[tuple[str, str], int] = {}
        self._n = 0

    def register(self, instance_id: str, platform: str = "Linux", ping: str = "Online", disk_gb: float = 40.0) -> None:
        self.managed[instance_id] = {"ping": ping, "platform": platform}
        self.disk_free_gb[instance_id] = disk_gb

    def client(self, region: str = "us-east-1"):
        c = _client("ssm", region)
        attach(c, {
            "DescribeInstanceInformation": self._describe_info,
            "SendCommand": self._send,
            "GetCommandInvocation": self._invocation,
            "DescribeInstancePatchStates": self._patch_states,
        })
        return c

    # --- handlers
    def _describe_info(self, p: dict) -> dict:
        wanted = None
        for f in p.get("Filters", []):
            if f["Key"] == "InstanceIds":
                wanted = set(f["Values"])
        rows = []
        for iid, m in self.managed.items():
            if wanted is None or iid in wanted:
                rows.append({"InstanceId": iid, "PingStatus": m["ping"], "PlatformType": m["platform"],
                             "PlatformName": "simulado", "LastPingDateTime": self.now()})
        return {"InstanceInformationList": rows}

    def _send(self, p: dict) -> dict:
        self._n += 1
        cid = f"00000000-0000-0000-0000-{self._n:012d}"
        rec = {"id": cid, "document": p["DocumentName"], "ids": list(p["InstanceIds"]),
               "parameters": p.get("Parameters", {}), "sent_at": self.now()}
        self.commands[cid] = rec
        self.sent.append(rec)
        return {"Command": {"CommandId": cid, "DocumentName": p["DocumentName"], "Status": "Pending"}}

    def _invocation(self, p: dict) -> dict:
        cid, iid = p["CommandId"], p["InstanceId"]
        cmd = self.commands.get(cid)
        if cmd is None or iid not in cmd["ids"]:
            raise FakeAwsError("InvocationDoesNotExist", "no existe la invocacion")
        n = self._polls.get((cid, iid), 0)
        self._polls[(cid, iid)] = n + 1
        if n < self.pending_polls:
            return {"CommandId": cid, "InstanceId": iid, "Status": "InProgress", "StandardOutputContent": ""}
        doc = cmd["document"]
        if doc == "AWS-RunPatchBaseline":
            status = self.patch_result.get(iid, "Success")
            if status == "Success":
                self.patch_states[iid] = {
                    "InstanceId": iid, "PatchGroup": "simulado", "BaselineId": "pb-simulado",
                    "OperationStartTime": cmd["sent_at"], "OperationEndTime": self.now(), "Operation": "Install",
                    "MissingCount": self.missing_after.get(iid, 0), "FailedCount": 0,
                    "InstalledCount": 3, "InstalledPendingRebootCount": 0,
                    "SnapshotId": "snap-simulado", "InstalledOtherCount": 0, "NotApplicableCount": 0,
                }
            return {"CommandId": cid, "InstanceId": iid, "Status": status, "StandardOutputContent": "Patch baseline simulado",
                    "StandardErrorContent": "" if status == "Success" else "error simulado"}
        return {"CommandId": cid, "InstanceId": iid, "Status": "Success",
                "StandardOutputContent": f"FREE_GB={self.disk_free_gb.get(iid, 40.0):g}\n"}

    def _patch_states(self, p: dict) -> dict:
        return {"InstancePatchStates": [self.patch_states[i] for i in p["InstanceIds"] if i in self.patch_states]}


# ------------------------------------------------------------------ AWS Backup
class FakeBackup:
    """AWS Backup: planes con selecciones (por ARN o por etiqueta)."""

    def __init__(self):
        self.plans: list[dict] = []

    def add_plan(self, name: str, *, resources: list[str] | None = None, tags: dict[str, str] | None = None,
                 not_resources: list[str] | None = None) -> None:
        pid = f"plan-{len(self.plans) + 1}"
        sel: dict[str, Any] = {"SelectionName": f"{name}-seleccion", "IamRoleArn": "role-simulado"}
        if resources:
            sel["Resources"] = resources
        if not_resources:
            sel["NotResources"] = not_resources
        if tags:
            sel["ListOfTags"] = [{"ConditionType": "STRINGEQUALS", "ConditionKey": k, "ConditionValue": v}
                                 for k, v in tags.items()]
        self.plans.append({"id": pid, "name": name, "selection_id": f"sel-{pid}", "selection": sel})

    def client(self, region: str = "us-east-1"):
        c = _client("backup", region)
        attach(c, {
            "ListBackupPlans": lambda p: {"BackupPlansList": [
                {"BackupPlanId": x["id"], "BackupPlanName": x["name"]} for x in self.plans]},
            "ListBackupSelections": lambda p: {"BackupSelectionsList": [
                {"SelectionId": x["selection_id"], "SelectionName": x["selection"]["SelectionName"],
                 "BackupPlanId": x["id"]} for x in self.plans if x["id"] == p["BackupPlanId"]]},
            "GetBackupSelection": self._get_selection,
        })
        return c

    def _get_selection(self, p: dict) -> dict:
        for x in self.plans:
            if x["id"] == p["BackupPlanId"] and x["selection_id"] == p["SelectionId"]:
                return {"BackupSelection": x["selection"], "SelectionId": x["selection_id"], "BackupPlanId": x["id"]}
        raise FakeAwsError("ResourceNotFoundException", "seleccion inexistente")
