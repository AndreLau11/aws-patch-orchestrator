"""Seleccion de objetivos y lista de protegidas."""
from aws_patch_orchestrator.config import ProtectionCfg, TargetsCfg
from aws_patch_orchestrator.orchestrator import run_env
from aws_patch_orchestrator.targets import protection_reason, select_targets
from conftest import make_env

PROT = ProtectionCfg()


def ids(instances):
    return {i.id for i in instances}


def test_seleccion_por_etiqueta(world):
    a = world.add_instance("web-01")
    world.add_instance("otra", tags={"Patch:Group": "otro"})
    sel = select_targets(world.ctx(), TargetsCfg(tags={"Patch:Group": "monthly"}), PROT)
    assert ids(sel.targets) == {a}


def test_seleccion_por_ids(world):
    a = world.add_instance("web-01")
    b = world.add_instance("web-02", tags={"Patch:Group": "otro"})
    sel = select_targets(world.ctx(), TargetsCfg(instance_ids=[b]), PROT)
    assert ids(sel.targets) == {b} and a not in ids(sel.targets)


def test_id_inexistente_se_reporta(world):
    sel = select_targets(world.ctx(), TargetsCfg(instance_ids=["i-00000000000000000"]), PROT)
    assert sel.targets == [] and sel.missing_ids == ["i-00000000000000000"]


def test_seleccion_por_asg(world):
    miembros = world.add_asg("worker-asg", size=2)
    world.add_instance("suelta")
    sel = select_targets(world.ctx(), TargetsCfg(asg_names=["worker-asg"]), PROT)
    assert ids(sel.targets) == set(miembros)
    assert all(i.asg == "worker-asg" for i in sel.targets)


def test_asg_inexistente_se_reporta(world):
    sel = select_targets(world.ctx(), TargetsCfg(asg_names=["no-existe-asg"]), PROT)
    assert "asg:no-existe-asg" in sel.missing_ids


def test_instancias_terminadas_no_se_seleccionan(world):
    a = world.add_instance("web-01")
    world.ec2.terminate_instances(InstanceIds=[a])
    assert select_targets(world.ctx(), TargetsCfg(tags={"Patch:Group": "monthly"}), PROT).targets == []


# ------------------------------------------------------------------ protegidas
def test_protegida_por_etiqueta_aunque_coincida_con_el_objetivo(world):
    ok = world.add_instance("web-01")
    prot = world.add_instance("db-01", tags={"Patch:Protected": "true"})
    sel = select_targets(world.ctx(), TargetsCfg(tags={"Patch:Group": "monthly"}), PROT)
    assert ids(sel.targets) == {ok}
    assert [i.id for i, _ in sel.protected] == [prot]
    assert "Patch:Protected=true" in sel.protected[0][1]


def test_protegida_aunque_se_pida_por_id_explicito(world):
    prot = world.add_instance("db-01", tags={"Patch:Protected": "TRUE"})  # mayusculas: igual
    sel = select_targets(world.ctx(), TargetsCfg(instance_ids=[prot]), PROT)
    assert sel.targets == [] and ids(i for i, _ in sel.protected) == {prot}


def test_etiqueta_de_proteccion_con_otro_valor_no_protege(world):
    a = world.add_instance("web-01", tags={"Patch:Protected": "false"})
    sel = select_targets(world.ctx(), TargetsCfg(tags={"Patch:Group": "monthly"}), PROT)
    assert ids(sel.targets) == {a}


def test_protegida_por_patron_de_nombre(world):
    world.add_instance("web-01")
    prot = world.add_instance("core-db-01")
    cfg = ProtectionCfg(name_patterns=["core-*"])
    sel = select_targets(world.ctx(), TargetsCfg(tags={"Patch:Group": "monthly"}), cfg)
    assert ids(i for i, _ in sel.protected) == {prot}
    assert "core-*" in sel.protected[0][1]


def test_protegida_por_patron_de_id(world):
    a = world.add_instance("web-01")
    sel = select_targets(world.ctx(), TargetsCfg(tags={"Patch:Group": "monthly"}), ProtectionCfg(id_patterns=[a[:6] + "*"]))
    assert sel.targets == [] and ids(i for i, _ in sel.protected) == {a}


def test_protegida_por_patron_de_asg(world):
    miembros = world.add_asg("payments-asg", size=1)
    libres = world.add_asg("worker-asg", size=1)
    cfg = ProtectionCfg(asg_patterns=["payments-*"])
    sel = select_targets(world.ctx(), TargetsCfg(asg_names=["payments-asg", "worker-asg"]), cfg)
    assert ids(sel.targets) == set(libres) and ids(i for i, _ in sel.protected) == set(miembros)


def test_protection_reason_unitario():
    from aws_patch_orchestrator.models import Instance
    i = Instance(id="i-1", name="Web-01", tags={"Patch:Protected": "true"})
    assert protection_reason(i, PROT)
    assert protection_reason(Instance(id="i-2", name="WEB-01"), ProtectionCfg(name_patterns=["web-*"]))  # sin distinguir mayusculas
    assert protection_reason(Instance(id="i-3", name="x"), PROT) is None


def test_las_protegidas_nunca_se_tocan_en_una_corrida_real(world):
    normal = world.add_instance("web-01")
    prot = world.add_instance("db-01", tags={"Patch:Protected": "true"})
    pat = world.add_instance("core-cache-01")
    env = make_env(protection={"name_patterns": ["core-*"]})
    rep = run_env(world.ctx(apply=True), env)
    estado = {r.id: r.status for r in rep.records}
    assert estado == {normal: "patched", prot: "protected", pat: "protected"}
    # ni AMI ni comando de ningun tipo para las protegidas
    amis_de = {t["Value"] for im in world.owned_images() for t in im.get("Tags", []) if t["Key"] == "apo:source-instance"}
    assert amis_de == {normal}
    for cmd in world.ssm_fake.sent:
        assert prot not in cmd["ids"] and pat not in cmd["ids"]
    assert rep.exit_code() == 0   # las protegidas no cuentan como omitidas ni como fallo
