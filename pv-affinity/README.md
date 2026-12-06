# pv-affinity

Starts a real `kube-apiserver` through controller-runtime's envtest and checks two things.

1. Can the zone in a PersistentVolume's `nodeAffinity` be edited after the PV exists?
   It is meant to simulate the fix you would reach for after a Multi-AZ volume fails over to
   its standby zone. With default feature gates the update is rejected. With the alpha gate
   `MutablePVNodeAffinity=true` it is accepted.
2. Does a server-side dry run of the `gp3a-large` StorageClass pass? It does, which only
   shows the YAML is valid. Kubernetes does not validate EBS parameters. The driver and EC2 do.

## Run it

```bash
go build -o pvaff .
go run sigs.k8s.io/controller-runtime/tools/setup-envtest@latest list     # pick a version
export KUBEBUILDER_ASSETS=$(setup-envtest use 1.37.0 -p path)
./pvaff
```

It needs the `kube-apiserver` and `etcd` binaries that `setup-envtest` downloads. It creates
nothing outside the throwaway control plane it starts and stops. My run is in
[`../evidence/pv-affinity-envtest-output.txt`](../evidence/pv-affinity-envtest-output.txt).
