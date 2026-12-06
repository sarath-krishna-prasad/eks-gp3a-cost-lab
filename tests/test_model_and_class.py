import pathlib

import botocore.exceptions
import botocore.session
import pytest
import yaml

import model_check

ROOT = pathlib.Path(__file__).resolve().parent.parent
SC = yaml.safe_load((ROOT / "k8s" / "storageclass-gp3a-large.yaml").read_text())


def test_ec2_model_has_the_new_volume_types_and_fields():
    m = model_check.model()
    enum = m.shape_for("VolumeType").enum
    assert "gp3a" in enum and "io2a" in enum
    assert model_check.new_members(m) == ["MultiAvailabilityZoneConfiguration", "TrimOnAttach"]
    assert "FailoverVolumes" in m.operation_names


def test_example_requests_pass_client_side_validation():
    maz, failover, gp3a = model_check.validate_examples()
    assert (maz, failover, gp3a) == ("vol-stub", [], "vol-stub2")


def test_a_malformed_multi_az_request_is_rejected():
    c = botocore.session.get_session().create_client(
        "ec2", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    with pytest.raises(botocore.exceptions.ParamValidationError):
        c.create_volume(AvailabilityZoneId="use1-az1", Size=500, VolumeType="gp3",
                        MultiAvailabilityZoneConfiguration={"ConfigurationType": 1})


def test_storage_class_is_opt_in_and_sets_everything_that_costs_money():
    assert SC["kind"] == "StorageClass"
    assert SC["metadata"]["name"] == "gp3a-large"
    assert "annotations" not in SC["metadata"], "must not be the default class"
    p = SC["parameters"]
    assert p["type"] == "gp3a"
    assert int(p["iops"]) >= 1000 and int(p["throughput"]) >= 125
    assert p["encrypted"] == "true"
    assert "discard" in SC["mountOptions"]
    assert SC["volumeBindingMode"] == "WaitForFirstConsumer"
    assert SC["allowVolumeExpansion"] is True
    assert SC["provisioner"] == "ebs.csi.aws.com"
