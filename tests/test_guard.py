"""El simulacro NO escribe: lo demuestran el cliente envuelto y una corrida completa."""
import pytest

from aws_patch_orchestrator.context import AwsContext
from aws_patch_orchestrator.guard import (ALLOWED_WRITES, AuditLog, GuardedClient, WriteBlocked,
                                           assert_read_only_script, is_read_operation)
from aws_patch_orchestrator.orchestrator import plan_env, run_env
from aws_patch_orchestrator.precheck import DISK_SCRIPT_LINUX, DISK_SCRIPT_WINDOWS
from conftest import make_env


def test_lecturas_pasan_y_se_auditan(world):
    g = GuardedClient(world.ec2, "ec2", apply=False)
    g.describe_instances()
    assert g.audit.ops("read") == ["ec2.describe_instances"]
    assert g.audit.count("blocked") == 0


@pytest.mark.parametrize("op,kwargs", [
    ("create_image", {"InstanceId": "i-0", "Name": "x"}),
    ("create_tags", {"Resources": ["i-0"], "Tags": []}),
    ("deregister_image", {"ImageId": "ami-0"}),
    ("delete_snapshot", {"SnapshotId": "snap-0"}),
    ("terminate_instances", {"InstanceIds": ["i-0"]}),
    ("run_instances", {"ImageId": "ami-0", "MinCount": 1, "MaxCount": 1}),
])
def test_simulacro_bloquea_toda_escritura(world, op, kwargs):
    g = GuardedClient(world.ec2, "ec2", apply=False)
    with pytest.raises(WriteBlocked):
        getattr(g, op)(**kwargs)
    assert g.audit.count("blocked") == 1
    assert g.audit.count("write") == 0


def test_simulacro_bloquea_send_command(world):
    g = GuardedClient(world.ssm, "ssm", apply=False)
    with pytest.raises(WriteBlocked):
        g.send_command(DocumentName="AWS-RunPatchBaseline", InstanceIds=["i-0"])
    assert world.ssm_fake.sent == []


def test_apply_rechaza_lo_que_no_esta_en_la_lista_cerrada(world):
    iid = world.add_instance("web-01")
    g = GuardedClient(world.ec2, "ec2", apply=True)
    for op in ("terminate_instances", "stop_instances", "reboot_instances"):
        with pytest.raises(WriteBlocked):
            getattr(g, op)(InstanceIds=[iid])
    state = world.ec2.describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]["State"]["Name"]
    assert state == "running"


def test_apply_permite_las_escrituras_de_la_lista(world):
    iid = world.add_instance("web-01")
    g = GuardedClient(world.ec2, "ec2", apply=True)
    g.create_image(InstanceId=iid, Name="prueba-guardia", NoReboot=True)
    assert g.audit.ops("write") == ["ec2.create_image"]
    assert len(world.owned_images()) == 1


def test_paginador_de_operacion_de_escritura_se_bloquea(world):
    g = GuardedClient(world.ec2, "ec2", apply=True)
    with pytest.raises(WriteBlocked):
        g.get_paginator("create_image")
    assert list(g.get_paginator("describe_instances").paginate())


def test_envoltorio_inmutable(world):
    g = GuardedClient(world.ec2, "ec2", apply=True)
    with pytest.raises(AttributeError):
        g.apply = False


def test_la_lista_cerrada_no_incluye_nada_destructivo_sobre_instancias():
    nombres = {op for _, op in ALLOWED_WRITES}
    assert not nombres & {"terminate_instances", "stop_instances", "reboot_instances", "modify_instance_attribute",
                          "delete_volume", "delete_security_group"}
    assert is_read_operation("describe_images") and not is_read_operation("create_image")


def test_scripts_de_lectura_pasan_el_guardia_y_los_peligrosos_no():
    assert_read_only_script(DISK_SCRIPT_LINUX)
    assert_read_only_script(DISK_SCRIPT_WINDOWS)
    for malo in ("rm -rf /tmp/x", "echo hola > /etc/motd", "yum -y update", "systemctl stop app", "Remove-Item C:\\x",
                 "Restart-Computer"):
        with pytest.raises(WriteBlocked):
            assert_read_only_script(malo)


def test_plan_completo_no_escribe_nada(world):
    for n in ("web-01", "web-02", "web-03"):
        world.add_instance(n)
    ctx = world.ctx(apply=False)
    rep = plan_env(ctx, make_env())
    assert rep.counts() == {"would_patch": 3}
    assert rep.writes_executed == 0 and rep.writes_blocked == 0
    assert world.owned_images() == [] and world.ssm_fake.sent == []


def test_run_sin_apply_es_simulacro_identico_al_plan(world):
    for n in ("web-01", "web-02"):
        world.add_instance(n)
    ctx = world.ctx(apply=False)
    rep = run_env(ctx, make_env())
    assert rep.mode == "dry-run" and rep.counts() == {"would_patch": 2}
    assert ctx.audit.count("write") == 0
    assert world.owned_images() == [] and world.ssm_fake.sent == []


def test_plan_env_se_niega_a_correr_con_apply(world):
    with pytest.raises(WriteBlocked):
        plan_env(world.ctx(apply=True), make_env())


def test_contexto_sin_apply_por_defecto():
    assert AwsContext.__dataclass_fields__["apply"].default is False
    assert AuditLog().count("write") == 0
