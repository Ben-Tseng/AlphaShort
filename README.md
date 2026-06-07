# AlphaLens MVP (CLI + Streamlit)

单机、单用户运行的 MVP：
- 每日跑批：`python run_daily.py`
- 本地网页：`streamlit run app.py`
- SQLite 持久化
- Streamlit 内置回测（统计 + 交易明细）

## 1) 环境要求
- Python 3.10+
- macOS / Windows 均可

## 2) 安装
在 `alphalens_mvp` 目录执行：

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell
# .\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

## 3) 每日运行

```bash
python run_daily.py
```

脚本会自动：
- 初始化 SQLite（`alphalens.db`）
- 如果 watchlist 为空则插入默认种子：`DOCU, ZM, TWLO`
- 拉取 2 年日线并计算快照
- 计算 Market Timing / Core Score / Signal 并 upsert 入库

## 4) 启动 Streamlit

```bash
streamlit run app.py
```

页面功能：
- Sidebar：watchlist 增删
- Dashboard：最新信号列表
- Dashboard：可一键生成“投资建议（带风控）”，输出胜率、盈亏比、预期收益、建议仓位、交易策略、撤销/失效原因
- Ticker Detail：最近 60 条信号与子评分、top reasons
- Backtest：可配置 `hold_days`、`slippage bp`、`stop loss`、`take profit`、`trailing stop`，并输出退出原因

## 5) 数据说明
- 行情源：`yfinance`
- `IV30/IVpct/PCR/SI/DTC/BORROW/EARN_DAYS` 在 MVP 中允许缺失（`NaN/None`）
- 打分引擎已内置缺失值处理，保证 pipeline 可运行

## 6) 数据库与 schema
- SQL schema：`schema.sql`
- 默认数据库文件：`alphalens.db`（项目根目录）

## 7) 风险免责声明
本项目仅用于研究与学习，不构成任何投资建议。金融市场有风险，历史表现不代表未来结果，使用者需自行承担决策风险。
