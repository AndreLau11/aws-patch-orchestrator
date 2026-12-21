"""Contexto AWS: clientes envueltos + reloj inyectable (para tests y demo sin esperas reales)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .guard import AuditLog, GuardedClient


@dataclass
class AwsContext:
    ec2: Any
    ssm: Any
    autoscaling: Any
    backup: Any
    apply: bool = False
    region: str = "us-east-1"
    partition: str = "aws"
    audit: AuditLog = field(default_factory=AuditLog)
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic

    @classmethod
    def from_clients(cls, raw: dict[str, Any], apply: bool, region: str = "us-east-1", **kw) -> "AwsContext":
        """Envuelve clientes ya creados (los de moto/fakes en tests) en GuardedClient."""
        audit = AuditLog()
        wrapped = {svc: GuardedClient(raw[svc], svc, apply, audit) for svc in ("ec2", "ssm", "autoscaling", "backup")}
        return cls(apply=apply, region=region, audit=audit, **wrapped, **kw)

    def instance_arn(self, account: str, instance_id: str) -> str:
        return f"arn:{self.partition}:ec2:{self.region}:{account}:instance/{instance_id}"


def build_context(profile: str | None, region: str, apply: bool) -> AwsContext:
    """Crea los clientes reales con boto3 (perfil opcional) y los envuelve."""
    import boto3
    from botocore.config import Config as BotoConfig

    session = boto3.Session(profile_name=profile, region_name=region) if profile else boto3.Session(region_name=region)
    cfg = BotoConfig(retries={"max_attempts": 8, "mode": "standard"}, connect_timeout=10, read_timeout=60)
    raw = {svc: session.client(svc, config=cfg) for svc in ("ec2", "ssm", "autoscaling", "backup")}
    partition = session.get_partition_for_region(region) if hasattr(session, "get_partition_for_region") else "aws"
    return AwsContext.from_clients(raw, apply=apply, region=region, partition=partition)
