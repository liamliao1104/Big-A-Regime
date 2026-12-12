"""同花顺 fuyao 数据接口：指数 K 线与全市场 dump 缓存。"""

import os
import time

import numpy as np
import pandas as pd
import requests

from big_a_regime.core.config import BASE_URL


class FuyaoError(RuntimeError):
    def __init__(self, code, msg):
        super().__init__(f"fuyao code={code} {msg}")
        self.code = code


def validate_api_key(k):
    """提前拦截无效 key：占位符、中文、空值，别等到 requests 层抛 UnicodeEncodeError"""
    if not k or not str(k).strip():
        raise SystemExit(
            "未提供 API Key。\n"
            "  获取：https://fuyao.aicubes.cn → 「API Key 管理」\n"
            "  用法：export FUYAO_API_KEY=你的key  或  --api-key 你的key"
        )
    k = str(k).strip()
    if not k.isascii():
        raise SystemExit(
            f"API Key 含非 ASCII 字符：{k!r}\n"
            "这通常是直接复制了文档里的占位符（如「你的key」）没替换。\n"
            "请填入真实 key，例如：--api-key sk-xxxxxxxxxxxx\n"
            "获取地址：https://fuyao.aicubes.cn → 「API Key 管理」"
        )
    if len(k) < 8:
        raise SystemExit(f"API Key 过短（{len(k)} 字符）：{k!r}，可能不是完整 key。")
    return k


def _get(path, params, api_key, retries=3):
    for i in range(retries):
        try:
            r = requests.get(BASE_URL + path, params=params,
                             headers={"X-api-key": api_key}, timeout=30)
        except requests.RequestException as e:
            if i == retries - 1:
                raise FuyaoError(-1, f"网络失败: {e}")
            time.sleep(1.5 * (i + 1))
            continue
        if r.status_code == 429:
            time.sleep(2 * (i + 1))
            continue
        try:
            j = r.json()
        except ValueError:
            raise FuyaoError(-1, f"非JSON响应: {r.text[:200]}")
        if j.get("code") == 0:
            return j["data"]
        if j.get("code") == 4001:          # 限流
            time.sleep(2 * (i + 1))
            continue
        raise FuyaoError(j.get("code"), j.get("message"))
    raise FuyaoError(-1, "重试耗尽")


def fetch_indices(codes, api_key, start_ms, end_ms):
    """指数批量历史K线，返回 {thscode: DataFrame}

    保留 volume/turnover —— 量能维度依赖 turnover（成交额）。
    """
    data = _get("/api/a-share-index/prices/historical-batch",
                {"thscodes": ",".join(codes), "interval": "1d",
                 "start": start_ms, "end": end_ms}, api_key)
    out, empty = {}, []
    for grp in data.get("item", []):
        tc = grp.get("thscode")
        rows = grp.get("item") or []
        if not rows:
            empty.append(tc)
            continue
        df = pd.DataFrame(rows)
        df["date"] = (pd.to_datetime(df["date_ms"], unit="ms", utc=True)
                      .dt.tz_convert("Asia/Shanghai").dt.normalize().dt.tz_localize(None))
        df = df.rename(columns={"open_price": "O", "high_price": "H",
                                "low_price": "L", "close_price": "C",
                                "volume": "V", "turnover": "T"})
        keep = [c for c in ["O", "H", "L", "C", "V", "T"] if c in df.columns]
        out[tc] = df.sort_values("date").set_index("date")[keep]
    return out, empty


def _dump_url(kind, api_key):
    """取 S3 预签名链接（有效期约5分钟，不可缓存）"""
    data = _get(f"/api/dump/market-dumps/{kind}/download-url", {}, api_key)
    for k in ("download_url", "url", "pre_signed_url", "presigned_url", "downloadUrl"):
        if isinstance(data, dict) and data.get(k):
            return data[k]
    if isinstance(data, str) and data.startswith("http"):
        return data

    def _scan(o):                    # 兜底：不认字段名，递归找第一个 http 链接
        if isinstance(o, str):
            return o if o.startswith("http") else None
        if isinstance(o, dict):
            for v in o.values():
                r = _scan(v)
                if r:
                    return r
        if isinstance(o, list):
            for v in o:
                r = _scan(v)
                if r:
                    return r
        return None

    u = _scan(data)
    if u:
        return u
    raise FuyaoError(-1, f"dump 响应里找不到 http 链接，实际返回：{str(data)[:300]}")


def _filter_recent(table, keep_days):
    """在 Arrow 层裁掉老数据，避免把 10 年全量 dump 整个转成 pandas 撑爆内存

    300 个交易日约 440 自然日，这里取 2 倍余量覆盖节假日。
    """
    import pyarrow.compute as pc
    cutoff_ms = int((time.time() - keep_days * 2 * 86400) * 1000)
    return table.filter(pc.greater_equal(table["date_ms"], cutoff_ms))


def _read_dump(url, cache_dir, keep_days=300):
    """下载并读取 dump parquet，返回最近 keep_days 个交易日的 DataFrame"""
    import pyarrow.parquet as pq
    dst = os.path.join(cache_dir, "_incoming.parquet")
    with requests.get(url, stream=True, timeout=180) as r:
        r.raise_for_status()
        with open(dst, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    table = pq.read_table(dst, columns=["thscode", "date_ms", "close_price"])
    os.remove(dst)
    df = _filter_recent(table, keep_days).to_pandas()
    df["date"] = (pd.to_datetime(df["date_ms"], unit="ms", utc=True)
                  .dt.tz_convert("Asia/Shanghai").dt.normalize().dt.tz_localize(None))
    return df[["thscode", "date", "close_price"]]


def pyarrow_hint():
    """按 numpy 主版本给安装命令：numpy>=2 装最新即可，numpy1.x 必须压到 18 以下"""
    try:
        major = int(np.__version__.split(".")[0])
    except Exception:                            # noqa: BLE001
        major = 2
    return "uv add pyarrow" if major >= 2 else 'uv add "pyarrow>=14,<18"'


def load_market_cache(api_key, cache_dir, keep_days=300, force_full=False):
    """维护全市场日线缓存（只留 thscode/date/close），返回 (df, 状态说明)

    首次：下 10 年全量 → 裁到最近 keep_days 个交易日
    之后：下最近10交易日增量 → 合并去重 → 再裁剪
    """
    os.makedirs(cache_dir, exist_ok=True)      # 先建目录：失败时也能看出执行到了哪一步
    try:
        import pyarrow.parquet as pq
    except ImportError as e:
        raise RuntimeError(
            f"缺少 pyarrow，无法读取全市场 parquet。安装：{pyarrow_hint()}；"
            "或加 --no-width 跳过宽度。"
        ) from e
    cache = os.path.join(cache_dir, "market_daily.parquet")

    frames, note = [], ""
    if not force_full and os.path.exists(cache):
        frames.append(pd.read_parquet(cache))
        frames.append(_read_dump(_dump_url("daily-k-10d", api_key), cache_dir, 10))
        note = "增量10日"
    else:
        frames.append(_read_dump(_dump_url("daily-k", api_key), cache_dir, keep_days))
        note = "全量10年"

    df = pd.concat(frames, ignore_index=True)
    df = df.drop_duplicates(subset=["thscode", "date"], keep="last")
    days = np.sort(df["date"].unique())[-keep_days:]
    df = df[df["date"].isin(days)].sort_values(["thscode", "date"])
    df.to_parquet(cache, index=False)
    return df, f"{note}，{df['thscode'].nunique()} 只标的 × {len(days)} 日"
