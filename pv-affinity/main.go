// Starts a real kube-apiserver 1.37 (envtest) and checks whether a PV's
// zone nodeAffinity can be changed after creation, with and without the
// alpha MutablePVNodeAffinity gate. Also server-side dry-runs the manifests.
package main

import (
	"context"
	"fmt"
	"os"

	corev1 "k8s.io/api/core/v1"
	storagev1 "k8s.io/api/storage/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/client-go/kubernetes"
	"sigs.k8s.io/controller-runtime/pkg/envtest"
)

func pv(zone string) *corev1.PersistentVolume {
	return &corev1.PersistentVolume{
		ObjectMeta: metav1.ObjectMeta{Name: "pgdata-maz"},
		Spec: corev1.PersistentVolumeSpec{
			Capacity:                      corev1.ResourceList{corev1.ResourceStorage: resource.MustParse("500Gi")},
			AccessModes:                   []corev1.PersistentVolumeAccessMode{corev1.ReadWriteOnce},
			PersistentVolumeReclaimPolicy: corev1.PersistentVolumeReclaimRetain,
			StorageClassName:              "",
			PersistentVolumeSource: corev1.PersistentVolumeSource{CSI: &corev1.CSIPersistentVolumeSource{
				Driver: "ebs.csi.aws.com", VolumeHandle: "vol-0123456789abcdef0", FSType: "ext4"}},
			NodeAffinity: &corev1.VolumeNodeAffinity{Required: &corev1.NodeSelector{NodeSelectorTerms: []corev1.NodeSelectorTerm{{
				MatchExpressions: []corev1.NodeSelectorRequirement{{Key: "topology.kubernetes.io/zone", Operator: corev1.NodeSelectorOpIn, Values: []string{zone}}}}}}},
		},
	}
}

func run(gate bool) {
	env := &envtest.Environment{}
	if gate {
		env.ControlPlane.GetAPIServer().Configure().Append("feature-gates", "MutablePVNodeAffinity=true")
	}
	cfg, err := env.Start()
	if err != nil { fmt.Println("start:", err); os.Exit(1) }
	defer env.Stop()
	cs := kubernetes.NewForConfigOrDie(cfg)
	ctx := context.Background()
	v, _ := cs.Discovery().ServerVersion()
	fmt.Printf("\n### kube-apiserver %s, MutablePVNodeAffinity=%v\n", v.GitVersion, gate)

	// dry-run the gp3a StorageClass with explicit performance + discard
	sc := &storagev1.StorageClass{ObjectMeta: metav1.ObjectMeta{Name: "gp3a-big"}, Provisioner: "ebs.csi.aws.com",
		Parameters:   map[string]string{"type": "gp3a", "iops": "1000", "throughput": "125", "csi.storage.k8s.io/fstype": "ext4", "encrypted": "true"},
		MountOptions: []string{"discard"}}
	wffc := storagev1.VolumeBindingWaitForFirstConsumer; sc.VolumeBindingMode = &wffc
	if _, err := cs.StorageV1().StorageClasses().Create(ctx, sc, metav1.CreateOptions{DryRun: []string{"All"}}); err != nil {
		fmt.Println("StorageClass gp3a-big dry-run: ERROR", err)
	} else { fmt.Println("StorageClass gp3a-big dry-run: accepted (the API server does not validate EBS parameters; the CSI driver and EC2 do)") }

	if _, err := cs.CoreV1().PersistentVolumes().Create(ctx, pv("us-east-1a"), metav1.CreateOptions{}); err != nil {
		fmt.Println("create PV:", err); return }
	fmt.Println("created PV pgdata-maz pinned to topology.kubernetes.io/zone=us-east-1a")
	got, _ := cs.CoreV1().PersistentVolumes().Get(ctx, "pgdata-maz", metav1.GetOptions{})
	got.Spec.NodeAffinity.Required.NodeSelectorTerms[0].MatchExpressions[0].Values = []string{"us-east-1b"}
	if _, err := cs.CoreV1().PersistentVolumes().Update(ctx, got, metav1.UpdateOptions{}); err != nil {
		fmt.Println("update nodeAffinity us-east-1a -> us-east-1b (simulating post-failover fix): REJECTED")
		fmt.Println("  ", err)
	} else {
		fmt.Println("update nodeAffinity us-east-1a -> us-east-1b: ACCEPTED")
	}
}

func main() { run(false); run(true) }
