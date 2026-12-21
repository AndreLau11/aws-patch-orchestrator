"""CLI, codigos de salida (0 ok, 1 fallos, 2 omitidas, 3 config invalida) y reportes."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from botocore.exceptions import NoCredentialsError

from aws_patch_orchestrator.cli import main
from aws_patch_orchestrator.models import EnvReport
from aws_patch_orchestrator.report import render_markdown

CONFIG = """
output_dir: {out}
environments:
  test:
    region: us-east-1
    targets: {{tags: {{"Patch:Group": monthly}}}}
    precheck: {{poll_seconds: 1}}
    backup: {{poll_seconds: 1}}
    patching: {{batch_size: 2, max_errors: 1, poll_seconds: 1}}
    verify: {{poll_seconds: 1, wait_online_seconds: 30}}
"""


@pytest.fixture
def cfg(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text(CONFIG.format(out=(tmp_path / "reports").as_posix()), encoding="utf-8")
    return p


def run_cli(world, capsys, *argv):
    factory = lambda env, apply: world.ctx(apply)  # noqa: E731
    code = main(list(argv), context_factory=factory)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_plan_exit_0_y_no_escribe(world, cfg, capsys):
    world.add_instance("web-01")
    code, out, err = run_cli(world, capsys, "plan", "--config", str(cfg), "--no-files")
    assert code == 0
    assert "SIMULACRO" in out and "se parcharia" in out
    assert world.owned_images() == [] and world.ssm_fake.sent == []


def test_run_sin_apply_es_simulacro(world, cfg, capsys):
    world.add_instance("web-01")
    code, out, _ = run_cli(world, capsys, "run", "--config", str(cfg), "--no-files")
    assert code == 0 and "SIMULACRO" in out
    assert world.owned_images() == [] and world.patch_commands() == []


def test_run_apply_exit_0_y_parcha(world, cfg, capsys):
    world.add_instance("web-01")
    code, out, _ = run_cli(world, capsys, "run", "--config", str(cfg), "--apply", "--no-files")
    assert code == 0 and "APPLY" in out and "parchada" in out
    assert len(world.owned_images()) == 1 and len(world.patch_commands()) == 1


def test_exit_1_si_hay_fallos(world, cfg, capsys):
    a = world.add_instance("web-01")
    world.ssm_fake.patch_result[a] = "Failed"
    code, out, _ = run_cli(world, capsys, "run", "--config", str(cfg), "--apply", "--no-files")
    assert code == 1 and "FALLO" in out


def test_exit_2_si_hay_omitidas_sin_fallos(world, cfg, capsys):
    world.add_instance("web-01")
    world.add_instance("web-02", ssm=False)
    code, out, _ = run_cli(world, capsys, "plan", "--config", str(cfg), "--no-files")
    assert code == 2 and "omitida" in out


def test_fallo_tiene_prioridad_sobre_omitida(world, cfg, capsys):
    a = world.add_instance("web-01")
    world.add_instance("web-02", ssm=False)
    world.ssm_fake.patch_result[a] = "Failed"
    code, _, _ = run_cli(world, capsys, "run", "--config", str(cfg), "--apply", "--no-files")
    assert code == 1


def test_exit_3_config_invalida(world, tmp_path, capsys):
    malo = tmp_path / "malo.yaml"
    malo.write_text("environments:\n  x:\n    targets: {}\n", encoding="utf-8")
    code, _, err = run_cli(world, capsys, "plan", "--config", str(malo))
    assert code == 3 and "configuracion invalida" in err


def test_exit_3_config_inexistente(world, tmp_path, capsys):
    code, _, err = run_cli(world, capsys, "plan", "--config", str(tmp_path / "no-esta.yaml"))
    assert code == 3


def test_exit_3_entorno_inexistente(world, cfg, capsys):
    code, _, err = run_cli(world, capsys, "plan", "--config", str(cfg), "--env", "fantasma")
    assert code == 3 and "inexistente" in err


@pytest.mark.parametrize("cmd", ["plan", "verify"])
def test_apply_no_se_acepta_en_comandos_de_solo_lectura(world, cfg, capsys, cmd):
    world.add_instance("web-01")
    code, _, err = run_cli(world, capsys, cmd, "--config", str(cfg), "--apply")
    assert code == 3 and "--apply solo aplica" in err
    assert world.owned_images() == []


def test_formato_json(world, cfg, capsys):
    world.add_instance("web-01")
    code, out, _ = run_cli(world, capsys, "plan", "--config", str(cfg), "--format", "json", "--no-files")
    data = json.loads(out)
    assert code == 0 and data["exit_code"] == 0
    env = data["environments"][0]
    assert env["mode"] == "dry-run" and env["counts"] == {"would_patch": 1} and env["writes_executed"] == 0


def test_guarda_md_y_json_en_out(world, cfg, tmp_path, capsys):
    world.add_instance("web-01")
    destino = tmp_path / "salida"
    code, _, err = run_cli(world, capsys, "plan", "--config", str(cfg), "--out", str(destino))
    archivos = sorted(p.name for p in destino.iterdir())
    assert len(archivos) == 2 and archivos[0].endswith(".json") and archivos[1].endswith(".md")
    assert all(a.startswith("test_plan_dry-run_") for a in archivos)
    assert "reporte guardado" in err


def test_verify_lee_el_ultimo_run_apply(world, cfg, tmp_path, capsys):
    world.add_instance("web-01")
    destino = tmp_path / "salida"
    assert run_cli(world, capsys, "run", "--config", str(cfg), "--apply", "--out", str(destino))[0] == 0
    code, out, _ = run_cli(world, capsys, "verify", "--config", str(cfg), "--out", str(destino), "--no-files")
    assert code == 0 and "verificada" in out


def test_cleanup_por_cli_simulacro(world, cfg, capsys):
    world.add_instance("web-01")
    code, out, _ = run_cli(world, capsys, "cleanup", "--config", str(cfg), "--no-files")
    assert code == 0 and "SIMULACRO" in out


def test_credenciales_ausentes_es_fallo_del_entorno_no_un_crash(cfg, capsys):
    def sin_credenciales(env, apply):
        raise NoCredentialsError()
    code = main(["plan", "--config", str(cfg), "--no-files"], context_factory=sin_credenciales)
    out = capsys.readouterr().out
    assert code == 1 and "no se pudo iniciar sesion" in out


def test_varios_entornos_y_filtro(world, tmp_path, capsys):
    p = tmp_path / "c.yaml"
    p.write_text("""
