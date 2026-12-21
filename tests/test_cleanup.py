"""Limpieza de AMIs de respaldo: por antiguedad, solo las creadas por la herramienta."""
from datetime import timedelta

import pytest
from moto.ec2.models import ec2_backends

from aws_patch_orchestrator.backup import TAG_SOURCE
from aws_patch_orchestrator.orchestrator import cleanup_env
from conftest import ACCOUNT, REGION, make_env

TOOL = [{"Key": "ManagedBy", "Value": "aws-patch-orchestrator"}]


def make_ami(world, iid, name, *, age_days, tags=None, tool=True, snapshot_tags=True):
    """Crea una AMI (moto) y le fija una antiguedad concreta respecto al reloj de la prueba."""
    t = list(tags or [])
    if tool:
        t += TOOL + [{"Key": TAG_SOURCE, "Value": iid}]
    kw = {"TagSpecifications": [{"ResourceType": "image", "Tags": t}]} if t else {}
    ami = world.ec2.create_image(InstanceId=iid, Name=name, NoReboot=True, **kw)["ImageId"]
    img = world.ec2.describe_images(ImageIds=[ami])["Images"][0]
    snaps = [b["Ebs"]["SnapshotId"] for b in img["BlockDeviceMappings"] if "Ebs" in b]
    if tool and snapshot_tags and snaps:
        world.ec2.create_tags(Resources=snaps, Tags=t)
    backend = ec2_backends[ACCOUNT][REGION]
    creada = world.clock.now() - timedelta(days=age_days)
    backend.amis[ami].creation_date = creada
    return ami, snaps


def filas(rep):
    return {r.ami_id: r for r in rep.cleanup}


def test_borra_solo_las_viejas_de_la_herramienta(world):
    a = world.add_instance("web-01")
    vieja, _ = make_ami(world, a, "vieja", age_days=45)
    nueva, _ = make_ami(world, a, "nueva", age_days=3)
    rep = cleanup_env(world.ctx(apply=False), make_env())
    f = filas(rep)
    assert f[vieja].action == "delete" and f[vieja].result == "would_delete"
    assert f[nueva].action == "keep" and "solo 3 dias" in f[nueva].reason


def test_ami_sin_la_etiqueta_de_la_herramienta_ni_se_lista(world):
    a = world.add_instance("web-01")
    ajena, _ = make_ami(world, a, "ajena-manual", age_days=400, tool=False)
    otra, _ = make_ami(world, a, "otra-herramienta", age_days=400, tool=False, tags=[{"Key": "ManagedBy", "Value": "otra-cosa"}])
    propia, _ = make_ami(world, a, "propia", age_days=400)
    rep = cleanup_env(world.ctx(apply=True), make_env(cleanup={"keep_latest_per_instance": 0}))
    assert list(filas(rep)) == [propia]
    vivas = {i["ImageId"] for i in world.owned_images()}
    assert vivas == {ajena, otra}                    # las ajenas siguen intactas


def test_umbral_de_antiguedad_exacto(world):
    a = world.add_instance("web-01")
    de_29, _ = make_ami(world, a, "d29", age_days=29)
    de_31, _ = make_ami(world, a, "d31", age_days=31)
    rep = cleanup_env(world.ctx(), make_env(cleanup={"older_than_days": 30, "keep_latest_per_instance": 0}))
    f = filas(rep)
    assert f[de_29].action == "keep" and f[de_31].action == "delete"


def test_se_conserva_la_mas_reciente_de_cada_instancia_aunque_sea_vieja(world):
    a = world.add_instance("web-01")
    b = world.add_instance("web-02")
    a_vieja, _ = make_ami(world, a, "ami-a1", age_days=90)
    a_nueva, _ = make_ami(world, a, "ami-a2", age_days=60)
    b_unica, _ = make_ami(world, b, "ami-b1", age_days=70)
    f = filas(cleanup_env(world.ctx(), make_env()))
    assert f[a_vieja].action == "delete"
    assert f[a_nueva].action == "keep" and "mas reciente" in f[a_nueva].reason
    assert f[b_unica].action == "keep"


