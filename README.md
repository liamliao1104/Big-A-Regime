# Big-A-Regime

A股趋势状态诊断工具，对沪深300、中证500、创业板指、科创50 进行多维技术分析，输出趋势方向、置信度及可视化报告，并支持推送到飞书。

覆盖标的（thscode）：

| 指数 | thscode | 加权 |
|---|---|---|
| 沪深300 | `000300.SH` | 0.4 |
| 中证500 | `000905.SH` | 0.2 |
| 创业板指 | `399006.SZ` | 0.2 |
| 科创50 | `000688.SH` | 0.2 |

## 功能

- **三维定方向**：价格结构（HH+HL / LH+LL）、均线排列（多头 / 空头 / 交织）、ADX>25 时 DI 方向，综合打分判定上升 / 下降 / 震荡。
- **双维定置信度**：量能（成交额 5 日均 / 20 日均 × 价格方向）与全市场宽度（站上 MA200 占比 + 涨跌家数），同向支持为高置信，背离为低置信。
- **自动报告**：生成结构化 Markdown 报告，含综合结论、市场宽度、逐指数明细。
- **自动绘图**：双面板诊断图（沪深300 近一年 + 其余指数近60日归一），支持事件竖线标注，自动适配中文字体。
- **飞书推送**：支持自建应用 API、lark-cli、群 Webhook 三种通道，可发报告正文 / 附件 / 图片。
- **增量缓存**：全市场日线数据本地 parquet 缓存，后续运行只拉取最近 10 日增量。

## 目录结构

```
Big-A-Regime/
├── main.py                      # 入口：每日编排（取数 → 报告 → 出图 → 推送）
├── pyproject.toml               # 依赖声明
├── uv.lock                      # 锁定版本
├── .env.example                 # 环境变量模板
├── data/                        # 全市场日线 parquet 缓存（运行时生成，不入 git）
├── report/                      # 报告与图表产物（运行时生成，不入 git）
├── deploy/                      # systemd timer / cron / logrotate
└── big_a_regime/
    ├── core/
    │   └── config.py            # 路径、时区、指数与权重
    ├── data/
    │   └── fuyao.py             # fuyao API 取数 + 全市场 dump 缓存
    ├── analysis/
    │   ├── indicators.py        # ADX、摆动点、价格结构、均线排列
    │   └── regime.py            # 宽度、量能、置信度、三维评分
    ├── report/
    │   ├── markdown.py          # Markdown 报告渲染
    │   └── chart.py             # 双面板诊断图
    └── notify/
        └── feishu.py            # 飞书推送（自建应用 / lark-cli / Webhook）
```

## 环境要求