environments:
  a: {targets: {tags: {"Patch:Group": monthly}}, precheck: {poll_seconds: 1}}
  b: {targets: {tags: {"Patch:Group": otro}}, precheck: {poll_seconds: 1}}
""", encoding="utf-8")
    world.add_instance("web-01")
    code, out, _ = run_cli(world, capsys, "plan", "--config", str(p), "--no-files")
    assert "## 🟢 a" in out and "## 🟢 b" in out
    code, out, _ = run_cli(world, capsys, "plan", "--config", str(p), "--env", "a", "--no-files")
    assert "## 🟢 a" in out and "## 🟢 b" not in out


def test_modulo_ejecutable_con_python_m_muestra_la_ayuda():
    r = subprocess.run([sys.executable, "-m", "aws_patch_orchestrator", "--help"], capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parent.parent)
    assert r.returncode == 0 and "SIMULACRO" in r.stdout


def test_reporte_markdown_tiene_frontmatter_y_auditoria(world):
    from aws_patch_orchestrator.orchestrator import run_env
    from conftest import make_env
    world.add_instance("web-01")
    rep = run_env(world.ctx(apply=True), make_env())
    md = render_markdown([rep])
    assert md.startswith("---\n") and "mode: apply" in md and "exit_code: 0" in md
    assert "### Respaldos AMI" in md and "### Verificacion" in md
    assert "escritura" in md and isinstance(rep, EnvReport)
