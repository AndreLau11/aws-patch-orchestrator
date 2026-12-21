"""Cliente envuelto que impone el modo simulacro.

Doble candado:
  1. Lecturas (describe_/list_/get_) siempre pasan.
  2. Escrituras: solo las de la lista cerrada ``ALLOWED_WRITES`` y solo con ``apply=True``.
     En simulacro se bloquean con ``WriteBlocked``; en modo apply, cualquier operacion
     que no este en la lista tambien se rechaza (la herramienta no puede hacer otra cosa).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

READ_PREFIXES = ("describe_", "list_", "get_")

# Lista cerrada de escrituras que la herramienta necesita (servicio, operacion).
ALLOWED_WRITES = frozenset({
    ("ec2", "create_image"),        # respaldo AMI antes de parchar
    ("ec2", "create_tags"),         # etiquetar los snapshots de ese respaldo
    ("ec2", "deregister_image"),    # limpieza de AMIs propias
    ("ec2", "delete_snapshot"),     # limpieza de snapshots de esas AMIs
    ("ssm", "send_command"),        # disco (solo lectura) y AWS-RunPatchBaseline
})

# Cosas del cliente que no llaman a la API.
_PASSTHROUGH = {"meta", "exceptions", "can_paginate", "get_waiter", "waiter_names", "close"}


class WriteBlocked(RuntimeError):
    """Se intento una escritura no permitida (simulacro o fuera de la lista cerrada)."""


@dataclass
class AuditLog:
    """Registro de lo que se llamo: sirve de evidencia en el reporte y en los tests."""
    entries: list[tuple[str, str, str]] = field(default_factory=list)  # (servicio, operacion, read|write|blocked)

    def add(self, service: str, op: str, kind: str) -> None:
        self.entries.append((service, op, kind))

    def count(self, kind: str) -> int:
        return sum(1 for _, _, k in self.entries if k == kind)

    def ops(self, kind: str) -> list[str]:
        return [f"{s}.{o}" for s, o, k in self.entries if k == kind]


def is_read_operation(name: str) -> bool:
    return name.startswith(READ_PREFIXES)


def _snake(camel: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", camel).lower()


class _GuardedPaginator:
    def __init__(self, inner, audit: AuditLog, service: str, op: str):
        self._inner, self._audit, self._service, self._op = inner, audit, service, op

    def paginate(self, *args, **kwargs):
        self._audit.add(self._service, self._op, "read")
        return self._inner.paginate(*args, **kwargs)


class GuardedClient:
    """Envuelve un cliente boto3. Todo acceso a una operacion pasa por aqui."""

    def __init__(self, client: Any, service: str, apply: bool, audit: AuditLog | None = None):
        object.__setattr__(self, "_client", client)
        object.__setattr__(self, "_service", service)
        object.__setattr__(self, "_apply", apply)
        object.__setattr__(self, "_audit", audit if audit is not None else AuditLog())

    @property
    def audit(self) -> AuditLog:
        return self._audit

    @property
    def apply(self) -> bool:
        return self._apply

    def get_paginator(self, operation_name: str):
        if not is_read_operation(_snake(operation_name) if operation_name[0].isupper() else operation_name):
            self._audit.add(self._service, operation_name, "blocked")
            raise WriteBlocked(f"paginador de una operacion que no es de lectura: {self._service}.{operation_name}")
        return _GuardedPaginator(self._client.get_paginator(operation_name), self._audit, self._service, operation_name)

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        attr = getattr(self._client, name)
        if name in _PASSTHROUGH or not callable(attr):
            return attr
        svc = self._service
        if is_read_operation(name):
            def read_call(*args, **kwargs):
                self._audit.add(svc, name, "read")
                return attr(*args, **kwargs)
            return read_call
        if (svc, name) not in ALLOWED_WRITES:
            self._audit.add(svc, name, "blocked")
            raise WriteBlocked(f"operacion no permitida por la herramienta: {svc}.{name}")
        if not self._apply:
            self._audit.add(svc, name, "blocked")
            raise WriteBlocked(f"simulacro: escritura bloqueada ({svc}.{name}); usa --apply para ejecutarla")

        def write_call(*args, **kwargs):
            self._audit.add(svc, name, "write")
            return attr(*args, **kwargs)
        return write_call

    def __setattr__(self, name, value):  # el envoltorio es inmutable
        raise AttributeError("GuardedClient es de solo lectura")


# Guardia para los scripts que se mandan por SSM solo para MEDIR (nunca cambian nada).
_FORBIDDEN_IN_READ_SCRIPTS = (
    r"\brm\b", r"\bmv\b", r"\bcp\b", r"\btee\b", r"\bdd\b", r"\bchmod\b", r"\bchown\b", r"\bkill\b",
    r"\breboot\b", r"\bshutdown\b", r"\bsystemctl\b", r"\bsed\s+-i", r"\bmkfs", r"\bformat\b",
    r"\b(yum|dnf|apt|apt-get)\s+(-\S+\s+)*(install|remove|update|upgrade|erase)\b",
    r"Remove-Item", r"Set-Content", r"Add-Content", r"Out-File", r"Restart-Computer", r"Stop-Service",
    r"Set-ItemProperty", r"New-Item", r"Install-", r"Uninstall-", r">",
)


def assert_read_only_script(text: str) -> None:
    for pat in _FORBIDDEN_IN_READ_SCRIPTS:
        if re.search(pat, text, flags=re.IGNORECASE):
            raise WriteBlocked(f"el script de lectura contiene un patron no permitido: {pat}")
