PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS watchlist (
  ticker TEXT PRIMARY KEY,
  tag TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS market_snapshot (
  ticker TEXT NOT NULL,
  date TEXT NOT NULL,
  P REAL,
  H52 REAL,
  L52 REAL,
  MA50 REAL,
  MA200 REAL,
  R20 REAL,
  R1 REAL,
  RV20 REAL,
  IV30 REAL,
  IVpct REAL,
  PCR REAL,
  SI REAL,
  DTC REAL,
  BORROW REAL,
  VOL REAL,
  VOL20 REAL,
  EARN_DAYS REAL,
  source TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(ticker, date)
);

CREATE TABLE IF NOT EXISTS market_score (
  ticker TEXT NOT NULL,
  date TEXT NOT NULL,
  price_position_score REAL,
  trend_momentum_score REAL,
  crowding_squeeze_risk_score REAL,
  volatility_regime_score REAL,
  market_timing_score REAL,
  allow_new_short INTEGER,
  position_size_multiplier REAL,
  top_reasons_json TEXT,
  debug_json TEXT,
  UNIQUE(ticker, date)
);

CREATE TABLE IF NOT EXISTS core_score (
  ticker TEXT NOT NULL,
  date TEXT NOT NULL,
  ai_risk_score REAL,
  fundamental_score REAL,
  valuation_score REAL,
  final_short_score_raw REAL,
  UNIQUE(ticker, date)
);

CREATE TABLE IF NOT EXISTS signal (
  ticker TEXT NOT NULL,
  date TEXT NOT NULL,
  final_short_score_raw REAL,
  market_timing_score REAL,
  final_score_after_timing REAL,
  signal_type TEXT,
  confidence REAL,
  allow_new_short INTEGER,
  position_size_multiplier REAL,
  rationale_json TEXT,
  UNIQUE(ticker, date)
);

CREATE INDEX IF NOT EXISTS idx_market_snapshot_ticker_date ON market_snapshot(ticker, date);
CREATE INDEX IF NOT EXISTS idx_market_score_ticker_date ON market_score(ticker, date);
CREATE INDEX IF NOT EXISTS idx_core_score_ticker_date ON core_score(ticker, date);
CREATE INDEX IF NOT EXISTS idx_signal_ticker_date ON signal(ticker, date);
