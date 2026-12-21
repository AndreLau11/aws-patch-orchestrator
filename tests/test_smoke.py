from aws_patch_orchestrator.orchestrator import plan_env, run_env
from conftest import make_env


def test_humo_plan_y_run(world):
    a = world.add_instance("web-01")
    b = world.add_instance("web-02")
    env = make_env()
    rep = plan_env(world.ctx(False), env)
    print(rep.counts(), [(r.id, r.status, r.reason) for r in rep.records])
    assert rep.counts().get("would_patch") == 2
    rep = run_env(world.ctx(True), env)
    print(rep.counts(), [(r.id, r.status, r.reason) for r in rep.records])
    assert rep.counts().get("patched") == 2
