# Analytical inventory at I01

The initial implementation is Git checkpoint 5dfeec7. Rows refer to zero-based cell positions in both versions. The dependencies column lists direct helper calls or input providers in the original code. The refactored notebook supplies the arguments shown in the caller column. The output column lists the original table, figure or summary names. H8 also emits dynamically named quintile tables.

## H1 power law

[Analysis](hypotheses/h1_power_law.py) · [Figures](presentation/h1_power_law.py) · [Notebook](../notebooks/01_H1_power_law.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | Initialize inputs | tc.style | In memory |
| 3 | `analysis.coverage(fixes, panel)` | tc.public_float_panel | 'h1_scale_fixes' |
| 5 | `analysis.distributions(BASE, END, panel)` | tc.tail_fit, tc.compare_tails, tc.top_share | 'h1a_distribution_by_year' |
| 7 | `charts.plot_ccdf(BASE, END, fits, panel, plt, tc)` | tc.ccdf | 'h1_fig1_ccdf' |
| 9 | `charts.plot_concentration(BASE, dist, plt, tc)` | Earlier cell values | 'h1_fig2_concentration' |
| 11 | `analysis.wealth_creation(BASE, END, panel)` | tc.value_near | 'h1b_wealth_creation', 'h1b_top15_creators' |
| 13 | `charts.plot_wealth(BASE, END, cohort_n, d_surv, net_lower, net_neutral, plt, tc, wc)` | Earlier cell values | 'h1_fig3_wealth_creation' |
| 15 | `analysis.simulate_portfolios(a, b)` | Earlier cell values | 'h1c_portfolio_simulation' |
| 17 | `charts.plot_simulation(a, b, large, plt, small, tc)` | Earlier cell values | 'h1_fig4_portfolios' |
| 19 | `analysis.yc_outcomes(yc)` | tc.yc_companies | 'h1_yc_outcomes_by_year' |
| 21 | `charts.plot_outcomes(mature, out, plt, tc)` | Earlier cell values | 'h1_fig5_yc_outcomes' |
| 23 | `analysis.yc_tail(yc)` | tc.tail_fit, tc.compare_tails, tc.top_share | 'h1_yc_batches' |
| 24 | `charts.plot_batches(by, f_yc, plt, tc, ts)` | tc.ccdf | 'h1_fig6_yc_tail_batches' |
| 26 | `analysis.summarize(BASE, END, dist, out, post, pre, sim, top, wc, yc_stats)` | Earlier cell values | 'h1' |

## H2 competition profits

[Analysis](hypotheses/h2_competition_profits.py) · [Figures](presentation/h2_competition_profits.py) · [Notebook](../notebooks/02_H2_competition_profits.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | Initialize inputs | tc.style | In memory |
| 3 | `analysis.census_inputs(tc.census_get)` | tc.census_get | In memory |
| 4 | `analysis.industry_margins(con, m)` | tc.fe_ols | 'h2a_industry_cross_section', 'h2a_cross_section_slopes' |
| 6 | `analysis.first_differences(xs)` | tc.fe_ols | 'h2a_first_differences' |
| 8 | `charts.plot_census(fd, plt, tc, xs)` | Earlier cell values | 'h2_fig1_census_margins' |
| 10 | `analysis.firm_sample(raw, sic)` | tc.annual_financials, tc.sec_sic | In memory |
| 12 | `analysis.regressions(fin)` | tc.fe_ols | 'h2b_firm_regressions' |
| 14 | `analysis.margin_bands(fin)`<br>`charts.plot_margins(fin, plt, tc)` | Earlier cell values | 'h2_fig2_share_margin' |
| 16 | `analysis.airline_comparison(allfin, sic)` | tc.annual_financials | 'h2c_airlines_vs_bigtech' |
| 17 | `charts.plot_airlines(cmpm, plt, tc)` | Earlier cell values | 'h2_fig3_airlines_bigtech' |
| 19 | `analysis.summarize(cmpm, cs, fdr, fin, reg)` | Earlier cell values | 'h2' |

## H3 durability

[Analysis](hypotheses/h3_durability.py) · [Figures](presentation/h3_durability.py) · [Notebook](../notebooks/03_H3_durability.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | `analysis.firm_sample(fin)` | tc.style, tc.financial_panel | In memory |
| 3 | `analysis.persistence(fin)` | tc.fe_ols | 'h3a_top_decile_persistence', 'h3a_mean_reversion' |
| 4 | `charts.plot_persistence(pers, plt, rev, tc)` | Earlier cell values | 'h3_fig1_roa_persistence' |
| 6 | `analysis.leadership(fin)` | Earlier cell values | 'h3b_leader_persistence' |
| 7 | `charts.plot_leadership(H, by, plt, tc)` | Earlier cell values | 'h3_fig2_leader_persistence' |
| 9 | `analysis.survival(pf)` | tc.public_float_panel | 'h3c_top20_2014', 'h3c_top_survival' |
| 10 | `analysis.new_entrants(END, names, rank, top14)`<br>`charts.plot_survival(END, entrants, plt, t20, tc)` | Earlier cell values | 'h3_fig3_top20' |
| 12 | `analysis.payback(END, cf, names, pf, sic)` | tc.cash_flows, tc.value_near, tc.sec_sic, tc.SUCCESSOR.items, tc._final | 'h3d_cashflow_payback' |
| 13 | `charts.plot_payback(pb, plt, tc)` | Earlier cell values | 'h3_fig4_payback' |
| 15 | `analysis.summarize(END, dom, entrants, fin, grp, lp, pb, pers, pre_post, rev, surv, t20)` | Earlier cell values | 'h3' |

## H4 named companies

[Analysis](hypotheses/h4_named_companies.py) · [Figures](presentation/h4_named_companies.py) · [Notebook](../notebooks/04_H4_named_companies.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | Initialize inputs | tc.style | In memory |
| 3 | `analysis.company_universe(START, tc.yahoo_close)` | current().prices, tc.yahoo_close, current | In memory |
| 5 | `analysis.price_paths(AIRLINES, DEALS, LATER, MANUAL_START, NAMES, REF, START, cal, spy, tc.stooq_close, tc.yahoo_close)` | tc.yahoo_close, tc.stooq_close | In memory |
| 7 | `analysis.scorecard(GROUPS, LATER, NAMES, W, W_cash, cal, notes, spy_tr)` | Earlier cell values | 'h4_scorecard', 'h4_deals_cash_alternative', 'h4_group_portfolios' |
| 9 | `charts.plot_groups(grp, plt, spy_tr, tc)` | Earlier cell values | 'h4_fig1_groups' |
| 11 | `charts.plot_comparison(GROUPS, plt, score, tc)` | Earlier cell values | 'h4_fig2_vs_spy' |
| 13 | `charts.plot_pairs(DEALS, NAMES, W, plt, spy_tr, tc)` | Earlier cell values | 'h4_fig3_pairs' |
| 15 | `analysis.summarize(END, START, alt, gs, missing, score)` | Earlier cell values | 'h4' |

## H5 indefinite optimism

[Analysis](hypotheses/h5_indefinite_optimism.py) · [Figures](presentation/h5_indefinite_optimism.py) · [Notebook](../notebooks/05_H5_indefinite_optimism.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | Initialize inputs | tc.style, current, markets.ritter | In memory |
| 3 | `analysis.ipo_eras(t15, t9)` | Earlier cell values | 'h5a_eras' |
| 4 | `charts.plot_eras(plt, t15, t9, tc)` | Earlier cell values | 'h5_fig1_unprofitable_ipos' |
| 6 | `charts.plot_returns(plt, t16, tc)` | Earlier cell values | 'h5_fig2_ritter_returns' |
| 8 | `analysis.cohorts(tc.REVENUE_TAGS, pf, tc.sec_frame, sic)` | tc.public_float_panel, tc.sec_sic, tc.sec_frame('NetIncomeLoss', f'CY{y}').groupby('cik').val.last, tc.sec_frame('NetIncomeLoss', f'CY{y}').groupby, tc.sec_frame | 'h5b_sec_cohorts' |
| 9 | `analysis.outcomes(c, t9)` | Earlier cell values | 'h5b_outcomes_by_size', 'h5b_outcomes' |
| 10 | `charts.plot_cohorts(by_year, out_all, plt, tc)` | Earlier cell values | 'h5_fig3_sec_cohorts' |
| 12 | `analysis.clean_energy(tc.SYNTHETIC, markets.energy, tc.yahoo_close)` | markets.energy, tc.yahoo_close | 'h5c_cleantech_returns' |
| 13 | `charts.plot_energy(CLEAN, ct, plt, px, solar, tc)` | Earlier cell values | 'h5_fig4_cleantech' |
| 15 | `analysis.summarize(by_year, c, ct, era, out, out_all, solar, t16, t9)` | Earlier cell values | 'h5' |

## H6 stagnation

[Analysis](hypotheses/h6_stagnation.py) · [Figures](presentation/h6_stagnation.py) · [Notebook](../notebooks/06_H6_stagnation.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | Initialize inputs | tc.style, EconomicReader | In memory |
| 3 | `analysis.productivity(economic_series)` | economic_series | 'h6a_productivity_growth', 'h6a_recent_productivity' |
| 4 | `charts.plot_productivity(g_lp, g_tfp, plt, tc)` | Earlier cell values | 'h6_fig1_productivity' |
| 6 | `analysis.prices(economic_series)` | economic_series | 'h6b_bits_vs_atoms' |
| 7 | `charts.plot_prices(END, ITEMS, plt, rel, tc)` | Earlier cell values | 'h6_fig2_bits_atoms' |
| 9 | `analysis.investment(economic_series)`<br>`charts.plot_investment(plt, shares, tc)` | economic_series | 'h6c_investment_shares', 'h6_fig3_investment' |
| 11 | `analysis.longevity(economic_series)`<br>`charts.plot_longevity(dec, le, plt, tc)` | economic_series | 'h6d_life_expectancy', 'h6_fig4_life_expectancy' |
| 13 | `analysis.summarize(bva, dec, g_lp_ex, grp_avg, le, missing, pick, prod, recent, shares)` | Earlier cell values | 'h6' |

## H7 sales vs product

[Analysis](hypotheses/h7_sales_vs_product.py) · [Figures](presentation/h7_sales_vs_product.py) · [Notebook](../notebooks/07_H7_sales_vs_product.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | `analysis.firm_sample(fin, rd, sga, sm)` | tc.style, tc.financial_panel, tc.annual_tag | In memory |
| 3 | `analysis.intensity(both)` | Earlier cell values | 'h7a_intensity_by_sector_year' |
| 4 | `charts.plot_intensity(med, plt, tc)` | Earlier cell values | 'h7_fig1_intensity' |
| 6 | `analysis.growth(both, d)` | tc.fe_ols | 'h7b_growth_regressions' |
| 8 | `analysis.efficiency(big, both, d)`<br>`charts.plot_efficiency(eff_y, plt, tc)` | Earlier cell values | 'h7c_sales_efficiency', 'h7_fig2_efficiency' |
| 10 | `analysis.valuation(both, pf)` | tc.public_float_panel, tc.fe_ols | 'h7d_valuation_regressions' |
| 11 | `charts.plot_coefficients(gr, plt, tc, vr)` | Earlier cell values | 'h7_fig3_coefficients' |
| 13 | `analysis.summarize(both, by_sector, eff_y, gr, med, sw_big, vr)` | Earlier cell values | 'h7' |

## H8 computers complement

[Analysis](hypotheses/h8_computers_complement.py) · [Figures](presentation/h8_computers_complement.py) · [Notebook](../notebooks/08_H8_computers_complement.ipynb)

| Cell | Caller | Dependencies | Outputs |
| --- | --- | --- | --- |
| 1 | Initialize inputs | tc.style, tc.labor_series(sid).dropna, current, tc.labor_series | In memory |
| 3 | `analysis.aggregate(tc.labor_series)` | Earlier cell values | 'h8a_aggregate_periods' |
| 4 | `charts.plot_aggregate(LAST, earn, epop, plt, prod, tc, unemp)` | Earlier cell values | 'h8_fig1_aggregate' |
| 6 | `analysis.occupations(END, ai, tc.labor_series, o14, o22, oE, onet, xw)` | tc.latest_oews_year, tc.soc_crosswalk, tc.soc_groups, tc.onet_scores, tc.aioe_scores, tc.oews_national | In memory |
| 7 | `analysis.quintiles(END, both, defl)` | Earlier cell values | label |
| 8 | `analysis.regressions(ok)` | tc.wls(reg[y], reg[spec].values, reg.emp_2014, spec).assign, tc.wls | 'h8b_regressions' |
| 9 | `analysis.movers(END, ok)` | Earlier cell values | 'h8b_movers' |
| 10 | `charts.plot_quintiles(END, plt, q_auto, q_comp, q_rep, tc)` | Earlier cell values | 'h8_fig2_quintiles' |
| 11 | `charts.plot_growth(END, plt, reg, tc)` | Earlier cell values | 'h8_fig3_scatter' |
| 13 | `analysis.exposure(END, both, defl, quint_table, wz)` | tc.wls | 'h8c_regressions', 'h8c_most_exposed' |
| 14 | `charts.plot_exposure(AI, END, plt, q_post, q_pre, tc)` | Earlier cell values | 'h8_fig4_ai' |
| 16 | `analysis.summarize(AI, END, LAST, R, agg, cov, levels, movers, ok, q_auto, q_comp, q_pay, q_rep, reg, yrs)` | Earlier cell values | 'h8' |

## Shared functions at the original checkpoint

| Function | Location after extraction |
| --- | --- |
| `load_env` | `thiel_common.py` |
| `_need` | `thiel_common.py` |
| `sec_frame` | `thiel_common.py` |
| `public_float_panel` | `thiel_common.py` |
| `total_assets` | `thiel_common.py` |
| `check_against_assets` | `thiel_common.py` |
| `_final` | `research_analysis/transforms.py` |
| `link_successors` | `research_analysis/transforms.py` |
| `value_near` | `research_analysis/transforms.py` |
| `fix_scale_errors` | `research_analysis/transforms.py` |
| `yc_companies` | `thiel_common.py` |
| `census_get` | `thiel_common.py` |
| `sec_sic` | `thiel_common.py` |
| `annual_financials` | `thiel_common.py` |
| `financial_panel` | `thiel_common.py` |
| `annual_tag` | `thiel_common.py` |
| `cash_flows` | `thiel_common.py` |
| `fe_ols` | `research_analysis/statistics.py` |
| `fred` | `thiel_common.py` |
| `bls_series` | `thiel_common.py` |
| `_fred_raw` | `thiel_common.py` |
| `_synthetic_fred` | `thiel_common.py` |
| `yahoo_close` | `thiel_common.py` |
| `stooq_close` | `thiel_common.py` |
| `_synthetic_px` | `thiel_common.py` |
| `tail_fit` | `research_analysis/statistics.py` |
| `compare_tails` | `research_analysis/statistics.py` |
| `top_share` | `research_analysis/statistics.py` |
| `ccdf` | `research_analysis/statistics.py` |
| `style` | `thiel_common.py` |
| `save_fig` | `thiel_common.py` |
| `save_table` | `thiel_common.py` |
| `save_summary` | `thiel_common.py` |
| `_synthetic_frame` | `thiel_common.py` |
| `_synthetic_sic` | `thiel_common.py` |
| `_synthetic_census` | `thiel_common.py` |
| `labor_series` | `thiel_common.py` |
| `oews_national` | `thiel_common.py` |
| `latest_oews_year` | `thiel_common.py` |
| `soc_crosswalk` | `thiel_common.py` |
| `onet_scores` | `thiel_common.py` |
| `aioe_scores` | `thiel_common.py` |
| `soc_groups` | `research_analysis/transforms.py` |
| `wls` | `research_analysis/statistics.py` |
| `_synthetic_h8` | `thiel_common.py` |
