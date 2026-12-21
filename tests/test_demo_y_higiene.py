"""La demo corre sin cuenta real y el repo no contiene datos que parezcan reales."""
import os
import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
IGNORAR = {".git", ".venv", "__pycache__", ".pytest_cache", "aws_patch_orchestrator.egg-info"}


def test_la_demo_genera_el_reporte_aunque_haya_un_perfil_real_configurado(tmp_path):
    destino = tmp_path / "reporte.md"
    env = dict(os.environ, AWS_PROFILE="perfil-que-no-existe", AWS_DEFAULT_PROFILE="perfil-que-no-existe")
    codigo = (
        "import sys; from pathlib import Path; sys.path.insert(0, 'examples'); import demo_moto; "
        "sys.exit(demo_moto.main(out=Path(sys.argv[1]), verbose=False))"
    )
    r = subprocess.run([sys.executable, "-c", codigo, str(destino)], cwd=RAIZ, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    md = destino.read_text(encoding="utf-8")
    for esperado in ("`plan`", "`run --apply`", "`verify`", "`cleanup`", "protegida", "omitida", "parchada",
                     "se borraria", "Auditoria de operaciones de escritura: 0 ejecutada(s)"):
        assert esperado in md, esperado
    assert "perfil-que-no-existe" not in md


def _archivos():
    for p in RAIZ.rglob("*"):
        if p.is_file() and not (set(p.relative_to(RAIZ).parts) & IGNORAR) and p.suffix in {".py", ".md", ".yaml", ".yml", ".toml", ".json", ".txt"}:
            yield p


def test_no_hay_cuentas_ni_claves_ni_ips_reales():
    malos = []
    for p in _archivos():
        if p.name == "test_demo_y_higiene.py":
            continue
        texto = p.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r"(?<![0-9a-zA-Z])\d{12}(?![0-9a-zA-Z])", texto):
            if m.group(0) != "123456789012":
                malos.append((p.name, "numero de 12 digitos", m.group(0)))
        for m in re.finditer(r"AK" r"IA[0-9A-Z]{16}", texto):
            malos.append((p.name, "clave de acceso", m.group(0)))
        for m in re.finditer(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", texto):
            malos.append((p.name, "IP", m.group(0)))
    assert malos == []
