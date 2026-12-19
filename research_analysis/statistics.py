"""Shared statistics for notebook and sandbox callers."""
import numpy as np
import pandas as pd


def fe_ols(df: pd.DataFrame, y: str, xs: list, fes: list, cluster: str, tol=1e-8, maxit=500):
    """OLS of y on xs with any number of fixed effects absorbed by alternating demeaning
    (equivalent to reghdfe), standard errors clustered by `cluster`. Returns a coefficient table."""
    d = df[[y, *xs, *fes, cluster]].dropna().copy()
    cols = [y, *xs]
    Z = d[cols].astype(float)
    if fes:
        for _ in range(maxit):
            prev = Z.copy()
            for fe in fes:
                Z = Z - Z.groupby(d[fe].values).transform("mean")
            if np.abs(Z - prev).to_numpy().max() < tol:
                break
    Y, X = Z[y].values, Z[xs].values
    if not fes:
        X = np.column_stack([np.ones(len(X)), X]); xs = ["const", *xs]
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ Y
    e = Y - X @ b
    g = d[cluster].values
    meat = np.zeros((X.shape[1], X.shape[1]))
    for gi in pd.unique(g):
        s = X[g == gi].T @ e[g == gi]
        meat += np.outer(s, s)
    G, N, K = len(pd.unique(g)), len(Y), X.shape[1]
    V = XtX_inv @ meat @ XtX_inv * (G / (G - 1)) * ((N - 1) / (N - K))
    se = np.sqrt(np.diag(V))
    from scipy import stats
    t = b / se
    p = 2 * stats.t.sf(np.abs(t), G - 1)
    return pd.DataFrame({"coef": b, "se": se, "t": t, "p": p, "n": N, "clusters": G}, index=xs)


def tail_fit(x, xmin=None):
    """Clauset-Shalizi-Newman (2009) maximum-likelihood power-law fit of the upper tail.
    Returns alpha (pdf exponent), its standard error, xmin and the number of tail observations.
    alpha near 2 corresponds to Zipf's law for firm size (Axtell 2001)."""
    import powerlaw
    x = np.asarray(x, float); x = x[np.isfinite(x) & (x > 0)]
    fit = powerlaw.Fit(x, xmin=xmin, verbose=False)
    n = int((x >= fit.xmin).sum())
    return {"alpha": fit.power_law.alpha, "se": fit.power_law.sigma, "xmin": fit.xmin, "n_tail": n,
            "fit": fit}


def compare_tails(fit):
    """Likelihood-ratio test of power law vs lognormal (positive R favours power law)."""
    R, p = fit.distribution_compare("power_law", "lognormal", normalized_ratio=True)
    return {"R_pl_vs_lognormal": R, "p": p}


def top_share(x, k=None, frac=None):
    x = np.sort(np.asarray(x, float))[::-1]
    if frac is not None:
        k = max(1, int(round(frac * len(x))))
    return x[:k].sum() / x.sum()


def ccdf(x):
    x = np.sort(np.asarray(x, float))
    return x, 1 - np.arange(len(x)) / len(x)


def wls(y, X, w, names):
    """Weighted least squares with heteroskedasticity-robust (HC1) standard errors."""
    from scipy import stats
    X = np.column_stack([np.ones(len(y)), X]); w = np.asarray(w, float) / np.mean(w)
    sw = np.sqrt(w); Xw, yw = X * sw[:, None], np.asarray(y) * sw
    XtX_inv = np.linalg.inv(Xw.T @ Xw)
    b = XtX_inv @ Xw.T @ yw
    e = yw - Xw @ b
    n, k = Xw.shape
    V = XtX_inv @ (Xw.T * e**2) @ Xw @ XtX_inv * n / (n - k)
    se = np.sqrt(np.diag(V))
    p = 2 * stats.t.sf(np.abs(b / se), n - k)
    r2 = 1 - (e @ e) / (((yw - np.average(y, weights=w) * sw) ** 2).sum())
    return pd.DataFrame({"x": ["const", *names], "coef": b, "se": se, "p": p, "n": n, "r2": r2})
