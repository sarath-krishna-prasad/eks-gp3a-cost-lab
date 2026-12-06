#!/usr/bin/env python3
"""gp3 versus gp3a monthly cost for a PVC, from rates you can change.

gp3 bills the provisioned size and includes 3000 IOPS and 125 MB/s. gp3a bills the data
stored on the volume and includes no performance, so every provisioned IOPS and every
MB/s is paid for, with a floor of 1000 IOPS and 125 MB/s.

The default rates are the example rates on the EBS pricing page that I used in my
write-up (gp3 $0.08/GB-month; gp3a $0.08/GB-month for the first 500 GB used and $0.06
above, $0.005 per IOPS-month, $0.06 per MB/s-month). They are examples. Check your Region
and pass your own with the options below.

    ./gp3a_breakeven.py
    ./gp3a_breakeven.py --pvc 500:200 --pvc 1000:300 --iops 1000

Read-only arithmetic. No AWS calls.
"""
import argparse
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Rates:
    gp3_gb: float = 0.08
    gp3_iops: float = 0.005          # per IOPS above 3000
    gp3_tput: float = 0.06           # per MB/s above 125
    gp3_free_iops: int = 3000
    gp3_free_tput: int = 125
    gp3a_gb_low: float = 0.08        # first gp3a_tier_gb used
    gp3a_gb_high: float = 0.06       # above the tier
    gp3a_tier_gb: int = 500
    gp3a_iops: float = 0.005         # per provisioned IOPS, nothing included
    gp3a_tput: float = 0.06          # per provisioned MB/s, nothing included


DEFAULT_PVCS = [(20, 8), (50, 30), (100, 40), (200, 60), (500, 200), (1000, 300),
                (1000, 900), (2000, 600), (4000, 1200)]


def gp3(prov_gb, iops=3000, tput=125, r=Rates()):
    return (r.gp3_gb * prov_gb + r.gp3_iops * max(iops - r.gp3_free_iops, 0)
            + r.gp3_tput * max(tput - r.gp3_free_tput, 0))


def gp3a(used_gb, iops=3000, tput=125, r=Rates()):
    return (r.gp3a_gb_low * min(used_gb, r.gp3a_tier_gb)
            + r.gp3a_gb_high * max(used_gb - r.gp3a_tier_gb, 0)
            + r.gp3a_iops * iops + r.gp3a_tput * tput)


def floor(iops, tput=125, r=Rates()):
    """What a gp3a volume costs per month before it stores a single byte."""
    return r.gp3a_iops * iops + r.gp3a_tput * tput


def unused_gb_to_pay_floor(iops, tput=125, r=Rates()):
    """GB of unused gp3 space that costs as much as the gp3a performance floor."""
    return floor(iops, tput, r) / r.gp3_gb


def breakeven_used_gb(prov_gb, iops=3000, tput=125, r=Rates()):
    """Used GB at which gp3a costs the same as gp3 for this PVC. gp3a is cheaper below it.
    Returns None when gp3a is never cheaper, even for an empty volume."""
    target = gp3(prov_gb, iops, tput, r) - floor(iops, tput, r)
    if target <= 0:
        return None
    low_cap = r.gp3a_gb_low * r.gp3a_tier_gb
    if target <= low_cap:
        return target / r.gp3a_gb_low
    return r.gp3a_tier_gb + (target - low_cap) / r.gp3a_gb_high


def table(pvcs, iops_hi=3000, iops_lo=1000, r=Rates()):
    lines = [f"{'PVC size':>9} {'used':>6} | {'gp3':>8} | {'gp3a@' + str(iops_hi):>9} | "
             f"{'gp3a@' + str(iops_lo):>9} | cheaper"]
    for prov, used in pvcs:
        a, b, c = gp3(prov, r=r), gp3a(used, iops_hi, r=r), gp3a(used, iops_lo, r=r)
        winner = "gp3a" if min(b, c) < a else "gp3"
        note = " (only at %d IOPS)" % iops_lo if c < a <= b else ""
        lines.append(f"{prov:>7}Gi {used:>5}G | ${a:>7.2f} | ${b:>8.2f} | ${c:>8.2f} | "
                     f"{winner}{note}")
    return lines


def parse_pvc(text):
    try:
        prov, used = text.split(":")
        prov, used = float(prov), float(used)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"{text!r}: use PROVISIONED_GB:USED_GB, for example 500:200") from None
    if prov <= 0 or used < 0 or used > prov:
        raise argparse.ArgumentTypeError(f"{text!r}: need 0 <= used <= provisioned")
    return (int(prov) if prov == int(prov) else prov, int(used) if used == int(used) else used)


def main(argv=None):
    d = Rates()
    ap = argparse.ArgumentParser(description="gp3 versus gp3a monthly cost for a PVC.")
    ap.add_argument("--pvc", action="append", type=parse_pvc, metavar="PROV:USED",
                    help="a PVC as provisioned and used GB (repeatable); default is a sample set")
    ap.add_argument("--iops", type=int, default=1000,
                    help="the lower gp3a IOPS to compare (1000)")
    ap.add_argument("--breakeven", action="store_true",
                    help="also print, per PVC, the used GB below which gp3a is cheaper")
    for name in ("gp3_gb", "gp3a_gb_low", "gp3a_gb_high", "gp3a_iops", "gp3a_tput"):
        ap.add_argument("--" + name.replace("_", "-"), type=float, default=getattr(d, name),
                        help=f"rate in $ (default {getattr(d, name)})")
    a = ap.parse_args(argv)
    if a.iops < 1000:
        ap.error("gp3a needs at least 1000 IOPS")
    r = Rates(gp3_gb=a.gp3_gb, gp3a_gb_low=a.gp3a_gb_low, gp3a_gb_high=a.gp3a_gb_high,
              gp3a_iops=a.gp3a_iops, gp3a_tput=a.gp3a_tput)
    pvcs = a.pvc or DEFAULT_PVCS
    print("\n".join(table(pvcs, 3000, a.iops, r)))
    print("\nFixed performance floor per gp3a volume: 3000 IOPS+125 MB/s = $%.2f/mo, "
          "%d IOPS+125 MB/s = $%.2f/mo" % (floor(3000, 125, r), a.iops, floor(a.iops, 125, r)))
    print("Unused GB needed on gp3 to pay for that floor: %.0f GB (3000 IOPS), %.0f GB (%d IOPS)"
          % (unused_gb_to_pay_floor(3000, 125, r), unused_gb_to_pay_floor(a.iops, 125, r), a.iops))
    if a.breakeven:
        print("\nUsed GB below which gp3a is cheaper than gp3, per PVC:")
        for prov, _ in pvcs:
            for iops in (3000, a.iops):
                be = breakeven_used_gb(prov, iops, 125, r)
                if be is None:
                    text = "never, the floor alone costs more"
                elif be >= prov:
                    text = "always, even when the volume is full"
                else:
                    text = f"{be:,.0f} GB"
                print(f"  {prov:>7}Gi at {iops} IOPS: {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
