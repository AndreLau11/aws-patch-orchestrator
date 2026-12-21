"""Modelos de datos compartidos por todas las etapas."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

# Estados finales por instancia
PROTECTED = "protected"      # excluida a proposito (etiqueta o patron de proteccion)
SKIPPED = "skipped"          # la revision previa fallo: no se parcha
WOULD_PATCH = "would_patch"  # simulacro: cumple todo y se parcharia
PATCHED = "patched"          # parchada y verificada
FAILED = "failed"            # fallo el respaldo, el parche o la verificacion
NOT_STARTED = "not_started"  # se detuvo el despliegue por superar el umbral de errores

# Resultado de un chequeo individual
OK = "ok"
FAIL = "fail"
SKIP = "skipped"


@dataclass
class Instance:
    id: str
    name: str = ""
    state: str = "unknown"
    platform: str = "unknown"          # linux | windows | unknown
    asg: str = ""
    tags: dict[str, str] = field(default_factory=dict)
    account: str = ""
    image_id: str = ""


@dataclass
class Check:
    name: str
    status: str                        # ok | fail | skipped
    detail: str = ""


@dataclass
class InstanceRecord:
    """Estado acumulado de una instancia a lo largo de toda la corrida."""
    id: str
    name: str = ""
    platform: str = "unknown"
    asg: str = ""
    status: str = ""
    stage: str = ""                    # select | precheck | backup | patch | verify
    reason: str = ""
    prechecks: list[Check] = field(default_factory=list)
    batch: int | None = None
    ami_id: str = ""
    ami_name: str = ""
    command_id: str = ""
    command_status: str = ""
    verification: list[Check] = field(default_factory=list)

    def set(self, status: str, stage: str, reason: str = "") -> None:
        self.status, self.stage, self.reason = status, stage, reason


@dataclass
class BatchSummary:
    number: int
    instance_ids: list[str]
    failures: int = 0
    cumulative_failures: int = 0
    note: str = ""


@dataclass
class CleanupRow:
    ami_id: str
    name: str
    created: str
    age_days: int
    source_instance: str
    snapshots: list[str]
    action: str                         # delete | keep
    reason: str
    result: str = ""                    # would_delete | deleted | error | kept


@dataclass
class EnvReport:
    env: str
    command: str                        # plan | run | verify | cleanup
    apply: bool
    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    region: str = ""
    records: list[InstanceRecord] = field(default_factory=list)
    batches: list[BatchSummary] = field(default_factory=list)
    cleanup: list[CleanupRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    writes_executed: int = 0
    writes_blocked: int = 0
    settings: dict[str, Any] = field(default_factory=dict)

    @property
    def mode(self) -> str:
        return "apply" if self.apply else "dry-run"

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.records:
            out[r.status] = out.get(r.status, 0) + 1
        return out

    def exit_code(self) -> int:
        """0 ok, 1 fallos, 2 omitidas (3 = config invalida, lo decide la CLI)."""
        c = self.counts()
        failed_rows = [r for r in self.cleanup if r.result == "error"]
        if self.errors or c.get(FAILED) or c.get(NOT_STARTED) or failed_rows:
            return 1
        if c.get(SKIPPED):
            return 2
        return 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["mode"] = self.mode
        d["counts"] = self.counts()
        d["exit_code"] = self.exit_code()
        for k in ("started_at", "finished_at"):
            v = getattr(self, k)
            d[k] = v.isoformat() if v else None
        return d


def combine_exit(codes: list[int]) -> int:
    """Gravedad: 1 (fallos) > 2 (omitidas) > 0."""
    if 1 in codes:
        return 1
    if 2 in codes:
        return 2
    return 0
