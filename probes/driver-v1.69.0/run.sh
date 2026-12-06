#!/usr/bin/env bash
# Runs the probe and the driver's own Multi-AZ, failover and TRIM unit tests at tag v1.69.0.
# Needs git and Go. Clones the driver into a temp directory and deletes it afterwards.
# No AWS credentials, no cluster, no AWS calls: the cloud layer is the driver's own mock.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
TAG=${TAG:-v1.69.0}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
git clone -q --depth 1 --branch "$TAG" https://github.com/kubernetes-sigs/aws-ebs-csi-driver "$WORK/driver"
cd "$WORK/driver"
echo "# aws-ebs-csi-driver $(git describe --tags) $(git rev-parse --short HEAD)"
cp "$HERE/probe_test.go" pkg/driver/zz_probe_test.go
echo
echo "## probe: StorageClass parameters through the controller"
SC_DIR="$HERE/../../k8s" go test ./pkg/driver -run TestProbeStorageClasses -v -count=1 | grep -E "zz_probe_test|^(--- |\s+--- |PASS|FAIL|ok)" || true
echo
echo "## the driver's own tests for Multi-AZ, failover, TRIM and standby zone selection"
go test ./pkg/driver ./pkg/cloud -run 'MultiAZ|Failover|Trim|Standby' -v -count=1 | grep -E "^(--- |ok|FAIL)"
