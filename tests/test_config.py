"""Validacion de la configuracion (codigo de salida 3 cuando es invalida)."""
from pathlib import Path

import pytest

from aws_patch_orchestrator.config import ConfigError, build_config, load_config, select_envs

RAIZ = Path(__file__).resolve().parent.parent


def minimo(**env):
    body = {"targets": {"tags": {"Patch:Group": "monthly"}}}
    body.update(env)
    return {"environments": {"prod": body}}


def test_el_ejemplo_del_repo_es_valido():
    cfg = load_config(RAIZ / "config.example.yaml")
    assert set(cfg.environments) == {"prod", "staging"}
    prod, stg = cfg.environments["prod"], cfg.environments["staging"]
    assert prod.patching.batch_size == 3 and stg.patching.batch_size == 10
    assert stg.region == "us-west-2" and prod.region == "us-east-1"
    assert stg.patching.reboot_option == "NoReboot" and prod.patching.reboot_option == "RebootIfNeeded"
    # `defaults:` llega a todos los entornos
    assert prod.protection.asg_patterns == stg.protection.asg_patterns == ["payments-*"]


def test_valores_de_fabrica():
    env = build_config(minimo()).environments["prod"]
    assert env.protection.tag_key == "Patch:Protected" and env.protection.tag_value == "true"
    assert env.patching.batch_size == 5 and env.patching.max_errors == 1
    assert env.backup.no_reboot is True and env.profile is None


def test_capas_defaults_y_entorno():
    raw = {"defaults": {"patching": {"batch_size": 7, "max_errors": 2}},
           "environments": {"a": {"targets": {"asg_names": ["x"]}},
                            "b": {"targets": {"asg_names": ["x"]}, "patching": {"batch_size": 1}}}}
    cfg = build_config(raw)
    assert (cfg.environments["a"].patching.batch_size, cfg.environments["a"].patching.max_errors) == (7, 2)
    assert (cfg.environments["b"].patching.batch_size, cfg.environments["b"].patching.max_errors) == (1, 2)


@pytest.mark.parametrize("raw,fragmento", [
    ({"environments": {"p": {}}}, "targets"),                                                   # sin objetivos
    ({"environments": {"p": {"targets": {}}}}, "targets"),
    ({}, "environments"),
    ({"environments": {}}, "environments"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patching": {"batch_size": 0}}}}, "batch_size"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patching": {"batch_size": "tres"}}}}, "batch_size"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patching": {"max_errors": -1}}}}, "max_errors"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patching": {"reboot_option": "Siempre"}}}}, "reboot_option"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patching": {"operation": "Borrar"}}}}, "operation"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "protection": {"tag_key": ""}}}}, "tag_key"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "backup": {"retention_days": 0}}}}, "retention_days"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "cleanup": {"older_than_days": 0}}}}, "older_than_days"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "tool_tag": {"key": "", "value": "x"}}}}, "tool_tag"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patchin": {}}}}, "desconocidas"),   # error de tipeo
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}, "patching": {"batchsize": 2}}}}, "desconocidas"),
    ({"environments": {"p": {"targets": {"tags": {"a": "b"}}}}, "extra": 1}, "desconocidas"),
    ([], "mapa"),
])
def test_configuraciones_invalidas(raw, fragmento):
    with pytest.raises(ConfigError) as exc:
        build_config(raw)
    assert fragmento in str(exc.value)


def test_archivo_inexistente_y_yaml_roto(tmp_path):
    with pytest.raises(ConfigError, match="no existe"):
        load_config(tmp_path / "no-esta.yaml")
    malo = tmp_path / "malo.yaml"
    malo.write_text("a: [sin cerrar", encoding="utf-8")
    with pytest.raises(ConfigError, match="YAML invalido"):
        load_config(malo)


def test_select_envs():
    cfg = build_config({"environments": {"a": {"targets": {"asg_names": ["x"]}}, "b": {"targets": {"asg_names": ["y"]}}}})
    assert [e.name for e in select_envs(cfg, None)] == ["a", "b"]
    assert [e.name for e in select_envs(cfg, ["b"])] == ["b"]
    with pytest.raises(ConfigError, match="inexistente"):
        select_envs(cfg, ["c"])


def test_el_resumen_de_la_corrida_no_incluye_el_perfil():
    env = build_config(minimo(profile="mi-perfil-secreto")).environments["prod"]
    assert "mi-perfil-secreto" not in str(env.summary())
