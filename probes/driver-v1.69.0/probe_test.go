package driver

// Copied into pkg/driver of aws-ebs-csi-driver at tag v1.69.0 by run.sh.
// It feeds the parameters of this repo's StorageClass files to the driver's own controller
// with a mocked cloud layer, and prints what the controller hands to the cloud layer and
// what topology it returns for the PersistentVolume. No AWS calls, no cluster.

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/container-storage-interface/spec/lib/go/csi"
	"github.com/golang/mock/gomock"
	"github.com/kubernetes-sigs/aws-ebs-csi-driver/pkg/cloud"
	"github.com/kubernetes-sigs/aws-ebs-csi-driver/pkg/driver/internal"
	"sigs.k8s.io/yaml"
)

type sc struct {
	Parameters map[string]string `json:"parameters"`
}

func loadParams(t *testing.T, file string) map[string]string {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(os.Getenv("SC_DIR"), file))
	if err != nil {
		t.Fatal(err)
	}
	var s sc
	if err := yaml.Unmarshal(b, &s); err != nil {
		t.Fatal(err)
	}
	// The external-provisioner sidecar consumes csi.storage.k8s.io/* keys (fstype among them)
	// and sends them in the volume capability instead, so the driver never sees them here.
	for k := range s.Parameters {
		if strings.HasPrefix(k, "csi.storage.k8s.io/") {
			delete(s.Parameters, k)
		}
	}
	return s.Parameters
}

func zone(z string) *csi.Topology {
	return &csi.Topology{Segments: map[string]string{WellKnownZoneTopologyKey: z}}
}

func TestProbeStorageClasses(t *testing.T) {
	caps := []*csi.VolumeCapability{{
		AccessType: &csi.VolumeCapability_Mount{Mount: &csi.VolumeCapability_MountVolume{}},
		AccessMode: &csi.VolumeCapability_AccessMode{Mode: csi.VolumeCapability_AccessMode_SINGLE_NODE_WRITER},
	}}
	threeZones := &csi.TopologyRequirement{
		Requisite: []*csi.Topology{zone("us-east-1a"), zone("us-east-1b"), zone("us-east-1c")},
		Preferred: []*csi.Topology{zone("us-east-1a")},
	}
	cases := []struct {
		name   string
		params map[string]string
		disk   *cloud.Disk
	}{
		{"storageclass-gp3-multi-az.yaml", loadParams(t, "storageclass-gp3-multi-az.yaml"),
			&cloud.Disk{VolumeID: "vol-probe1", AvailabilityZone: "us-east-1a", CapacityGiB: 100,
				StandbyZones: []cloud.AvailabilityZone{{Name: "us-east-1b"}}}},
		{"storageclass-gp3a-large.yaml", loadParams(t, "storageclass-gp3a-large.yaml"),
			&cloud.Disk{VolumeID: "vol-probe2", AvailabilityZone: "us-east-1a", CapacityGiB: 100}},
		{"gp3a with only type set", map[string]string{"type": "gp3a"},
			&cloud.Disk{VolumeID: "vol-probe3", AvailabilityZone: "us-east-1a", CapacityGiB: 100}},
		{"trimOnAttach disabled on gp3a", map[string]string{"type": "gp3a", "iops": "1000", "trimOnAttach": "disabled"},
			&cloud.Disk{VolumeID: "vol-probe4", AvailabilityZone: "us-east-1a", CapacityGiB: 100}},
		{"configurationType multi-az-2", map[string]string{"type": "gp3", "configurationType": "multi-az-2"}, nil},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			mc := cloud.NewMockCloud(gomock.NewController(t))
			if tc.disk != nil {
				mc.EXPECT().CreateDisk(gomock.Any(), gomock.Any(), gomock.Any()).DoAndReturn(
					func(_ any, _ string, o *cloud.DiskOptions) (*cloud.Disk, error) {
						b, _ := json.Marshal(map[string]any{
							"VolumeType": o.VolumeType, "IOPS": o.IOPS, "Throughput": o.Throughput,
							"TrimOnAttach": o.TrimOnAttach, "ConfigurationType": o.ConfigurationType,
							"TopologyZones": o.TopologyZones})
						t.Logf("handed to the cloud layer: %s", b)
						return tc.disk, nil
					})
			}
			svc := ControllerService{cloud: mc, inFlight: internal.NewInFlight(), options: &Options{}}
			resp, err := svc.CreateVolume(t.Context(), &csi.CreateVolumeRequest{
				Name: "probe", CapacityRange: &csi.CapacityRange{RequiredBytes: 100 << 30},
				VolumeCapabilities: caps, Parameters: tc.params, AccessibilityRequirements: threeZones,
			})
			if err != nil {
				t.Logf("CreateVolume error: %v", err)
				return
			}
			var zs []string
			for _, tp := range resp.GetVolume().GetAccessibleTopology() {
				zs = append(zs, tp.GetSegments()[WellKnownZoneTopologyKey])
			}
			t.Logf("PV topology (becomes nodeAffinity): %v, isMultiAz=%q",
				zs, resp.GetVolume().GetVolumeContext()[IsMultiAZKey])
		})
	}
}
