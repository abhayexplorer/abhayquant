# Fibonacci 0.382 / 0.618 Algo Research Report

Automated leak-free backtest across **10 global markets** (India, US, Crypto, Gold, Forex) and **6 timeframes** covering Intraday, Swing, Positional, and Long-Term trading.

## 1. Raw Baseline Summary (By Trading Style)
Exact manual rule: `Close` crosses above `0.382` (bullish candle) → Long, or below `0.618` (bearish candle) → Short; SL = opposite zone (`0.618` / `0.382`); TP = next level (`0` / `1`).

| style | markets | med_trades | med_win_rate | med_pf | med_exp_r | med_ret_pct | med_dd_pct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| intraday_15m | 10 | 84.5 | 39.07 | 0.34 | -0.43 | -13.99 | 14.62 |
| intraday_5m | 10 | 219.0 | 20.99 | 0.13 | -0.89 | -33.12 | 33.12 |
| longterm_1wk | 10 | 52.5 | 58.21 | 1.34 | 0.16 | 6.0 | 5.72 |
| positional_1d | 10 | 126.0 | 53.9 | 0.86 | -0.08 | -7.06 | 13.18 |
| swing_1h | 10 | 261.5 | 44.34 | 0.5 | -0.37 | -48.98 | 48.98 |
| swing_4h | 10 | 81.5 | 48.95 | 0.6 | -0.25 | -19.01 | 20.94 |

## 2. Anchor Comparison (Median Metrics Across Representative Markets)

| style | anchor | med_trades | med_wr | med_pf | med_exp_r | med_ret_pct |
| --- | --- | --- | --- | --- | --- | --- |
| intraday_15m | prev_day | 81.0 | 54.35 | 0.7 | -0.14 | -2.12 |
| intraday_15m | swing_L8 | 217.0 | 41.51 | 0.41 | -0.34 | -15.55 |
| intraday_15m | swing_L5 | 257.0 | 43.28 | 0.4 | -0.36 | -18.01 |
| intraday_15m | swing_L3 | 293.0 | 32.95 | 0.27 | -0.53 | -18.31 |
| intraday_15m | impulse_2.0ATR | 169.0 | 40.82 | 0.21 | -0.49 | -10.8 |
| intraday_15m | impulse_1.5ATR | 260.0 | 31.46 | 0.13 | -0.6 | -16.15 |
| intraday_15m | open_range_2b | 75.0 | 19.08 | 0.11 | -0.69 | -5.79 |
| longterm_1wk | prev_year | 19.0 | 55.56 | 1.3 | 0.13 | 2.49 |
| longterm_1wk | swing_L5 | 57.0 | 56.9 | 1.29 | 0.16 | 4.68 |
| longterm_1wk | swing_L3 | 77.0 | 61.43 | 1.24 | 0.09 | 4.23 |
| longterm_1wk | swing_L8 | 38.0 | 54.35 | 1.03 | 0.1 | 0.72 |
| longterm_1wk | impulse_2.0ATR | 33.0 | 55.56 | 0.89 | -0.01 | -1.16 |
| longterm_1wk | impulse_1.5ATR | 58.0 | 56.86 | 0.73 | -0.13 | -5.47 |
| positional_1d | swing_L8 | 91.0 | 53.72 | 0.92 | -0.04 | -3.68 |
| positional_1d | swing_L5 | 127.0 | 56.15 | 0.89 | -0.04 | -4.04 |
| positional_1d | prev_month | 116.0 | 51.79 | 0.87 | -0.04 | -7.16 |
| positional_1d | swing_L3 | 164.0 | 53.38 | 0.86 | -0.16 | -7.48 |
| positional_1d | impulse_2.0ATR | 67.0 | 43.18 | 0.6 | -0.17 | -15.13 |
| positional_1d | impulse_1.5ATR | 110.0 | 50.33 | 0.59 | -0.13 | -7.64 |
| swing_1h | prev_week | 161.0 | 48.1 | 0.75 | -0.16 | -16.68 |
| swing_1h | swing_L8 | 595.0 | 48.4 | 0.7 | -0.18 | -41.16 |
| swing_1h | swing_L5 | 808.0 | 47.52 | 0.58 | -0.33 | -48.64 |
| swing_1h | swing_L3 | 1061.0 | 45.87 | 0.54 | -0.38 | -53.38 |
| swing_1h | impulse_1.5ATR | 991.0 | 41.84 | 0.41 | -0.37 | -59.18 |
| swing_1h | impulse_2.0ATR | 643.0 | 45.24 | 0.39 | -0.42 | -44.76 |

## 3. Best SL × TP Combinations (Top 15 by Median Profit Factor)

