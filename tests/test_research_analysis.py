"""Small deterministic fixtures for the calculations extracted from H1–H8."""
import ast
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research_analysis import statistics, transforms
from research_analysis.hypotheses import (
    h1_power_law as h1, h2_competition_profits as h2, h3_durability as h3,
    h4_named_companies as h4, h5_indefinite_optimism as h5, h6_stagnation as h6,
    h7_sales_vs_product as h7, h8_computers_complement as h8,
)
from tools.sql_rebuild import frame_evidence

ROOT = Path(__file__).resolve().parents[1]


def test_incomplete_end_year_and_nearest_filing():
    panel = pd.DataFrame({"cik": [1, 2, 1], "year": [2014, 2014, 2015],
                          "val": [100, 20, 110], "entityName": ["A", "B", "A"]})
    fixes = pd.DataFrame(columns=["action", "val", "entityName", "year"])
    history = pd.concat([panel.iloc[:2].assign(year=2012), panel])
    result, base, end = h1.coverage(fixes, history)
    assert base == end == 2014
    assert transforms.value_near(panel, 2015).to_dict() == {1: 110., 2: 20.}
    assert "h1_scale_fixes" in result.tables
    assert statistics.top_share([1, 3], k=1) == .75


def test_competition_preserves_order_and_as_filed_identity():
    raw = pd.DataFrame(dict(cik=[1288776, 2, 3, 4], year=2015, entityName=list("abcd"),
                            revenue=[2e7, 2e7, 1e7, 1e13], assets=1e8,
                            op_income=1e6, net_income=1e5))
    original = raw.copy()
    sic = pd.Series("7372", index=raw.cik)
    _, fin = h2.firm_sample(raw, sic)
    assert fin.cik.tolist() == [1288776, 2, 3]
    assert fin["rank"].tolist() == [1, 2, 3]
    assert fin.share.sum() == pytest.approx(1)
    assert "share_bin" in h2.margin_bands(fin) and "share_bin" not in fin
    assert 1652044 in transforms.clean_financials(raw, sic).cik.values
    pd.testing.assert_frame_equal(raw, original)


def test_survival_does_not_need_chart():
    ranks = pd.DataFrame({2025: [2, 1, 21]}, index=[1, 2, 3])
    assert h3.new_entrants(2025, {2: "beta"}, ranks, [1]) == ["Beta (1)"]


def test_calendar_uses_available_trading_days():
    start = pd.Timestamp("2014-09-16")
    prices = pd.Series([1., 3.], index=pd.to_datetime(["2014-09-15", "2014-09-17"]))
    *_, calendar, spy = h4.company_universe(start, lambda ticker: prices)
    assert list(calendar) == [prices.index[-1]]
    pd.testing.assert_series_equal(spy, prices)


def test_ipo_weighting():
    years = [1980, 1981, 1995, 2001, 2014, 2022]
    t9 = pd.DataFrame(dict(year=years, n_ipos=[1, 3, 1, 1, 1, 1],
                           pct_eps_negative=[0, 100, 50, 50, 50, 50]))
    t15 = pd.DataFrame(dict(year=years, n_spacs=1, proceeds_bn=2))
    _, eras = h5.ipo_eras(t15, t9)
    assert eras.iloc[0].pct_unprofitable == 75


def test_different_annual_coverage_rules():
    series = pd.Series([1., 2., 4., 6.], index=pd.to_datetime(
        ["2019-01-01", "2020-01-01", "2020-02-01", "2021-01-01"]))
    assert h6.annual(series).to_dict() == {2019: 1., 2020: 3.}
    assert h8.annual(series).to_dict() == {2020: 3.}
    rates = h6.growth_table(pd.Series({2014: 100., 2016: 121.}), [(2014, None)])
    assert rates.growth_pct_per_year.iloc[0] == pytest.approx(10)


def test_expense_disclosures_are_not_imputed():
    fin = pd.DataFrame(dict(cik=[1, 2, 3], year=2020, sic="7372", revenue=100.))
    def tag(name, values):
        return fin[["cik", "year"]].assign(**{name: values})
    _, both, all_rows = h7.firm_sample(fin, tag("rd", [1., np.nan, 0.]),
                                       tag("sga", 8.), tag("sm", 2.))
    assert both.cik.tolist() == [1]
    assert all_rows.rd_int.isna().sum() == 1
    assert "sm" not in fin


@pytest.mark.parametrize("change", ["order", "value", "type", "missing", "key"])
def test_fingerprint_detects_drift(change):
    df = pd.DataFrame({"value": [1, 2]})
    changed = {"order": df.iloc[::-1], "value": df + 1, "type": df.astype(float),
               "missing": df.replace(1, np.nan), "key": df.set_axis([1, 2])}[change]
    assert frame_evidence({"x": df}) != frame_evidence({"x": changed})


@pytest.mark.parametrize("path", sorted((ROOT / "notebooks").glob("0*.ipynb")), ids=lambda p: p.stem)
def test_thin_callers(path):
    cells = json.loads(path.read_bytes())["cells"]
    code = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code")
    assert "analysis.summarize(" in code and "charts.plot_" in code
    assert not any(isinstance(node, (ast.FunctionDef, ast.Lambda)) for node in ast.walk(ast.parse(code)))
    assert not any(x in code for x in (".groupby(", ".merge(", ".pivot_table(", ".read_sql("))
