"""H4 named companies. Inputs are supplied by the caller."""
import json
import pandas as pd
from ..results import Results


def company_universe(START, yahoo_close):
    result = Results()
    GROUPS = {
        "Monopolies and definite planners": ["GOOGL", "META", "AAPL", "AMZN", "MSFT", "TSLA", "EBAY+PYPL"],
        "Valued on distant cash flows":     ["LNKD", "TWTR"],
        "Fast growth, doubtful durability": ["GRPN", "ZNGA"],
        "Foils: airlines and the NYT":      ["AIRLINES", "NYT"],
    }
    LATER = {"PLTR": pd.Timestamp("2020-09-30")}
    AIRLINES = ["DAL", "UAL", "AAL", "LUV", "ALK", "JBLU"]
    NAMES = {"GOOGL": "Alphabet", "META": "Meta", "AAPL": "Apple", "AMZN": "Amazon", "MSFT": "Microsoft", "TSLA": "Tesla",
             "EBAY+PYPL": "eBay + PayPal", "LNKD": "LinkedIn", "TWTR": "Twitter", "GRPN": "Groupon", "ZNGA": "Zynga",
             "AIRLINES": "US airlines (6, equal weight)", "NYT": "New York Times", "PLTR": "Palantir", "SPY": "S&P 500 (SPY)",
             "QQQ": "Nasdaq-100 (QQQ)"}
    DEALS = {  # ticker: (closing date, cash per share, (acquirer ticker, shares per share) or None)
        "LNKD": (pd.Timestamp("2016-12-08"), 196.00, None),
        "TWTR": (pd.Timestamp("2022-10-27"), 54.20, None),
        "ZNGA": (pd.Timestamp("2022-05-23"), 3.50, ("TTWO", 0.0406)),
    }
    # Daily closes for the delisted tickers, from public copies of Yahoo's history (sources in the file's 'source' column):
    # LinkedIn to 7 Dec 2016, Twitter to 27 Oct 2022, Zynga to 23 May 2022. Their 16 Sep 2014 closes ($212.38, $50.83,
    # $3.02) match several other independent copies.
    # Last resort if a ticker has no daily history anywhere: its 16 Sep 2014 close (gives the end value but no path)
    MANUAL_START = {"LNKD": 212.38, "TWTR": 50.83, "ZNGA": 3.02}

    spy = yahoo_close("SPY")
    END = spy.index.max()
    cal = spy.loc[START:END].index                      # trading calendar
    result.log(f"Window: {START:%d %b %Y} to {END:%d %b %Y} ({(END - START).days / 365.25:.1f} years)")
    return result, AIRLINES, DEALS, END, GROUPS, LATER, MANUAL_START, NAMES, cal, spy


def price_paths(AIRLINES, DEALS, LATER, MANUAL_START, NAMES, REF, START, cal, spy, stooq_close, yahoo_close):
    result = Results()
    def path_from(px, start=START):
        px = px.reindex(cal.union(px.index)).ffill().reindex(cal).loc[start:]
        return px / px.iloc[0]

    def price_any(t, adjusted=True, until=None):
        s = yahoo_close(t, adjusted=adjusted)
        # a delisted ticker can be reused by a new security: reject series that run well past the deal date
        if until is not None and len(s) and s.index.max() > until + pd.Timedelta(days=30):
            result.log(f"{t}: Yahoo series runs to {s.index.max():%Y-%m-%d}, after the {until:%Y-%m-%d} deal; ignored as a different security")
            s = pd.Series(dtype=float)
        if len(s.loc[:START + pd.Timedelta(days=5)]) == 0 or len(s) < 50:
            if t in REF.ticker.values:                     # bundled daily history for delisted tickers
                s = REF[REF.ticker == t].set_index("date").close.rename(t)
            else:
                alt = stooq_close(t.lower() + ".us")
                if len(alt) > len(s): s = alt
        return s

    W, notes, missing = {}, {}, []
    spy_tr = path_from(spy)

    for t in ["GOOGL", "META", "AAPL", "AMZN", "MSFT", "TSLA", "GRPN", "NYT", "QQQ"]:
        s = price_any(t)
        if len(s.loc[:START]) == 0: missing.append(t); continue
        W[t] = path_from(s)

    # eBay + PayPal: one eBay share, plus one PayPal share from the 20 Jul 2015 spin-off (price only)
    ebay, pypl = price_any("EBAY", adjusted=False), price_any("PYPL", adjusted=False)
    if len(ebay.loc[:START]):
        e = ebay.reindex(cal).ffill(); p = pypl.reindex(cal).ffill().fillna(0)
        W["EBAY+PYPL"] = (e + p) / e.loc[START]
        notes["EBAY+PYPL"] = "price only (no dividends); PayPal added at the July 2015 spin-off"

    # Airlines: equal-weight buy and hold of six carriers
    air = [path_from(price_any(t)) for t in AIRLINES if len(price_any(t).loc[:START])]
    if air: W["AIRLINES"] = pd.concat(air, axis=1).mean(axis=1); notes["AIRLINES"] = f"{len(air)} carriers, equal weight"

    # Acquired firms: price to the deal date, deal value at closing, then proceeds in SPY (main) or cash (alt)
    W_cash = {}
    for t, (dd, cash, stock) in DEALS.items():
        s = price_any(t, adjusted=False, until=dd)
        if len(s) and s.index.max() > dd + pd.Timedelta(days=30): s = pd.Series(dtype=float)
        p0 = s.loc[:START].iloc[-1] if len(s.loc[:START]) else MANUAL_START.get(t)
        if p0 is None: missing.append(t); continue
        # with only a manual start price there is no daily path before the deal: anchor $1 on the start date
        pre = (s.reindex(cal).ffill().loc[START:dd] / p0) if len(s.loc[:START]) else pd.Series([1.0], index=[cal[0]])
        stock_val = 0.0
        if stock:
            a = price_any(stock[0], adjusted=False)
            stock_val = stock[1] * a.loc[:dd].iloc[-1]
        v_deal = (cash + stock_val) / p0
        post_idx = cal[cal > dd]
        if stock:
            a_tr = path_from(price_any(stock[0]), start=dd)            # acquirer total return from closing
            stock_part = stock_val / p0 * a_tr.reindex(post_idx)
            cash_spy = cash / p0 * (spy_tr.reindex(post_idx) / spy_tr.loc[:dd].iloc[-1])
            W[t] = pd.concat([pre, pd.Series(v_deal, index=[dd]), stock_part + cash_spy])
            W_cash[t] = pd.concat([pre, pd.Series(v_deal, index=[dd]), stock_part + cash / p0])
        else:
            W[t] = pd.concat([pre, pd.Series(v_deal, index=[dd]), v_deal * spy_tr.reindex(post_idx) / spy_tr.loc[:dd].iloc[-1]])
            W_cash[t] = pd.concat([pre, pd.Series(v_deal, index=[dd]), pd.Series(v_deal, index=post_idx)])
        W[t] = W[t][~W[t].index.duplicated(keep="last")]; W_cash[t] = W_cash[t][~W_cash[t].index.duplicated(keep="last")]
        notes[t] = f"acquired {dd:%d %b %Y}: ${cash:.2f} cash" + (f" + {stock[1]} {stock[0]}" if stock else "") + \
                   ("" if len(s.loc[:START]) else "; start price entered manually, no path before the deal")

    for t, d0 in LATER.items():
        s = price_any(t)
        if len(s): W[t] = path_from(s, start=max(d0, s.index.min()))

    W["SPY"] = spy_tr
    result.log("Built:", ", ".join(NAMES.get(k, k) for k in W))
    if missing: result.log("\nMISSING (fill MANUAL_START or check the ticker):", missing)
    return result, W, W_cash, missing, notes, spy_tr