| sl_mode | tp_mode | med_trades | med_wr | med_pf | med_exp_r | med_ret_pct | med_dd_pct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| fib_outer | rr_3 | 42.0 | 29.69 | 1.11 | 0.1 | 4.7 | 11.4 |
| opposite_zone | rr_3 | 141.5 | 29.65 | 1.08 | -0.0 | 5.44 | 15.34 |
| fib_outer | rr_2 | 58.0 | 35.42 | 1.0 | -0.02 | -0.46 | 15.66 |
| opposite_zone | ext_618 | 166.5 | 33.1 | 0.93 | -0.07 | -6.23 | 19.4 |
| atr_1_5 | rr_2 | 185.0 | 35.31 | 0.92 | -0.07 | -6.96 | 16.28 |
| atr_1_5 | rr_3 | 153.5 | 26.34 | 0.92 | -0.07 | -9.87 | 19.66 |
| mid_05 | rr_3 | 194.0 | 27.28 | 0.91 | -0.19 | -9.39 | 18.16 |
| opposite_zone | rr_2 | 163.5 | 34.88 | 0.9 | -0.1 | -6.86 | 15.65 |
| atr_1_5 | ext_272 | 187.5 | 46.72 | 0.9 | -0.11 | -6.62 | 18.95 |
| signal_candle | ext_618 | 212.5 | 27.36 | 0.9 | -0.2 | -10.09 | 27.22 |
| mid_05 | ext_618 | 210.0 | 25.54 | 0.88 | -0.11 | -8.65 | 20.75 |
| atr_1_5 | ext_618 | 168.5 | 34.08 | 0.88 | -0.11 | -8.72 | 20.61 |
| signal_candle | rr_3 | 196.0 | 27.54 | 0.84 | -0.21 | -7.77 | 20.48 |
| mid_05 | ext_272 | 222.0 | 33.72 | 0.84 | -0.18 | -12.0 | 17.62 |
| opposite_zone | ext_272 | 184.0 | 41.68 | 0.82 | -0.15 | -11.53 | 14.76 |

## 4. Filter Ablation (What Improves Profitability?)

| preset | med_trades | med_wr | med_pf | med_exp_r | med_ret_pct | med_dd_pct | pct_profitable |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 01_baseline_raw | 117.0 | 50.0 | 0.67 | -0.22 | -10.18 | 14.51 | 18.0 |
| 02_plus_partial_trail | 108.0 | 44.55 | 0.7 | -0.2 | -8.92 | 13.15 | 26.0 |
| 03_plus_trend_ema200 | 72.5 | 43.14 | 0.7 | -0.18 | -7.09 | 10.36 | 24.0 |
| 04_plus_adx20 | 61.5 | 45.39 | 0.68 | -0.2 | -5.54 | 8.7 | 20.0 |
| 05_plus_body_045 | 91.5 | 46.35 | 0.7 | -0.16 | -8.52 | 12.58 | 26.0 |
| 06_plus_min_box_1.5ATR | 108.0 | 44.88 | 0.7 | -0.2 | -9.21 | 13.37 | 26.0 |
| 07_plus_max1_per_box | 88.0 | 45.98 | 0.68 | -0.22 | -10.58 | 13.47 | 20.0 |
| 08_long_only_trend | 55.0 | 44.91 | 0.7 | -0.16 | -4.46 | 7.21 | 30.0 |
| 09_all_weather_combo | 31.5 | 44.45 | 0.66 | -0.19 | -2.94 | 6.82 | 26.0 |
| 10_all_weather_strict_rr2 | 23.0 | 35.71 | 0.74 | -0.19 | -3.4 | 7.31 | 34.0 |

## 5. Market Regime Breakdown (Raw vs All-Weather)

| preset | regime | total_trades | med_wr | med_pf | med_exp_r |
| --- | --- | --- | --- | --- | --- |
| 01_baseline_raw | HIGH_VOL_TRANSITION | 2361 | 48.3 | 0.66 | -0.2 |
| 01_baseline_raw | SIDEWAYS_RANGE | 4056 | 48.7 | 0.68 | -0.23 |
| 01_baseline_raw | TRENDING_DOWN | 1734 | 50.0 | 0.64 | -0.22 |
| 01_baseline_raw | TRENDING_UP | 1539 | 48.95 | 0.67 | -0.23 |
| 01_baseline_raw | UNKNOWN | 61 | 50.0 | 0.33 | -0.46 |
| 09_all_weather_combo | HIGH_VOL_TRANSITION | 991 | 44.4 | 0.76 | -0.17 |
| 09_all_weather_combo | TRENDING_DOWN | 976 | 44.2 | 0.56 | -0.27 |
| 09_all_weather_combo | TRENDING_UP | 956 | 50.0 | 0.74 | -0.17 |
| 09_all_weather_combo | UNKNOWN | 30 | 33.3 | 0.25 | -0.08 |

## 6. Out-of-Sample Check (70% Train / 30% Unseen Test)

| preset | med_is_pf | med_oos_pf | med_is_ret | med_oos_ret | oos_pct_profitable |
| --- | --- | --- | --- | --- | --- |
| 01_baseline_raw | 0.68 | 0.68 | -8.54 | -4.44 | 22.0 |
| 09_all_weather_combo | 0.66 | 0.59 | -2.14 | -1.94 | 24.0 |

## Generated Charts
- `chart1_baseline_by_style.png`
- `chart2_sl_tp_heatmap.png`
- `chart3_filter_ablation.png`
- `chart4_regime_breakdown.png`

## Raw Data Tables
- `exp1_baseline_markets_styles.csv`
- `exp2_anchor_comparison.csv`
- `exp3_sl_tp_grid.csv`
- `exp4_filter_ablation.csv`
- `exp5_regime_breakdown.csv`
- `exp5_oos_validation.csv`