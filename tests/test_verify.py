"""Verificacion posterior al parche."""
import json
from datetime import timedelta

from aws_patch_orchestrator.config import VerifyCfg
from aws_patch_orchestrator.orchestrator import run_env, verify_env
from aws_patch_orchestrator.report import write_reports
from aws_patch_orchestrator.ssm_utils import Invocation
from aws_patch_orchestrator.verify import verify_instances
from conftest import make_env


def by_name(checks):
    return {c.name: c for c in checks}


def test_verificacion_ok_tras_un_run(world):
    a = world.add_instance("web-01")
    rep = run_env(world.ctx(apply=True), make_env())
    r = rep.records[0]
    assert r.status == "patched"
    assert {k: v.status for k, v in by_name(r.verification).items()} == {
        "command": "ok", "running": "ok", "ssm_online": "ok", "patch_state": "ok"}
    assert r.command_status == "Success" and r.id == a


def test_comando_fallido_deja_la_instancia_en_fallo(world):
    a = world.add_instance("web-01")
    world.ssm_fake.patch_result[a] = "Failed"
    rep = run_env(world.ctx(apply=True), make_env())
    r = rep.records[0]
    assert r.status == "failed" and r.stage == "patch" and "Failed" in r.reason


def test_parches_faltantes_tras_instalar_es_fallo(world):
    a = world.add_instance("web-01")
    world.ssm_fake.missing_after[a] = 4
    rep = run_env(world.ctx(apply=True), make_env())
    r = rep.records[0]
    assert r.status == "failed" and r.stage == "verify" and "MissingCount=4" in r.reason


def test_max_missing_permite_tolerancia(world):
    a = world.add_instance("web-01")
    world.ssm_fake.missing_after[a] = 2
    rep = run_env(world.ctx(apply=True), make_env(verify={"max_missing": 2}))
    assert rep.records[0].status == "patched"


def test_ssm_que_no_vuelve_online_falla_tras_esperar(world):
    a = world.add_instance("web-01")
    ctx = world.ctx(apply=True)
    ids = [a]
    world.ssm_fake.managed[a]["ping"] = "ConnectionLost"
    cfg = VerifyCfg(wait_online_seconds=60, poll_seconds=10)
    res = verify_instances(ctx, cfg, ids)
    c = by_name(res[a])
    assert c["ssm_online"].status == "fail" and "ConnectionLost" in c["ssm_online"].detail
    assert world.clock.elapsed >= 60   # espero hasta el timeout (con reloj falso)


def test_ssm_que_vuelve_online_durante_la_espera_pasa(world):
    a = world.add_instance("web-01")
    world.ssm_fake.managed[a]["ping"] = "ConnectionLost"
    ctx = world.ctx(apply=True)
    original_sleep = ctx.sleep

    def sleep_y_revive(s):
        original_sleep(s)
        world.ssm_fake.managed[a]["ping"] = "Online"       # el reinicio termino
    ctx.sleep = sleep_y_revive
    res = verify_instances(ctx, VerifyCfg(wait_online_seconds=300, poll_seconds=10), [a])
    assert by_name(res[a])["ssm_online"].status == "ok"


def test_instancia_detenida_tras_parchar_falla(world):
    a = world.add_instance("web-01")
    world.ec2.stop_instances(InstanceIds=[a])
    res = verify_instances(world.ctx(), VerifyCfg(wait_online_seconds=30, poll_seconds=10), [a])
    assert by_name(res[a])["running"].status == "fail"


def test_sin_patchstate_es_fallo(world):
    a = world.add_instance("web-01")
    res = verify_instances(world.ctx(), VerifyCfg(), [a])
    assert by_name(res[a])["patch_state"].detail == "sin PatchState registrado"


def test_patchstate_anterior_a_la_corrida_se_rechaza(world):
    a = world.add_instance("web-01")
    ahora = world.clock.now()
    world.ssm_fake.patch_states[a] = {"InstanceId": a, "PatchGroup": "g", "BaselineId": "b", "SnapshotId": "s",
                                      "OperationStartTime": ahora - timedelta(days=30),
                                      "OperationEndTime": ahora - timedelta(days=30), "Operation": "Install",
                                      "MissingCount": 0, "FailedCount": 0, "InstalledPendingRebootCount": 0}
    res = verify_instances(world.ctx(), VerifyCfg(), [a], since=ahora)
    assert "anterior a esta corrida" in by_name(res[a])["patch_state"].detail