def scorecard(GROUPS, LATER, NAMES, W, W_cash, cal, notes, spy_tr):
    result = Results()
    def stats(w, label):
        w = w.dropna()
        if w.empty: return None
        s0, s1 = w.index[0], w.index[-1]
        yrs = (s1 - s0).days / 365.25
        bench = spy_tr.loc[s1] / spy_tr.loc[:s0].iloc[-1]
        dd = (w / w.cummax() - 1).min()
        return {"name": NAMES.get(label, label), "ticker": label, "start": s0.date(), "end": s1.date(),
                "multiple": w.iloc[-1] / w.iloc[0], "cagr_pct": 100 * ((w.iloc[-1] / w.iloc[0]) ** (1 / yrs) - 1),
                "spy_multiple": bench, "vs_spy": (w.iloc[-1] / w.iloc[0]) / bench, "max_drawdown_pct": 100 * dd,
                "note": notes.get(label, "")}

    rows = []
    for g, members in GROUPS.items():
        for t in members:
            if t in W:
                r = stats(W[t], t); r["group"] = g; rows.append(r)
    for t in LATER:
        if t in W: r = stats(W[t], t); r["group"] = "Later addition (from listing)"; rows.append(r)
    for t in ["SPY", "QQQ"]:
        if t in W: r = stats(W[t], t); r["group"] = "Benchmarks"; rows.append(r)
    score = pd.DataFrame(rows)
    result.table(score, "h4_scorecard", index=False)

    alt = pd.DataFrame([{**stats(W_cash[t], t), "group": "proceeds held as cash"} for t in W_cash])
    result.table(alt, "h4_deals_cash_alternative", index=False)

    grp = {}
    for g, members in GROUPS.items():
        ws = [W[t].reindex(cal).ffill() for t in members if t in W]
        if ws: grp[g] = pd.concat(ws, axis=1).mean(axis=1)
    gs = pd.DataFrame([{**stats(w, g), "group": g, "n": sum(t in W for t in GROUPS[g])} for g, w in grp.items()])
    result.table(gs, "h4_group_portfolios", index=False)
    result.log("Equal-weight group portfolios bought on publication day:")
    result.log(gs[["name", "n", "multiple", "cagr_pct", "vs_spy", "max_drawdown_pct"]].round(2).to_string(index=False))
    result.show(score[["group", "name", "start", "end", "multiple", "cagr_pct", "vs_spy", "max_drawdown_pct", "note"]].round(2))
    return result, alt, grp, gs, score


def summarize(END, START, alt, gs, missing, score):
    result = Results()
    def _r(x):
        try: return round(float(x), 3)
        except Exception: return str(x)
    summary = {
        "window": [str(START.date()), str(END.date())],
        "missing": missing,
        "scorecard": [{k: _r(v) if k in ("multiple", "cagr_pct", "vs_spy", "max_drawdown_pct", "spy_multiple") else str(v)
                       for k, v in r.items()} for r in score.to_dict("records")],
        "groups": [{k: _r(v) if k in ("multiple", "cagr_pct", "vs_spy", "max_drawdown_pct", "spy_multiple") else str(v)
                    for k, v in r.items()} for r in gs.to_dict("records")],
        "deals_cash_alternative": [{"ticker": r["ticker"], "multiple": _r(r["multiple"]), "vs_spy": _r(r["vs_spy"])} for r in alt.to_dict("records")],
    }

    result.log(json.dumps(summary, indent=1, default=str))
    return result, summary
