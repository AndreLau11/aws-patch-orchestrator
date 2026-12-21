"""Carga y validacion de la configuracion (YAML en capas: defaults < defaults: < entorno)."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    """Configuracion invalida (codigo de salida 3)."""


REBOOT_OPTIONS = ("RebootIfNeeded", "NoReboot")
OPERATIONS = ("Install", "Scan")


@dataclass
class TargetsCfg:
    tags: dict[str, str] = field(default_factory=dict)
    instance_ids: list[str] = field(default_factory=list)
    asg_names: list[str] = field(default_factory=list)


@dataclass
class ProtectionCfg:
    tag_key: str = "Patch:Protected"
    tag_value: str = "true"
    name_patterns: list[str] = field(default_factory=list)
    id_patterns: list[str] = field(default_factory=list)
    asg_patterns: list[str] = field(default_factory=list)


@dataclass
class PrecheckCfg:
    check_disk: bool = True
    min_free_gb_linux: float = 2.0
    min_free_gb_windows: float = 10.0
    require_backup_plan: bool = True
    command_timeout_seconds: int = 180
    poll_seconds: float = 5.0


@dataclass
class BackupCfg:
    no_reboot: bool = True
    retention_days: int = 7
    name_prefix: str = "apo-prepatch"
    wait_timeout_seconds: int = 3600
    poll_seconds: float = 15.0


@dataclass
class PatchingCfg:
    batch_size: int = 5
    max_errors: int = 1
    document: str = "AWS-RunPatchBaseline"
    operation: str = "Install"
    reboot_option: str = "RebootIfNeeded"
    command_timeout_seconds: int = 3600
    poll_seconds: float = 15.0


@dataclass
class VerifyCfg:
    wait_online_seconds: int = 900
    poll_seconds: float = 15.0
    max_missing: int = 0
    fail_on_pending_reboot: bool = False


@dataclass
class CleanupCfg:
    older_than_days: int = 30
    keep_latest_per_instance: int = 1


@dataclass
class ToolTagCfg:
    key: str = "ManagedBy"
    value: str = "aws-patch-orchestrator"


@dataclass
class EnvConfig:
    name: str = ""
    profile: str | None = None
    region: str = "us-east-1"
    targets: TargetsCfg = field(default_factory=TargetsCfg)
    protection: ProtectionCfg = field(default_factory=ProtectionCfg)
    precheck: PrecheckCfg = field(default_factory=PrecheckCfg)
    backup: BackupCfg = field(default_factory=BackupCfg)
    patching: PatchingCfg = field(default_factory=PatchingCfg)
    verify: VerifyCfg = field(default_factory=VerifyCfg)
    cleanup: CleanupCfg = field(default_factory=CleanupCfg)
    tool_tag: ToolTagCfg = field(default_factory=ToolTagCfg)

    def summary(self) -> dict[str, Any]:
        """Valores que importan para auditar una corrida (sin perfiles ni nada sensible)."""
        return {
            "region": self.region,
            "batch_size": self.patching.batch_size,
            "max_errors": self.patching.max_errors,
            "reboot_option": self.patching.reboot_option,
            "operation": self.patching.operation,
            "ami_no_reboot": self.backup.no_reboot,
            "protection_tag": f"{self.protection.tag_key}={self.protection.tag_value}",
            "cleanup_older_than_days": self.cleanup.older_than_days,
            "cleanup_keep_latest": self.cleanup.keep_latest_per_instance,
            "protection_patterns": len(self.protection.name_patterns)
            + len(self.protection.id_patterns)
            + len(self.protection.asg_patterns),
        }


@dataclass
class Config:
    environments: dict[str, EnvConfig]
    output_dir: str = "reports"


_SECTIONS = {
    "targets": TargetsCfg,
    "protection": ProtectionCfg,
    "precheck": PrecheckCfg,
    "backup": BackupCfg,
    "patching": PatchingCfg,
    "verify": VerifyCfg,
    "cleanup": CleanupCfg,
    "tool_tag": ToolTagCfg,
}
_SCALARS = ("profile", "region")


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _build_section(cls, data: Any, where: str):
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError(f"{where}: se esperaba un mapa, llego {type(data).__name__}")
    known = {f.name for f in fields(cls)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(f"{where}: claves desconocidas {unknown} (validas: {sorted(known)})")
    return cls(**data)


def _validate(env: EnvConfig) -> None:
    w = f"entorno '{env.name}'"
    t = env.targets
    if not (t.tags or t.instance_ids or t.asg_names):
        raise ConfigError(f"{w}: 'targets' vacio. Define tags, instance_ids o asg_names "
                          "(la herramienta nunca selecciona 'todo' por omision)")
    if not isinstance(t.tags, dict) or not all(isinstance(k, str) for k in t.tags):
        raise ConfigError(f"{w}: targets.tags debe ser un mapa clave: valor")
    if not env.protection.tag_key:
        raise ConfigError(f"{w}: protection.tag_key no puede estar vacio")
    p = env.patching
    if not isinstance(p.batch_size, int) or isinstance(p.batch_size, bool) or p.batch_size < 1:
        raise ConfigError(f"{w}: patching.batch_size debe ser un entero >= 1")
    if not isinstance(p.max_errors, int) or isinstance(p.max_errors, bool) or p.max_errors < 0:
        raise ConfigError(f"{w}: patching.max_errors debe ser un entero >= 0")
    if p.reboot_option not in REBOOT_OPTIONS:
        raise ConfigError(f"{w}: patching.reboot_option debe ser uno de {REBOOT_OPTIONS}")
    if p.operation not in OPERATIONS:
        raise ConfigError(f"{w}: patching.operation debe ser uno de {OPERATIONS}")
    if env.backup.retention_days < 1:
        raise ConfigError(f"{w}: backup.retention_days debe ser >= 1")
    if env.cleanup.older_than_days < 1:
        raise ConfigError(f"{w}: cleanup.older_than_days debe ser >= 1")
    if env.cleanup.keep_latest_per_instance < 0:
        raise ConfigError(f"{w}: cleanup.keep_latest_per_instance debe ser >= 0")
    if not env.tool_tag.key or not env.tool_tag.value:
        raise ConfigError(f"{w}: tool_tag.key y tool_tag.value son obligatorios "
                          "(identifican lo que la herramienta crea)")
    for name, v in (("precheck.command_timeout_seconds", env.precheck.command_timeout_seconds),
                    ("patching.command_timeout_seconds", p.command_timeout_seconds),
                    ("backup.wait_timeout_seconds", env.backup.wait_timeout_seconds)):
        if v < 30:
            raise ConfigError(f"{w}: {name} debe ser >= 30")


def build_config(raw: dict[str, Any]) -> Config:
    if not isinstance(raw, dict):
        raise ConfigError("el archivo de configuracion debe ser un mapa YAML")
    unknown = sorted(set(raw) - {"defaults", "environments", "output_dir"})
    if unknown:
        raise ConfigError(f"claves de nivel superior desconocidas: {unknown}")
    envs_raw = raw.get("environments")
    if not isinstance(envs_raw, dict) or not envs_raw:
        raise ConfigError("falta 'environments' (al menos un entorno)")
    defaults = raw.get("defaults") or {}
    envs: dict[str, EnvConfig] = {}
    for name, body in envs_raw.items():
        merged = _merge(defaults, body or {})
        unknown = sorted(set(merged) - set(_SECTIONS) - set(_SCALARS))
        if unknown:
            raise ConfigError(f"entorno '{name}': claves desconocidas {unknown}")
        kwargs: dict[str, Any] = {"name": str(name)}
        for s in _SCALARS:
            if s in merged and merged[s] is not None:
                kwargs[s] = merged[s]
        for sec, cls in _SECTIONS.items():
            kwargs[sec] = _build_section(cls, merged.get(sec), f"entorno '{name}'.{sec}")
        env = EnvConfig(**kwargs)
        _validate(env)
        envs[str(name)] = env
    return Config(environments=envs, output_dir=str(raw.get("output_dir", "reports")))


def load_config(path: str | Path) -> Config:
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"no existe el archivo de configuracion: {p}")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML invalido en {p}: {exc}") from exc
    return build_config(raw)


def select_envs(cfg: Config, wanted: list[str] | None) -> list[EnvConfig]:
    if not wanted:
        return list(cfg.environments.values())
    missing = [w for w in wanted if w not in cfg.environments]
    if missing:
        raise ConfigError(f"entorno(s) inexistente(s): {missing}; disponibles: {sorted(cfg.environments)}")
    return [cfg.environments[w] for w in wanted]
