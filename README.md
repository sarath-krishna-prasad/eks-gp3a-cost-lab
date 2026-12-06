# eks-gp3a-cost-lab

Small tools and experiments from when I looked at the two EBS launches of November 30, Multi-AZ volumes and the Adaptive Volume types `gp3a` and `io2a`, from the point of view of an EKS PersistentVolumeClaim.

Everything here runs offline or against a throwaway local control plane. There is no AWS account involved and nothing creates a volume.

## A correction before anything else

I first looked at this on December 1 against `aws-ebs-csi-driver` v1.68.1. At that point the driver had no code for Multi-AZ volumes, `TrimOnAttach`, or `gp3a`. Release v1.69.0 came out later that same day and adds all three. The StorageClass parameters are `configurationType: multi-az-1` and `trimOnAttach`, `gp3a` and `io2a` are accepted as `type`, and the node plugin runs `fstrim` on a timer (24h by default).

Since then I have read the v1.69.0 docs and source, and run the driver's own Multi-AZ, failover and TRIM unit tests at that tag. I also ran the StorageClass files in this repo through the v1.69.0 controller with a mocked cloud layer (`probes/driver-v1.69.0/`). That shows what the driver sends to EC2 and what zones it puts on the PersistentVolume. It does not show what EC2 or a cluster does with it. I have not run v1.69.0 against a real cluster or a real volume.

## What is in here

| Path | What it is |
| --- | --- |
| `gp3a_breakeven.py` | gp3 versus gp3a monthly cost for a PVC, with rates you can change |
| `k8s/storageclass-gp3a-large.yaml` | an opt-in StorageClass for large, mostly empty volumes |
| `k8s/storageclass-gp3-multi-az.yaml` | a Multi-AZ gp3 StorageClass for driver v1.69.0 and newer |
| `probes/driver-v1.69.0/` | runs these StorageClass files through the v1.69.0 controller with a mocked cloud layer |
| `model_check.py` | checks the new fields against the EC2 API model in botocore, offline |
| `trim-lab/trim_lab.sh` | shows when deleted data stops counting as used, on ext4 and XFS |
| `pv-affinity/` | a real kube-apiserver check that a PV's zone `nodeAffinity` is immutable |
| `evidence/` | the output of every run, with the date |

## What I found

**gp3a has a performance floor, so small volumes get more expensive.** gp3 includes 3000 IOPS and 125 MB/s in the storage price. gp3a includes nothing and has a minimum of 1000 IOPS and 125 MB/s. With the example rates on the EBS pricing page that is $12.50 to $22.50 a month before a single byte is stored, which is the price of 156 to 281 GB of unused space on gp3. A 20 GiB scratch PVC with 8 GB in it costs $1.60 on gp3 and $13.14 or more on gp3a. A 2 TiB volume with 600 GB in it is the opposite case, $160 against $58.50 to $68.50. I would not make gp3a the default StorageClass.

**Set `iops` and `throughput` explicitly.** The API reference says that omitting IOPS on gp3a gives you 3000, and you pay for all of it. With only `type: gp3a` set, the v1.69.0 controller sends neither value to the cloud layer (probe output), so that default would apply. My StorageClass sets 1000 and 125.

**On gp3a, free space only stops billing when the file system sends TRIM.** I simulated used-space billing with a sparse file behind a loop device. With default mount options, deleting a 1 GiB file freed nothing in the backing file until `fstrim` ran. With `mount -o discard`, ext4 freed it at once and XFS freed it between 10 and 30 seconds later. This is a simulation of file system behavior and not of EBS. In v1.69.0 the node plugin runs `fstrim` for you every 24 hours unless you change `node.fstrimInterval`, and it skips volumes attached with `TrimOnAttach` disabled. The driver docs recommend periodic TRIM over continuous TRIM for most workloads, because every TRIM uses provisioned IOPS. So my StorageClass no longer adds `discard`. A deleted file can keep billing until the next trim, which I have not measured on a real volume.

**A PV's `nodeAffinity` cannot be edited, and the driver now avoids needing to.** On a real kube-apiserver v1.37.0 the update is rejected with `field is immutable`. It is accepted when the alpha gate `MutablePVNodeAffinity` is on. That would have been a problem for a Multi-AZ volume pinned by hand to its active zone and then failed over. In the v1.69.0 probe, the controller returns both the active and the standby zone as the volume's topology (`[us-east-1a us-east-1b]`), so the PV can name both zones from the start. I read that in the controller code and saw it in the probe. I did not run the external-provisioner that turns it into `nodeAffinity`, and I have not seen it on a cluster.

## Run it

Python 3.10 or newer.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
ruff check .
python gp3a_breakeven.py --breakeven
python model_check.py
```

Your own PVC sizes and your own Region's rates:

```bash
python gp3a_breakeven.py --pvc 500:200 --pvc 1000:300 --iops 1000 \
  --gp3-gb 0.08 --gp3a-gb-low 0.08 --gp3a-gb-high 0.06 --gp3a-iops 0.005 --gp3a-tput 0.06