- Python 3.10+
- [uv](https://docs.astral.sh/uv/)
- 同花顺 fuyao API Key（https://fuyao.aicubes.cn）

## 安装

```bash
# 自动创建 .venv 并按 uv.lock 安装
uv sync
```

## 使用

### 1. 配置环境变量

复制 `.env` 模板并填入真实凭证：

```bash
cp .env.example .env  # 或直接编辑已存在的 .env
```

`.env` 内容示例：

```bash
FUYAO_API_KEY=sk-xxxxxxxxxxxx
FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/xxxx
# 可选：自建应用（与 Webhook 二选一）
# FEISHU_APP_ID=cli_xxxxxxxx
# FEISHU_APP_SECRET=xxxxxxxx
```

> 脚本启动时会自动加载 `.env`，无需再手动 `export`。

### 2. 每日一键运行（推荐）

```bash
uv run python main.py

# 或者激活虚拟环境
source .venv/bin/activate
python main.py
```

执行流程：**取数 → 宽度 → 报告 → 出图 → 推送飞书**。

产物：
- `report/regime_YYYYMMDD.md`
- `report/regime_YYYYMMDD.png`

常用参数：

```bash
python main.py --years 2.0                    # 回溯 2 年（默认）
python main.py --no-width                     # 跳过全市场宽度，快跑一次
python main.py --event "2026-11-27:政策底"     # 图上叠加事件竖线
python main.py --no-chart                     # 只出报告不出图
python main.py --no-push                      # 只出产物，不推飞书
python main.py --chat-name "群名" --no-image   # 指定群并只推文字
python main.py --dry-run                      # 预览推送，不实际发送
```

> 未指定 `--chat-id` / `--chat-name` / `--user-id` 时，Webhook 通道会自动推送到绑定的群；自建应用或 lark-cli 通道会列出可见群并提示。

### 3. 单独运行

```bash
python main.py --no-chart --no-push    # 只出 Markdown 报告
python main.py --no-push               # 只出报告 + 图，不推送
python -m big_a_regime.report.chart    # 只出诊断图
python -m big_a_regime.notify.feishu --chat-name 群名  # 推送最新产物
python main.py --width-only            # 宽度链路自检
```

## 部署到服务器

服务器定时执行使用 `deploy/` 下的脚本与配置（默认每个工作日 16:30，Asia/Shanghai）。

前置条件：代码已克隆到 `/opt/big-a-regime`，`.env` 已配置，且安装了中文字体（否则图中中文乱码）：

```bash
# 安装 uv（安装在 ~/.local/bin）
curl -LsSf https://astral.sh/uv/install.sh | sh

# 安装依赖，创建 .venv
cd /opt/big-a-regime && uv sync

# Alibaba Cloud Linux 3 中文字体
sudo dnf install -y google-noto-sans-cjk-fonts
# Ubuntu / Debian 中文字体
sudo apt install -y fonts-noto-cjk
```

```bash
# systemd timer（推荐）
sudo cp deploy/big-a-regime.service deploy/big-a-regime.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now big-a-regime.timer

# 或 cron
sudo cp deploy/big-a-regime.cron /etc/cron.d/big-a-regime

# 日志轮转
sudo cp deploy/logrotate.conf /etc/logrotate.d/big-a-regime
```

`deploy/run_daily.sh` 会自动加锁防重入、按日期写日志到 `logs/`，并强制 `TZ=Asia/Shanghai`；
优先使用 `uv run --frozen`，找不到 uv 时回退到 `.venv/bin/python`。
实际路径或运行用户与示例不同（默认 `/opt/big-a-regime`、`admin`）时，需同步修改 `deploy/` 下的 `big-a-regime.service`、`big-a-regime.cron` 和 `logrotate.conf`。

## 飞书推送配置

三选一（配置到 `.env` 后，`main.py` 与 `python -m big_a_regime.notify.feishu` 均可使用）：

**A. 自建应用（推荐，可发文字/图片/文件）**

```bash
# .env
FEISHU_APP_ID=cli_xxxxxxxx
FEISHU_APP_SECRET=xxxxxxxx
```

```bash
python main.py --chat-id oc_xxxxxxxx
# 或单独推送
python -m big_a_regime.notify.feishu --chat-id oc_xxxxxxxx
```

**B. 群自定义机器人 Webhook（零配置，只能发文字）**

```bash
# .env
FEISHU_WEBHOOK=https://open.feishu.cn/open-apis/bot/v2/hook/xxxx
```

```bash
python main.py --no-image
# 或单独推送
python -m big_a_regime.notify.feishu --chat-name 任意 --no-image
```

**C. lark-cli（云主机环境内置）**

```bash
python main.py --chat-name 群名
# 或单独推送
python -m big_a_regime.notify.feishu --chat-name 群名
```

## 指标口径

- **ADX(14)**：Wilder 平滑；>25 有趋势，>40 强趋势，<20 无趋势。
- **均线**：MA20/60/120/250；粘合度 `(max-min)/MA250`，<3%~5% 视为缠绕。
- **结构**：前后各 5 日极值识别 swing high/low，HH+HL 上升 / LH+LL 下降。
- **三维评分**：结构 ±1 + 均线排列 ±1 + (ADX>25 时 DI 方向 ±1)，≥+1 上升、≤−1 下降、其余震荡。
- **量能**：价涨放量 +1、价跌放量 −1，量价不匹配记 0。
- **宽度**：站上 MA200 ≥60% +1、≤40% −1，叠加 5 日变化 ±3pct 触发转强/转弱。
- **置信度**：量能与宽度同向支持为高，任一维背离为低，缺数据按中处理。

> 本分析为研究参考，不构成投资建议。
