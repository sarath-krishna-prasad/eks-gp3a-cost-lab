#!/usr/bin/env python3
"""Do the new EBS fields exist in the EC2 API model, and do example requests pass the
client-side validation of botocore? Offline: no credentials, no network, no AWS calls.

The requests are checked with botocore's Stubber, which validates parameters against the
service model and then answers from a canned response. That proves the request shape is
valid for the model. It does not prove EC2 will accept it for your account or Region.

Needs botocore 1.44.16 or newer, the version where I first saw these fields.
"""
import sys

import botocore
import botocore.session
from botocore.stub import Stubber

MAZ_CREATE = {
    "AvailabilityZoneId": "use1-az1", "Size": 500, "VolumeType": "gp3",
    "MultiAvailabilityZoneConfiguration": {
        "ConfigurationType": "multi-az-1",
        "StandbyAvailabilityZones": [{"AvailabilityZoneId": "use1-az2"}]},
}
FAILOVER = {"VolumeId": "vol-stub", "SourceActiveAvailabilityZoneId": "use1-az1"}
GP3A_CREATE = {
    "AvailabilityZone": "us-east-1a", "Size": 1000, "VolumeType": "gp3a",
    "Iops": 1000, "Throughput": 125, "TrimOnAttach": "enabled",
}


def model():
    return botocore.session.get_session().get_service_model("ec2")


def new_members(m):
    wanted = ("MultiAvailabilityZoneConfiguration", "TrimOnAttach")
    return [k for k in m.operation_model("CreateVolume").input_shape.members if k in wanted]


def validate_examples():
    """Send the three example requests through a stubbed client. Returns what came back."""
    c = botocore.session.get_session().create_client(
        "ec2", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x")
    st = Stubber(c)
    st.add_response("create_volume", {"VolumeId": "vol-stub"}, MAZ_CREATE)
    st.add_response("failover_volumes", {"VolumeFailovers": []}, FAILOVER)
    st.add_response("create_volume", {"VolumeId": "vol-stub2"}, GP3A_CREATE)
    with st:
        return (c.create_volume(**MAZ_CREATE)["VolumeId"],
                c.failover_volumes(**FAILOVER)["VolumeFailovers"],
                c.create_volume(**GP3A_CREATE)["VolumeId"])


def main():
    m = model()
    print("botocore", botocore.__version__)
    print("VolumeType enum:", m.shape_for("VolumeType").enum)
    print("CreateVolume new members:", new_members(m))
    print("FailoverVolumes exists:", "FailoverVolumes" in m.operation_names)
    try:
        maz, failover, gp3a = validate_examples()
    except Exception as e:  # botocore raises ParamValidationError or stubber errors
        print("example request rejected by the model:", e)
        return 1
    print("multi-AZ gp3 CreateVolume request: valid ->", maz)
    print("FailoverVolumes request: valid ->", failover)
    print("gp3a CreateVolume with TrimOnAttach: valid ->", gp3a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