```

`--pvc` is provisioned GB and used GB. The default rates are the pricing page examples I used, not a quote for any Region. Check yours.

The TRIM lab needs root for `losetup`, `mkfs`, `mount` and `fstrim`, so it calls `sudo`. It touches only `/tmp/trimlab-<fs>.img` and `/tmp/trimlab-<fs>` and removes both when it exits. It takes about two minutes per file system.

```bash
./trim-lab/trim_lab.sh ext4
./trim-lab/trim_lab.sh xfs
```

The PV experiment is described in [`pv-affinity/README.md`](pv-affinity/README.md).

## Sample output

The calculator, with the example rates:

```text
 PVC size   used |      gp3 | gp3a@3000 | gp3a@1000 | cheaper
     20Gi     8G | $   1.60 | $   23.14 | $   13.14 | gp3
    100Gi    40G | $   8.00 | $   25.70 | $   15.70 | gp3
    500Gi   200G | $  40.00 | $   38.50 | $   28.50 | gp3a
   1000Gi   900G | $  80.00 | $   86.50 | $   76.50 | gp3a (only at 1000 IOPS)
   2000Gi   600G | $ 160.00 | $   68.50 | $   58.50 | gp3a

Fixed performance floor per gp3a volume: 3000 IOPS+125 MB/s = $22.50/mo, 1000 IOPS+125 MB/s = $12.50/mo
Unused GB needed on gp3 to pay for that floor: 281 GB (3000 IOPS), 156 GB (1000 IOPS)
```

The TRIM lab on XFS:

```text
### mount with default options (what the EBS CSI driver does unless you add mountOptions)
after writing 1 GiB:               1088 MiB allocated in backing file
after rm + sync:                   1088 MiB allocated in backing file
after fstrim:                      64 MiB allocated in backing file
### mount -o discard (StorageClass mountOptions: [discard])
online discard, 10s after rm:   1088 MiB allocated in backing file
online discard, 30s after rm:   64 MiB allocated in backing file
```

The PV experiment:

```text
### kube-apiserver v1.37.0, MutablePVNodeAffinity=false
update nodeAffinity us-east-1a -> us-east-1b (simulating post-failover fix): REJECTED
   PersistentVolume "pgdata-maz" is invalid: nodeAffinity: ... field is immutable, except for updating from beta label to GA
### kube-apiserver v1.37.0, MutablePVNodeAffinity=true
update nodeAffinity us-east-1a -> us-east-1b: ACCEPTED
```

Full outputs are in [`evidence/`](evidence/).

## Tests

`pytest` runs 25 tests. They cover the cost formulas against the numbers above, the break-even point, the command line options and their error cases, the EC2 model fields, example `CreateVolume` and `FailoverVolumes` requests validated by botocore's `Stubber`, a malformed request being rejected, and both StorageClass files (opt-in, performance set, `WaitForFirstConsumer`, encrypted, Multi-AZ only on a type that supports it). CI runs them on Python 3.10 and 3.13 and runs `shellcheck` on the TRIM script. CI does not run the TRIM lab, the PV experiment or the driver probe, because they need root, downloaded control plane binaries, or a clone of the driver. The probe is `probes/driver-v1.69.0/run.sh`; it needs git and Go.

## Limits

- The prices are examples from the pricing page. They change by Region and over time.
- `model_check.py` shows that a request is valid for the botocore model. It does not show that EC2 accepts it for your account.
- The TRIM lab simulates used-space billing with allocated blocks in a file. EBS reports `VolumeConsumedBytes` its own way, so compare that metric with `df` on a real volume before trusting any saving.
- I have not tested Multi-AZ volumes, `FailoverVolumes`, or driver v1.69.0 on a real cluster. The probe uses the driver's own mock of the cloud layer.
- I have not checked what Amazon Linux 2023 or Bottlerocket do about periodic TRIM on their own.
- EKS Auto Mode uses a different storage provisioner (`ebs.csi.eks.amazonaws.com`). When I looked, its documented `type` list did not include `gp3a`. I have not rechecked.
- The Multi-AZ limitation list in the EBS docs (managed instances, Auto Scaling groups, Spot, copy volume) is something I read and did not test.

## Sources

- AWS What's New, November 30, 2026: Amazon EBS multi-Availability Zone volumes, Adaptive Volumes, and TRIM support for all volume types
- Amazon EBS User Guide: Multi-AZ volumes, and General Purpose SSD volumes
- Amazon EBS pricing page, the gp3 and gp3a examples
- Amazon EC2 API Reference: CreateVolume and FailoverVolumes, through the botocore 1.44.19 model
- `kubernetes-sigs/aws-ebs-csi-driver` v1.69.0: `CHANGELOG.md`, `docs/parameters.md`, `docs/trim.md`, `docs/options.md`, `docs/install.md`, `pkg/driver/controller.go`, `pkg/cloud/cloud.go`
- Kubernetes v1.37.0 `kube-apiserver` feature gates, `MutablePVNodeAffinity`

## License

MIT
