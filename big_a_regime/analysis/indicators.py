"""技术指标：ADX、摆动高低点、价格结构与均线排列。"""

import numpy as np
import pandas as pd


def adx(df, n=14):
    h, l, c = df.H, df.L, df.C
    up, dn = h.diff(), -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()],
                   axis=1).max(axis=1)
    w = lambda s: s.ewm(alpha=1 / n, adjust=False).mean()
    atr = w(tr).replace(0, np.nan)
    pdi = 100 * w(pd.Series(plus_dm, index=df.index)) / atr
    mdi = 100 * w(pd.Series(minus_dm, index=df.index)) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return float(w(dx).iloc[-1]), float(pdi.iloc[-1]), float(mdi.iloc[-1])


def swings(df, k=5, keep=6):
    h, l = df.H.values, df.L.values
    hs, ls = [], []
    for i in range(k, len(df) - k):
        if h[i] == max(h[i - k:i + k + 1]):
            hs.append((df.index[i], h[i]))
        if l[i] == min(l[i - k:i + k + 1]):
            ls.append((df.index[i], l[i]))
    return hs[-keep:], ls[-keep:]


def structure(hs, ls):
    if len(hs) < 2 or len(ls) < 2:
        return "样本不足"
    hh, hl = hs[-1][1] > hs[-2][1], ls[-1][1] > ls[-2][1]
    if hh and hl:
        return "HH+HL"
    if not hh and not hl:
        return "LH+LL"
    return "混合"


def arrangement(c, ma20, ma60, last):
    if len(c) < 60:
        return "数据不足"
    if last > ma20 > ma60:
        return "多头"
    if last < ma20 < ma60:
        return "空头"
    return "交织"
