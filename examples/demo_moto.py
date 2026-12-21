"""Demo sin cuenta de AWS: moto simula EC2 y Auto Scaling; SSM y AWS Backup se simulan a nivel de botocore.

Corre `plan`, `run --apply` (contra el mundo simulado), `verify` y `cleanup` (simulacro) y deja el resultado
en examples/sample-report.md.

    python examples/demo_moto.py
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

# La demo jamas debe usar perfiles ni credenciales reales de la maquina.
for _k in [k for k in os.environ if k.startswith("AWS_")]:
    del os.environ[_k]
os.environ.update({
    "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_SESSION_TOKEN": "testing",
    "AWS_DEFAULT_REGION": "us-east-1", "AWS_EC2_METADATA_DISABLED": "true",
    "AWS_CONFIG_FILE": os.path.join(tempfile.gettempdir(), "apo-demo-no-existe-config"),
    "AWS_SHARED_CREDENTIALS_FILE": os.path.join(tempfile.gettempdir(), "apo-demo-no-existe-credenciales"),
})

import boto3  # noqa: E402
from moto import mock_aws  # noqa: E402
from moto.ec2.models import ec2_backends  # noqa: E402

from aws_patch_orchestrator.backup import TAG_SOURCE  # noqa: E402
from aws_patch_orchestrator.config import build_config  # noqa: E402
from aws_patch_orchestrator.context import AwsContext  # noqa: E402
from aws_patch_orchestrator.orchestrator import cleanup_env, plan_env, run_env, verify_env  # noqa: E402
from aws_patch_orchestrator.report import render_markdown, write_reports  # noqa: E402
from aws_patch_orchestrator.simulation import FakeBackup, FakeClock, FakeSsm  # noqa: E402

REGION, ACCOUNT, PARTITION = "us-east-1", "123456789012", "aws"
HERE = Path(__file__).resolve().parent

CONFIG = {
    "environments": {
        "prod": {
            "region": REGION,
            "targets": {"tags": {"Patch:Group": "monthly"}, "asg_names": ["worker-asg"]},
            "protection": {"tag_key": "Patch:Protected", "tag_value": "true", "name_patterns": ["billing-*"]},
            "patching": {"batch_size": 3, "max_errors": 1, "reboot_option": "RebootIfNeeded"},
            "cleanup": {"older_than_days": 30, "keep_latest_per_instance": 1},
        }
    }
}


def build_world():
    clock = FakeClock()
    ec2 = boto3.client("ec2", region_name=REGION)
    asg = boto3.client("autoscaling", region_name=REGION)
    ssm_fake, backup_fake = FakeSsm(now=clock.now), FakeBackup()
    imgs = ec2.describe_images()["Images"]
    ami = next(i["ImageId"] for i in imgs if not i.get("Platform") and i.get("RootDeviceType") == "ebs")  # una AMI Linux

    def launch(name, tags=None, **ssm):
        t = {"Name": name, **(tags or {})}
        r = ec2.run_instances(ImageId=ami, MinCount=1, MaxCount=1, InstanceType="t3.micro", TagSpecifications=[
            {"ResourceType": "instance", "Tags": [{"Key": k, "Value": v} for k, v in t.items()]}])
        iid = r["Instances"][0]["InstanceId"]
        if ssm.pop("register", True):
            ssm_fake.register(iid, **ssm)
        return iid

    ids = {}
    for n in ("web-01", "web-02", "web-03"):
        ids[n] = launch(n, {"Patch:Group": "monthly"})
    ids["web-04"] = launch("web-04", {"Patch:Group": "monthly"}, platform="Windows", disk_gb=6)   # poco disco
    ids["web-05"] = launch("web-05", {"Patch:Group": "monthly"})
    ec2.stop_instances(InstanceIds=[ids["web-05"]])                                              # apagada
    ids["legacy-01"] = launch("legacy-01", {"Patch:Group": "monthly"}, register=False)           # sin agente SSM
    ids["db-primary-01"] = launch("db-primary-01", {"Patch:Group": "monthly", "Patch:Protected": "true"})
    ids["billing-api-01"] = launch("billing-api-01", {"Patch:Group": "monthly"})                  # protegida por nombre

    asg.create_launch_configuration(LaunchConfigurationName="lc-worker", ImageId=ami, InstanceType="t3.micro")
    asg.create_auto_scaling_group(AutoScalingGroupName="worker-asg", LaunchConfigurationName="lc-worker", MinSize=2,
                                  MaxSize=2, DesiredCapacity=2, AvailabilityZones=[f"{REGION}a"])
    workers = [i["InstanceId"] for i in asg.describe_auto_scaling_groups(
        AutoScalingGroupNames=["worker-asg"])["AutoScalingGroups"][0]["Instances"]]
    for n, iid in enumerate(workers, 1):
        ids[f"worker-asg/{n}"] = iid
        ssm_fake.register(iid)
    ssm_fake.patch_result[workers[1]] = "Failed"                  # un parche falla: dentro del umbral, el despliegue sigue

    backup_fake.add_plan("daily-backup", tags={"Patch:Group": "monthly"})
    owner = ec2.describe_instances(InstanceIds=[workers[0]])["Reservations"][0]["OwnerId"]
    backup_fake.add_plan("worker-backup", resources=[f"arn:{PARTITION}:ec2:{REGION}:{owner}:instance/{i}" for i in workers])

    # Un solo cliente SSM/Backup para toda la demo (el estado vive en los fakes).
    ssm_client, backup_client = ssm_fake.client(REGION), backup_fake.client(REGION)

    def ctx(apply: bool) -> AwsContext:
        return AwsContext.from_clients(
            {"ec2": ec2, "ssm": ssm_client, "autoscaling": asg, "backup": backup_client},
            apply=apply, region=REGION, now=clock.now, sleep=clock.sleep, monotonic=clock.monotonic)
    return clock, ec2, ids, ctx


def seed_old_backups(ec2, clock, source_id):
    """Dos AMIs de respaldo viejas (de una corrida anterior) y una manual ajena, para mostrar la limpieza."""
    tool = [{"Key": "ManagedBy", "Value": "aws-patch-orchestrator"}, {"Key": TAG_SOURCE, "Value": source_id}]
    backend = ec2_backends[ACCOUNT][REGION]
    for name, age, tags in (("apo-prepatch-web-01-old-a", 75, tool), ("apo-prepatch-web-01-old-b", 40, tool),
                            ("manual-snapshot-do-not-touch", 120, [{"Key": "Owner", "Value": "someone"}])):
        ami = ec2.create_image(InstanceId=source_id, Name=name, NoReboot=True,
                               TagSpecifications=[{"ResourceType": "image", "Tags": tags}])["ImageId"]
        backend.amis[ami].creation_date = clock.now() - timedelta(days=age)
        if tags is tool:
            snaps = [b["Ebs"]["SnapshotId"] for b in ec2.describe_images(ImageIds=[ami])["Images"][0]["BlockDeviceMappings"]
                     if "Ebs" in b]
            ec2.create_tags(Resources=snaps, Tags=tags)


def _demote(md: str) -> str:
    """Quita el frontmatter y el titulo del reporte y baja un nivel el resto de los encabezados."""
    body = re.sub(r"\A---\n.*?\n---\n\n", "", md, flags=re.S)
    body = re.sub(r"\A# .*\n", "", body)
    return re.sub(r"^(#+) ", r"#\1 ", body, flags=re.M)


def main(out: Path | None = None, verbose: bool = True) -> int:
    out = out or HERE / "sample-report.md"
    env = build_config(CONFIG).environments["prod"]
    with mock_aws():
        clock, ec2, ids, ctx = build_world()
        sections: list[tuple[str, object]] = []
        codes: dict[str, int] = {}

        plan = plan_env(ctx(False), env)
        sections.append(("1. `plan` (simulacro, no escribe nada)", plan))
        run = run_env(ctx(True), env)
        sections.append(("2. `run --apply` (contra el mundo simulado)", run))
        with tempfile.TemporaryDirectory() as tmp:
            (path,) = write_reports([run], tmp, "json")
            ver = verify_env(ctx(False), env, previous_run=path)
        sections.append(("3. `verify` (solo lectura, sobre lo que dejo el run)", ver))
        seed_old_backups(ec2, clock, ids["web-01"])
        clock.advance_days(1)
        cleanup = cleanup_env(ctx(False), env)
        sections.append(("4. `cleanup` (simulacro: lista que borraria)", cleanup))

        for title, rep in sections:
            codes[title] = rep.exit_code()

    parts = [
        "# Reporte de ejemplo (demo con datos simulados)\n",
        "Generado por `python examples/demo_moto.py`. EC2 y Auto Scaling los simula `moto`; SSM y AWS Backup se simulan a nivel de "
        "botocore. **No hubo ninguna llamada a una cuenta de AWS real.** Las cuentas, nombres e IDs son inventados.\n",
        "| Paso | Codigo de salida |\n|---|---:|\n" + "\n".join(f"| {t} | {c} |" for t, c in codes.items()) + "\n",
    ]
    for title, rep in sections:
        parts.append(f"\n---\n\n## {title}\n\n" + _demote(render_markdown([rep])).replace("\n## ", "\n### ").replace("\n#### ", "\n#### "))
    out.write_text("\n".join(parts).rstrip() + "\n", encoding="utf-8")
    if verbose:
        for t, c in codes.items():
            print(f"{t}: codigo de salida {c}")
        print(f"reporte escrito en {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
