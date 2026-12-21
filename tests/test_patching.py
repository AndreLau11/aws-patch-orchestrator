"""Parche por lotes y umbral de errores."""
import boto3
import pytest
from botocore.stub import Stubber

from aws_patch_orchestrator.config import PatchingCfg
from aws_patch_orchestrator.context import AwsContext
from aws_patch_orchestrator.orchestrator import run_env
from aws_patch_orchestrator.patching import make_batches, patch_parameters, run_patch_batch
from conftest import make_env

CID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def test_make_batches():
    assert make_batches(list("abcdefg"), 3) == [list("abc"), list("def"), ["g"]]
    assert make_batches([], 3) == []


def test_lotes_del_tamano_configurado(world):
    for n in range(7):
        world.add_instance(f"web-{n:02d}")
    rep = run_env(world.ctx(apply=True), make_env(patching={"batch_size": 3}))
    assert [len(c["ids"]) for c in world.patch_commands()] == [3, 3, 1]
    assert [len(b.instance_ids) for b in rep.batches] == [3, 3, 1]
    assert rep.counts() == {"patched": 7} and rep.exit_code() == 0
    assert sorted(r.batch for r in rep.records) == [1, 1, 1, 2, 2, 2, 3]


@pytest.mark.parametrize("reboot", ["RebootIfNeeded", "NoReboot"])
def test_parametros_de_runpatchbaseline(world, reboot):
    world.add_instance("web-01")
    run_env(world.ctx(apply=True), make_env(patching={"reboot_option": reboot}))
    (cmd,) = world.patch_commands()
    assert cmd["parameters"] == {"Operation": ["Install"], "RebootOption": [reboot]}


def test_parametros_exactos_con_stubber():
    ssm = boto3.client("ssm", region_name="us-east-1")
    stub = Stubber(ssm)
    stub.add_response("send_command", {"Command": {"CommandId": CID}}, expected_params={
        "DocumentName": "AWS-RunPatchBaseline", "InstanceIds": ["i-0aaa", "i-0bbb"],
        "Parameters": {"Operation": ["Install"], "RebootOption": ["NoReboot"]},
        "Comment": "aws-patch-orchestrator run-1", "TimeoutSeconds": 600})
    for iid in ("i-0aaa", "i-0bbb"):
        stub.add_response("get_command_invocation", {"CommandId": CID, "InstanceId": iid, "Status": "Success"},
                          expected_params={"CommandId": CID, "InstanceId": iid})
    ctx = AwsContext.from_clients({"ec2": None, "ssm": ssm, "autoscaling": None, "backup": None}, apply=True)
    cfg = PatchingCfg(reboot_option="NoReboot", command_timeout_seconds=600)
    with stub:
        cid, res = run_patch_batch(ctx, cfg, ["i-0aaa", "i-0bbb"], "run-1")
    assert cid == CID and all(r.ok for r in res.values())
    stub.assert_no_pending_responses()


def test_patch_parameters_scan():
    assert patch_parameters(PatchingCfg(operation="Scan", reboot_option="NoReboot")) == {
        "Operation": ["Scan"], "RebootOption": ["NoReboot"]}


# ------------------------------------------------------------------ umbral de errores
def _seis(world):
    return [world.add_instance(f"web-{n}") for n in range(6)]


def test_se_detiene_al_superar_el_umbral(world):
    ids = _seis(world)
    nombres = {i: world.tags_of(i)["Name"] for i in ids}
    ordenados = sorted(ids, key=lambda i: nombres[i])
    for i in ordenados[:2]:                       # el lote 1 (2 instancias) falla entero
        world.ssm_fake.patch_result[i] = "Failed"
    rep = run_env(world.ctx(apply=True), make_env(patching={"batch_size": 2, "max_errors": 1}))
    c = rep.counts()
    assert c == {"failed": 2, "not_started": 4}
    assert len(world.patch_commands()) == 1       # los lotes 2 y 3 jamas se enviaron
    assert [b.cumulative_failures for b in rep.batches] == [2, 2, 2]
    assert "umbral superado" in rep.batches[0].note and "no iniciado" in rep.batches[1].note
    assert rep.exit_code() == 1
    # y tampoco se crearon respaldos para lo que no arranco
    assert len(world.owned_images()) == 2


def test_un_fallo_dentro_del_umbral_no_detiene(world):
    ids = _seis(world)
    primero = sorted(ids, key=lambda i: world.tags_of(i)["Name"])[0]
    world.ssm_fake.patch_result[primero] = "Failed"
    rep = run_env(world.ctx(apply=True), make_env(patching={"batch_size": 2, "max_errors": 1}))
    assert rep.counts() == {"failed": 1, "patched": 5}
    assert len(world.patch_commands()) == 3


def test_max_errors_cero_detiene_al_primer_fallo(world):
    ids = _seis(world)
    primero = sorted(ids, key=lambda i: world.tags_of(i)["Name"])[0]
    world.ssm_fake.patch_result[primero] = "Failed"
    rep = run_env(world.ctx(apply=True), make_env(patching={"batch_size": 2, "max_errors": 0}))
    assert rep.counts() == {"failed": 1, "patched": 1, "not_started": 4}


def test_el_umbral_cuenta_acumulado_entre_lotes(world):
    ids = sorted(_seis(world), key=lambda i: world.tags_of(i)["Name"])
    for i in (ids[0], ids[2]):                    # un fallo en el lote 1 y otro en el 2
        world.ssm_fake.patch_result[i] = "Failed"
    rep = run_env(world.ctx(apply=True), make_env(patching={"batch_size": 2, "max_errors": 1}))
    assert [b.cumulative_failures for b in rep.batches] == [1, 2, 2]
    assert rep.counts() == {"failed": 2, "patched": 2, "not_started": 2}


def test_comando_que_no_termina_cuenta_como_fallo(world):
    world.ssm_fake.pending_polls = 10_000        # nunca llega a estado final
    world.add_instance("web-01")
    rep = run_env(world.ctx(apply=True), make_env(precheck={"check_disk": False}, patching={"command_timeout_seconds": 60}))
    r = rep.records[0]
    assert r.status == "failed" and r.command_status == "PollTimeout"


def test_sin_instancias_elegibles_no_hay_lotes(world):
    world.add_instance("web-01", ssm=False)
    rep = run_env(world.ctx(apply=True), make_env())
    assert rep.batches == [] and world.patch_commands() == [] and world.owned_images() == []
    assert rep.exit_code() == 2