def test_reinicio_pendiente_es_aviso_o_fallo_segun_config(world):
    a = world.add_instance("web-01")
    ahora = world.clock.now()
    world.ssm_fake.patch_states[a] = {"InstanceId": a, "PatchGroup": "g", "BaselineId": "b", "SnapshotId": "s",
                                      "OperationStartTime": ahora, "OperationEndTime": ahora, "Operation": "Install",
                                      "MissingCount": 0, "FailedCount": 0, "InstalledPendingRebootCount": 2}
    ok = verify_instances(world.ctx(), VerifyCfg(), [a])
    assert by_name(ok[a])["patch_state"].status == "ok" and "pendientes de reinicio: 2" in by_name(ok[a])["patch_state"].detail
    mal = verify_instances(world.ctx(), VerifyCfg(fail_on_pending_reboot=True), [a])
    assert by_name(mal[a])["patch_state"].status == "fail"


def test_comando_ausente_o_no_exitoso():
    from aws_patch_orchestrator.context import AwsContext
    # sin contexto real: solo ejercita la rama de `commands`, por eso se corta en el paso EC2 con un error controlado
    class Boom:
        def get_paginator(self, *_):
            raise __import__("botocore").exceptions.BotoCoreError()
    ctx = AwsContext(ec2=Boom(), ssm=None, autoscaling=None, backup=None)
    res = verify_instances(ctx, VerifyCfg(), ["i-1", "i-2"], commands={"i-1": Invocation("i-1", "TimedOut")})
    assert by_name(res["i-1"])["command"].status == "fail" and by_name(res["i-2"])["command"].detail == "sin resultado del comando"
    assert by_name(res["i-1"])["running"].status == "fail"


# ------------------------------------------------------------------ comando verify (reporte previo)
def test_verify_env_usa_el_reporte_del_run_y_excluye_protegidas(world, tmp_path):
    a = world.add_instance("web-01")
    prot = world.add_instance("db-01", tags={"Patch:Protected": "true"})
    env = make_env()
    rep = run_env(world.ctx(apply=True), env)
    (path,) = [p for p in write_reports([rep], tmp_path, "json")]
    ver = verify_env(world.ctx(), env, previous_run=path)
    por_id = {r.id: r.status for r in ver.records}
    assert por_id[a] == "patched" and por_id[prot] == "protected"
    assert ver.settings["based_on_run"] == rep.run_id
    assert ver.writes_executed == 0 and ver.exit_code() == 0


def test_verify_env_detecta_que_algo_cambio_despues(world, tmp_path):
    a = world.add_instance("web-01")
    env = make_env()
    rep = run_env(world.ctx(apply=True), env)
    (path,) = write_reports([rep], tmp_path, "json")
    world.ssm_fake.patch_states[a]["MissingCount"] = 3      # aparecen parches nuevos
    ver = verify_env(world.ctx(), env, previous_run=path)
    assert ver.records[0].status == "failed" and ver.exit_code() == 1


def test_verify_env_sin_reporte_previo_reselecciona(world):
    a = world.add_instance("web-01")
    ahora = world.clock.now()
    world.ssm_fake.patch_states[a] = {"InstanceId": a, "PatchGroup": "g", "BaselineId": "b", "SnapshotId": "s",
                                      "OperationStartTime": ahora, "OperationEndTime": ahora, "Operation": "Install",
                                      "MissingCount": 0, "FailedCount": 0, "InstalledPendingRebootCount": 0}
    ver = verify_env(world.ctx(), make_env(), previous_run=None)
    assert [r.status for r in ver.records] == ["patched"]


def test_verify_env_con_json_corrupto_reporta_error(world, tmp_path):
    p = tmp_path / "malo.json"
    p.write_text("{no es json", encoding="utf-8")
    ver = verify_env(world.ctx(), make_env(), previous_run=p)
    assert ver.errors and ver.exit_code() == 1
    json.loads(json.dumps(ver.to_dict()))
