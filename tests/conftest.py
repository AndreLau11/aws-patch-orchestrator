"""Fixtures: entorno aislado (sin perfiles reales), mundo simulado con moto (EC2/ASG) + fakes (SSM/Backup)."""
from __future__ import annotations

import functools
import os

import boto3
import pytest
from moto import mock_aws

from aws_patch_orchestrator.config import EnvConfig, build_config
from aws_patch_orchestrator.context import AwsContext
from aws_patch_orchestrator.simulation import FakeBackup, FakeClock, FakeSsm

REGION = "us-east-1"
ACCOUNT = "123456789012"


@pytest.fixture(autouse=True)
def aislar_aws(monkeypatch, tmp_path):
    """Ningun test puede tocar perfiles ni credenciales reales de la maquina."""
    for k in list(os.environ):
        if k.startswith("AWS_"):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-existe-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-existe-credenciales"))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")


def instance_arn(instance_id: str, account: str = ACCOUNT, region: str = REGION, partition: str = "aws") -> str:
    return f"arn:{partition}:ec2:{region}:{account}:instance/{instance_id}"


@functools.lru_cache(maxsize=1)
def default_ami() -> str:
    """Una AMI base de moto (Linux). Se resuelve una sola vez por proceso (listarlas todas tarda ~3 s)."""
    with mock_aws():
        imgs = boto3.client("ec2", region_name=REGION).describe_images()["Images"]
        return next(i["ImageId"] for i in imgs if not i.get("Platform") and i.get("RootDeviceType") == "ebs")


def make_env(**sections) -> EnvConfig:
    """EnvConfig valida con valores de prueba; `sections` sobreescribe secciones (dict)."""
    body = {"region": REGION, "targets": {"tags": {"Patch:Group": "monthly"}},
            "precheck": {"poll_seconds": 1, "command_timeout_seconds": 60},
            "backup": {"poll_seconds": 1, "wait_timeout_seconds": 60},
            "patching": {"batch_size": 2, "max_errors": 1, "poll_seconds": 1, "command_timeout_seconds": 120},
            "verify": {"poll_seconds": 1, "wait_online_seconds": 30}}
    for k, v in sections.items():
        if isinstance(v, dict) and isinstance(body.get(k), dict):
            body[k] = {**body[k], **v}
        else:
            body[k] = v
    return build_config({"environments": {"test": body}}).environments["test"]


class World:
    """EC2 + ASG reales de moto; SSM y Backup simulados; reloj falso."""

    def __init__(self):
        self.clock = FakeClock()
        self.ec2 = boto3.client("ec2", region_name=REGION)
        self.asg = boto3.client("autoscaling", region_name=REGION)
        self.ssm_fake = FakeSsm(now=self.clock.now)
        self.backup_fake = FakeBackup()
        self.ssm = self.ssm_fake.client(REGION)
        self.backup = self.backup_fake.client(REGION)
        self.ami = default_ami()

    # --- construccion
    def add_instance(self, name: str, tags: dict | None = None, *, ssm: bool = True, platform: str = "Linux",
                     ping: str = "Online", disk_gb: float = 40.0, stop: bool = False, in_backup: bool = True) -> str:
        t = {"Name": name, "Patch:Group": "monthly", **(tags or {})}
        r = self.ec2.run_instances(ImageId=self.ami, MinCount=1, MaxCount=1, InstanceType="t3.micro",
                                   TagSpecifications=[{"ResourceType": "instance",
                                                       "Tags": [{"Key": k, "Value": v} for k, v in t.items()]}])
        iid = r["Instances"][0]["InstanceId"]
        if ssm:
            self.ssm_fake.register(iid, platform=platform, ping=ping, disk_gb=disk_gb)
        if stop:
            self.ec2.stop_instances(InstanceIds=[iid])
        return iid

    def add_asg(self, name: str, size: int = 1, tags: dict | None = None) -> list[str]:
        """ASG de moto con `size` instancias; devuelve sus IDs. Las registra en SSM como Online."""
        self.asg.create_launch_configuration(LaunchConfigurationName=f"lc-{name}", ImageId=self.ami, InstanceType="t3.micro")
        self.asg.create_auto_scaling_group(
            AutoScalingGroupName=name, LaunchConfigurationName=f"lc-{name}", MinSize=size, MaxSize=size,
            DesiredCapacity=size, AvailabilityZones=[f"{REGION}a"],
            Tags=[{"Key": k, "Value": v, "PropagateAtLaunch": True} for k, v in (tags or {}).items()])
        grp = self.asg.describe_auto_scaling_groups(AutoScalingGroupNames=[name])["AutoScalingGroups"][0]
        ids = [i["InstanceId"] for i in grp["Instances"]]
        for iid in ids:
            self.ssm_fake.register(iid)
        return ids

    def tags_of(self, instance_id: str) -> dict:
        r = self.ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]
        return {t["Key"]: t["Value"] for t in r.get("Tags", [])}

    def owned_images(self) -> list[dict]:
        return self.ec2.describe_images(Owners=["self"])["Images"]

    def patch_commands(self) -> list[dict]:
        return [c for c in self.ssm_fake.sent if c["document"] == "AWS-RunPatchBaseline"]

    def cover_all_with_backup_plan(self) -> None:
        self.backup_fake.add_plan("plan-diario", tags={"Patch:Group": "monthly"})

    def ctx(self, apply: bool = False) -> AwsContext:
        return AwsContext.from_clients(
            {"ec2": self.ec2, "ssm": self.ssm, "autoscaling": self.asg, "backup": self.backup},
            apply=apply, region=REGION, now=self.clock.now, sleep=self.clock.sleep, monotonic=self.clock.monotonic)


@pytest.fixture
def world():
    with mock_aws():
        w = World()
        w.cover_all_with_backup_plan()
        yield w