def test_no_borra_una_ami_en_uso_por_una_instancia(world):
    a = world.add_instance("web-01")
    ami, _ = make_ami(world, a, "usada", age_days=90)
    world.ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1)
    f = filas(cleanup_env(world.ctx(), make_env(cleanup={"keep_latest_per_instance": 0})))
    assert f[ami].action == "keep" and "la usa" in f[ami].reason


def test_no_borra_una_ami_referenciada_por_un_launch_template(world):
    a = world.add_instance("web-01")
    ami, _ = make_ami(world, a, "en-plantilla", age_days=90)
    world.ec2.create_launch_template(LaunchTemplateName="lt-web", LaunchTemplateData={"ImageId": ami, "InstanceType": "t3.micro"})
    f = filas(cleanup_env(world.ctx(), make_env(cleanup={"keep_latest_per_instance": 0})))
    assert f[ami].action == "keep"


def test_ante_la_duda_no_se_borra(world):
    from botocore.exceptions import ClientError
    a = world.add_instance("web-01")
    ami, _ = make_ami(world, a, "vieja", age_days=90)
    world.ec2.describe_launch_templates = lambda **kw: (_ for _ in ()).throw(
        ClientError({"Error": {"Code": "UnauthorizedOperation", "Message": "sin permiso"}}, "DescribeLaunchTemplates"))
    rep = cleanup_env(world.ctx(apply=True), make_env(cleanup={"keep_latest_per_instance": 0}))
    assert filas(rep)[ami].action == "keep" and "no se pudo comprobar" in filas(rep)[ami].reason
    assert ami in {i["ImageId"] for i in world.owned_images()}


def test_simulacro_no_borra_nada(world):
    a = world.add_instance("web-01")
    ami, snaps = make_ami(world, a, "vieja", age_days=90)
    ctx = world.ctx(apply=False)
    rep = cleanup_env(ctx, make_env(cleanup={"keep_latest_per_instance": 0}))
    assert filas(rep)[ami].result == "would_delete"
    assert ctx.audit.count("write") == 0 and ctx.audit.count("blocked") == 0
    assert ami in {i["ImageId"] for i in world.owned_images()}
    assert world.ec2.describe_snapshots(SnapshotIds=snaps)["Snapshots"]
    assert rep.exit_code() == 0


def test_apply_da_de_baja_la_ami_y_borra_sus_snapshots(world):
    a = world.add_instance("web-01")
    ami, snaps = make_ami(world, a, "vieja", age_days=90)
    conservada, csnaps = make_ami(world, a, "reciente", age_days=1)
    ctx = world.ctx(apply=True)
    rep = cleanup_env(ctx, make_env())
    assert filas(rep)[ami].result == "deleted" and filas(rep)[conservada].result == "kept"
    assert ctx.audit.ops("write") == ["ec2.deregister_image", "ec2.delete_snapshot"]
    assert {i["ImageId"] for i in world.owned_images()} == {conservada}
    assert world.ec2.describe_snapshots(SnapshotIds=csnaps)["Snapshots"]
    with pytest.raises(Exception):
        world.ec2.describe_snapshots(SnapshotIds=snaps)


def test_snapshot_sin_etiqueta_propia_bloquea_el_borrado(world):
    a = world.add_instance("web-01")
    ami, snaps = make_ami(world, a, "vieja", age_days=90, snapshot_tags=False)
    rep = cleanup_env(world.ctx(apply=True), make_env(cleanup={"keep_latest_per_instance": 0}))
    r = filas(rep)[ami]
    assert r.result == "error" and "sin la etiqueta" in r.reason and rep.exit_code() == 1
    assert ami in {i["ImageId"] for i in world.owned_images()}       # ni la AMI se toco
    assert world.ec2.describe_snapshots(SnapshotIds=snaps)["Snapshots"]


def test_etiqueta_de_herramienta_configurable(world):
    a = world.add_instance("web-01")
    ami, _ = make_ami(world, a, "vieja", age_days=90)   # lleva ManagedBy, no Owner
    rep = cleanup_env(world.ctx(), make_env(tool_tag={"key": "Owner", "value": "patching-bot"}))
    assert rep.cleanup == []
