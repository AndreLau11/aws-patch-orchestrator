"""Respaldo AMI antes de parchar."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from aws_patch_orchestrator.backup import (TAG_CREATED, TAG_EXPIRES, TAG_RUN, TAG_SOURCE, create_backups,
                                            wait_images)
from aws_patch_orchestrator.config import BackupCfg, ToolTagCfg
from aws_patch_orchestrator.context import AwsContext
from aws_patch_orchestrator.models import Instance
from aws_patch_orchestrator.orchestrator import run_env
from conftest import make_env


def capture_create_image(world):
    seen = []
    world.ec2.meta.events.register("before-parameter-build.ec2.CreateImage", lambda params, **kw: seen.append(dict(params)))
    return seen


@pytest.mark.parametrize("no_reboot", [True, False])
def test_no_reboot_es_configurable(world, no_reboot):
    world.add_instance("web-01")
    seen = capture_create_image(world)
    run_env(world.ctx(apply=True), make_env(backup={"no_reboot": no_reboot}))
    assert len(seen) == 1 and seen[0]["NoReboot"] is no_reboot


def test_ami_con_etiquetas_de_retencion(world):
    a = world.add_instance("web-01")
    rep = run_env(world.ctx(apply=True), make_env(backup={"retention_days": 10}))
    imgs = world.owned_images()
    assert len(imgs) == 1
    tags = {t["Key"]: t["Value"] for t in imgs[0]["Tags"]}
    assert tags["ManagedBy"] == "aws-patch-orchestrator"
    assert tags[TAG_SOURCE] == a and tags[TAG_RUN] == rep.run_id
    creada = world.clock.start.strftime("%Y-%m-%d")
    assert tags[TAG_CREATED].startswith(creada)
    assert tags[TAG_EXPIRES] == (world.clock.start + timedelta(days=10)).strftime("%Y-%m-%d")
    assert imgs[0]["Name"].startswith("apo-prepatch-web-01-")
    assert rep.records[0].ami_id == imgs[0]["ImageId"]


def test_snapshots_quedan_etiquetados(world):
    world.add_instance("web-01")
    run_env(world.ctx(apply=True), make_env())
    img = world.owned_images()[0]
    snaps = [b["Ebs"]["SnapshotId"] for b in img["BlockDeviceMappings"] if "Ebs" in b]
    assert snaps, "moto deberia crear al menos un snapshot"
    for s in world.ec2.describe_snapshots(SnapshotIds=snaps)["Snapshots"]:
        assert {"Key": "ManagedBy", "Value": "aws-patch-orchestrator"} in s["Tags"]


def test_etiqueta_propia_configurable(world):
    world.add_instance("web-01")
    run_env(world.ctx(apply=True), make_env(tool_tag={"key": "Owner", "value": "patching-bot"}))
    assert {"Key": "Owner", "Value": "patching-bot"} in world.owned_images()[0]["Tags"]


def test_el_respaldo_se_crea_antes_de_enviar_el_parche(world):
    world.add_instance("web-01")
    ctx = world.ctx(apply=True)
    run_env(ctx, make_env())
    escrituras = ctx.audit.ops("write")
    assert escrituras.index("ec2.create_image") < max(i for i, o in enumerate(escrituras) if o == "ssm.send_command")


def test_si_create_image_falla_no_se_parcha(world):
    malo = world.add_instance("web-01")
    bueno = world.add_instance("web-02")
    original = world.ec2.create_image

    def falla_en_uno(**kw):
        if kw["InstanceId"] == malo:
            raise ClientError({"Error": {"Code": "InvalidInstanceID", "Message": "simulado"}}, "CreateImage")
        return original(**kw)
    world.ec2.create_image = falla_en_uno
    rep = run_env(world.ctx(apply=True), make_env())
    por_id = {r.id: r for r in rep.records}
    assert por_id[malo].status == "failed" and por_id[malo].stage == "backup" and "sin respaldo no se parcha" in por_id[malo].reason
    assert por_id[bueno].status == "patched"
    assert all(malo not in c["ids"] for c in world.patch_commands())
    assert rep.exit_code() == 1


def test_si_ninguna_ami_queda_lista_no_se_envia_ningun_parche(world):
    world.add_instance("web-01")
    world.ec2.create_image = lambda **kw: (_ for _ in ()).throw(
        ClientError({"Error": {"Code": "RequestLimitExceeded", "Message": "simulado"}}, "CreateImage"))
    rep = run_env(world.ctx(apply=True), make_env())
    assert rep.counts() == {"failed": 1} and world.patch_commands() == []


# ------------------------------------------------------------------ espera con timeout (reloj falso: no espera de verdad)
def _ctx_con_ec2(ec2, clock):
    return AwsContext(ec2=ec2, ssm=None, autoscaling=None, backup=None, apply=True,
                      sleep=clock.sleep, monotonic=clock.monotonic, now=clock.now)


def test_espera_agota_el_timeout_si_la_ami_sigue_pending(world):
    ec2 = SimpleNamespace(describe_images=lambda **kw: {"Images": [{"ImageId": "ami-1", "State": "pending"}]})
    ctx = _ctx_con_ec2(ec2, world.clock)
    assert wait_images(ctx, ["ami-1"], timeout_seconds=100, poll_seconds=10) == {"ami-1": "timeout"}
    assert world.clock.elapsed >= 100


def test_espera_termina_cuando_pasa_a_available(world):
    estados = iter(["pending", "pending", "available"])
    ec2 = SimpleNamespace(describe_images=lambda **kw: {"Images": [{"ImageId": "ami-1", "State": next(estados)}]})
    assert wait_images(_ctx_con_ec2(ec2, world.clock), ["ami-1"], 600, 15) == {"ami-1": "available"}
    assert world.clock.elapsed == 30


def test_ami_que_queda_en_failed_no_cuenta_como_respaldo(world):
    ec2 = SimpleNamespace(
        create_image=lambda **kw: {"ImageId": "ami-9"},
        describe_images=lambda **kw: {"Images": [{"ImageId": "ami-9", "State": "failed"}]})
    res = create_backups(_ctx_con_ec2(ec2, world.clock), BackupCfg(), ToolTagCfg(), [Instance(id="i-1", name="web-01")], "r1")
    assert not res["i-1"].ok and "failed" in res["i-1"].detail


def test_timeout_de_ami_marca_la_instancia_como_fallo(world):
    ec2 = SimpleNamespace(
        create_image=lambda **kw: {"ImageId": "ami-9"},
        describe_images=lambda **kw: {"Images": [{"ImageId": "ami-9", "State": "pending"}]})
    res = create_backups(_ctx_con_ec2(ec2, world.clock), BackupCfg(wait_timeout_seconds=60, poll_seconds=10), ToolTagCfg(),
                         [Instance(id="i-1", name="web-01")], "r1")
    assert not res["i-1"].ok and "no estuvo disponible" in res["i-1"].detail
