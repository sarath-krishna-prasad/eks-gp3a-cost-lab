import pytest

import gp3a_breakeven as g


def test_gp3_includes_3000_iops_and_125_throughput():
    assert g.gp3(100) == pytest.approx(8.00)
    assert g.gp3(100, iops=4000, tput=225) == pytest.approx(8.00 + 5.00 + 6.00)


def test_gp3a_has_no_included_performance_and_a_cheaper_second_tier():
    assert g.gp3a(0) == pytest.approx(22.50)
    assert g.gp3a(0, iops=1000) == pytest.approx(12.50)
    assert g.gp3a(600) == pytest.approx(0.08 * 500 + 0.06 * 100 + 22.50)


def test_floor_and_unused_gb_match_the_numbers_in_the_write_up():
    assert g.floor(3000) == pytest.approx(22.50)
    assert g.floor(1000) == pytest.approx(12.50)
    assert round(g.unused_gb_to_pay_floor(3000)) == 281
    assert round(g.unused_gb_to_pay_floor(1000)) == 156


def test_rows_from_the_write_up():
    rows = {(p, u): (g.gp3(p), g.gp3a(u), g.gp3a(u, 1000)) for p, u in g.DEFAULT_PVCS}
    assert rows[(20, 8)] == pytest.approx((1.60, 23.14, 13.14))
    assert rows[(100, 40)] == pytest.approx((8.00, 25.70, 15.70))
    assert rows[(500, 200)] == pytest.approx((40.00, 38.50, 28.50))
    assert rows[(2000, 600)] == pytest.approx((160.00, 68.50, 58.50))


def test_small_pvcs_stay_on_gp3_and_big_empty_ones_move():
    lines = {line.split("|")[0].strip(): line for line in g.table(g.DEFAULT_PVCS)}
    assert lines["20Gi     8G"].endswith("gp3")
    assert lines["500Gi   200G"].endswith("gp3a")


def test_a_pvc_that_only_wins_at_1000_iops_says_so():
    line = next(x for x in g.table([(1000, 900)]) if "900G" in x)
    assert line.endswith("gp3a (only at 1000 IOPS)")


@pytest.mark.parametrize("prov,iops", [(500, 3000), (500, 1000), (1000, 3000), (2000, 1000)])
def test_breakeven_is_where_the_two_prices_meet(prov, iops):
    used = g.breakeven_used_gb(prov, iops)
    assert used is not None
    assert g.gp3a(used, iops) == pytest.approx(g.gp3(prov))
    assert g.gp3a(used - 1, iops) < g.gp3(prov) < g.gp3a(used + 1, iops)


def test_breakeven_is_none_when_the_floor_alone_costs_more():
    assert g.breakeven_used_gb(100, 3000) is None
    assert g.breakeven_used_gb(100, 1000) is None


def test_changing_a_rate_changes_the_answer():
    cheap_iops = g.Rates(gp3a_iops=0.001)
    assert g.floor(3000, 125, cheap_iops) == pytest.approx(3.0 + 7.5)
    assert g.gp3a(0, 3000, 125, cheap_iops) < g.gp3a(0)


def test_cli_prints_table_and_floor(capsys):
    assert g.main(["--pvc", "500:200"]) == 0
    out = capsys.readouterr().out
    assert "500Gi   200G | $  40.00 | $   38.50 | $   28.50 | gp3a" in out
    assert "$22.50/mo" in out and "$12.50/mo" in out


def test_cli_breakeven_flag_covers_the_full_volume_case(capsys):
    g.main(["--pvc", "2000:600", "--breakeven"])
    assert "always, even when the volume is full" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["500", "a:b", "100:200", "0:0", "-5:1"])
def test_cli_rejects_bad_pvc_values(bad, capsys):
    with pytest.raises(SystemExit) as e:
        g.main(["--pvc", bad])
    assert e.value.code == 2


def test_cli_rejects_iops_below_the_gp3a_minimum(capsys):
    with pytest.raises(SystemExit) as e:
        g.main(["--iops", "500"])
    assert e.value.code == 2
