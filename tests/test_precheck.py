"""La revision previa omite (con motivo) lo que no esta en condiciones de parcharse."""
from aws_patch_orchestrator.config import PrecheckCfg
from aws_patch_orchestrator.models import Instance
from aws_patch_orchestrator.orchestrator import plan_env, run_env
from aws_patch_orchestrator.precheck import _selection_matches, backup_coverage, run_prechecks
from conftest import ACCOUNT, instance_arn, make_env


def checks_of(rep, iid):
    r = next(x for x in rep.records if x.id == iid)
    return r, {c.name: c for c in r.prechecks}


def test_instancia_sana_pasa_todo(world):
    a = world.add_instance("web-01")
    rep = run_env(world.ctx(apply=True), make_env())
    r, c = checks_of(rep, a)
    assert r.status == "patched"
    assert {k: v.status for k, v in c.items()} == {"running": "ok", "ssm_online": "ok", "platform": "ok",
                                                  "backup_plan": "ok", "disk": "ok"}


def test_sin_ssm_se_omite(world):
    a = world.add_instance("web-01", ssm=False)
    rep = plan_env(world.ctx(), make_env())
    r, c = checks_of(rep, a)
    assert r.status == "skipped" and c["ssm_online"].status == "fail"
    assert "no esta registrada" in r.reason


def test_ssm_connection_lost_se_omite(world):
    a = world.add_instance("web-01", ping="ConnectionLost")
    r, c = checks_of(plan_env(world.ctx(), make_env()), a)
    assert r.status == "skipped" and "ConnectionLost" in c["ssm_online"].detail


def test_instancia_detenida_se_omite(world):
    a = world.add_instance("web-01", stop=True)
    r, c = checks_of(plan_env(world.ctx(), make_env()), a)
    assert r.status == "skipped" and c["running"].status == "fail" and "stopped" in c["running"].detail


def test_fuera_de_plan_de_backup_se_omite(world):
    a = world.add_instance("web-01", tags={"Patch:Group": "monthly"})
    world.backup_fake.plans.clear()  # ningun plan cubre nada
    r, c = checks_of(plan_env(world.ctx(), make_env()), a)
    assert r.status == "skipped" and c["backup_plan"].status == "fail"


def test_backup_desactivado_en_config_no_exige_plan(world):
    a = world.add_instance("web-01")
    world.backup_fake.plans.clear()
    r, c = checks_of(plan_env(world.ctx(), make_env(precheck={"require_backup_plan": False})), a)
    assert r.status == "would_patch" and c["backup_plan"].status == "skipped"


def test_disco_en_simulacro_se_salta_y_se_marca(world):
    a = world.add_instance("web-01", disk_gb=0.1)  # tendria poco disco, pero en simulacro no se mide
    ctx = world.ctx(apply=False)
    r, c = checks_of(plan_env(ctx, make_env()), a)
    assert c["disk"].status == "skipped" and "simulacro" in c["disk"].detail
    assert r.status == "would_patch"
    assert world.ssm_fake.sent == []   # no se envio ningun comando


def test_poco_disco_linux_omite_con_apply(world):
    ok = world.add_instance("web-01", disk_gb=20)
    bajo = world.add_instance("web-02", disk_gb=1.0)
    rep = run_env(world.ctx(apply=True), make_env())
    r, c = checks_of(rep, bajo)
    assert r.status == "skipped" and c["disk"].status == "fail" and "minimo 2 GB" in c["disk"].detail
    assert checks_of(rep, ok)[0].status == "patched"
    assert all(bajo not in cmd["ids"] for cmd in world.patch_commands())
    assert all(im["Tags"] for im in world.owned_images())
    assert len(world.owned_images()) == 1   # solo hay AMI de la sana


def test_umbral_de_disco_distinto_para_windows(world):
    w = world.add_instance("win-01", platform="Windows", disk_gb=8)    # < 10 GB de Windows
    l = world.add_instance("web-01", platform="Linux", disk_gb=8)      # >= 2 GB de Linux
    rep = run_env(world.ctx(apply=True), make_env())
    assert checks_of(rep, w)[0].status == "skipped"
    assert checks_of(rep, l)[0].status == "patched"
    docs = {c["document"] for c in world.ssm_fake.sent}
    assert {"AWS-RunPowerShellScript", "AWS-RunShellScript", "AWS-RunPatchBaseline"} <= docs


def test_disco_no_se_mide_si_ya_fallo_otro_chequeo(world):
    a = world.add_instance("web-01", ping="ConnectionLost")
    rep = run_env(world.ctx(apply=True), make_env())
    r, c = checks_of(rep, a)
    assert c["disk"].status == "skipped" and r.status == "skipped"
    assert world.ssm_fake.sent == []


def test_motivos_se_acumulan(world):
    a = world.add_instance("web-01", ssm=False, stop=True)
    r, _ = checks_of(plan_env(world.ctx(), make_env()), a)
    assert "running:" in r.reason and "ssm_online:" in r.reason


def test_error_al_leer_backup_omite_con_motivo(world):
    from aws_patch_orchestrator.simulation import FakeAwsError, attach

    def sin_permiso(params):
        raise FakeAwsError("AccessDeniedException", "sin permiso")
    world.add_instance("web-01")
    attach(world.backup, {"ListBackupPlans": sin_permiso})
    rep = plan_env(world.ctx(), make_env())
    assert rep.records[0].status == "skipped" and "no se pudo leer AWS Backup" in rep.records[0].reason


# ------------------------------------------------------------------ pertenencia a planes (unitario)
def arn(iid):
    return instance_arn(iid, ACCOUNT)


def test_seleccion_por_arn_comodin_y_exclusion():
    assert _selection_matches({"Resources": ["arn:*:ec2:*:*:instance/*"]}, arn("i-1"), {})
    assert not _selection_matches({"Resources": ["arn:*:ec2:*:*:instance/*"], "NotResources": [arn("i-1")]}, arn("i-1"), {})
    assert _selection_matches({"Resources": [arn("i-1")]}, arn("i-1"), {})
    assert not _selection_matches({"Resources": [arn("i-2")]}, arn("i-1"), {})


def test_seleccion_por_etiquetas_y_condiciones():
    tags = {"Backup": "daily"}
    assert _selection_matches({"ListOfTags": [{"ConditionType": "STRINGEQUALS", "ConditionKey": "Backup", "ConditionValue": "daily"}]}, arn("i-1"), tags)
    assert not _selection_matches({"ListOfTags": [{"ConditionType": "STRINGEQUALS", "ConditionKey": "Backup", "ConditionValue": "weekly"}]}, arn("i-1"), tags)
    cond = {"Conditions": {"StringEquals": [{"ConditionKey": "aws:ResourceTag/Backup", "ConditionValue": "daily"}]}}
    assert _selection_matches(cond, arn("i-1"), tags)


def test_cobertura_via_plan_con_arn(world):
    a = world.add_instance("web-01", tags={"Patch:Group": "monthly"})
    b = world.add_instance("web-02")
    world.backup_fake.plans.clear()
    owner = world.ec2.describe_instances(InstanceIds=[a])["Reservations"][0]["OwnerId"]
    world.backup_fake.add_plan("plan-por-arn", resources=[instance_arn(a, owner)])
    insts = [Instance(id=a, account=owner), Instance(id=b, account=owner)]
    cov = backup_coverage(world.ctx(), insts)
    assert list(cov) == [a] and cov[a].startswith("plan-por-arn")


def test_run_prechecks_lista_vacia(world):
    assert run_prechecks(world.ctx(), PrecheckCfg(), []) == {}
