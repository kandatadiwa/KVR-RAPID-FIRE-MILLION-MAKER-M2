import { useCallback, useEffect, useMemo, useState } from "react";

type Assessment = {
  symbol: string; eligible: boolean; setup: boolean; reason: string; direction: string; regime: string;
  score: number; close: number; atr: number; ema9: number; ema21: number; ema50: number;
  spread: number; spread_atr_fraction: number; bars: number;
  ema_tick_feed?: {status:string;ticks_received:number;ticks_processed:number;ticks_skipped_no_m1_context?:number;batch_limit_reached:boolean;last_tick_time_msc:number|null;error:string|null};
  tick_dynamics?: {status:string;sample_count:number;window_seconds:number;quote_direction:string;price_change_bps:number;mid_range_bps:number;tick_rate_per_second:number;mid_velocity_bps_per_second:number|null;mid_acceleration_bps_per_second2:number|null;current_spread:number;median_spread:number;spread_expansion_ratio:number|null;measurement:string};
  ema_interactions?: {ema:string;event:string;side:string;distance_atr:number;reaction_state:string;reaction_direction:string;touch_count:number;absorption_assessment:string}[];
  multi_timeframe_context?: {status:string;alignment:string;directional_bias:string;m15_ema_bias:string;m15_structure_bias:string;m15_structure_event:string;m15_liquidity_sweep:string;m5_structure_bias:string;m5_ema_bias:string;m1_ema_bias:string;m1_entry_direction:string;m5_structure_event:string;m5_liquidity_sweep:string;m5_displacement:string;m5_equal_high_liquidity:boolean;m5_equal_low_liquidity:boolean};
  scenario_analysis?: {status:string;favored_scenario:string;calibration_status:string;scenarios:{scenario:string;direction:string;status:string;support_points:number;opposition_points:number;net_evidence_points:number}[]};
  history_quality?: {gap_count:number;max_gap_seconds:number;invalid_ohlc_count:number;duplicate_timestamp_count:number;out_of_order_timestamp_count:number};
};
type Status = {
  connection: string; account_mode: string; execution_mode: string; execution_active?: boolean; selected_lot_size?: number | null; basket_profit_target_usd?: number; basket_loss_limit_usd?: number; execution_report: {mode:string;submitted:number;blocked:{symbol:string;reason:string}[]} | null; entry_timeframe: string;
  virtual_capital_usd: number; broker_balance: number | null; server: string | null;
  currency: string | null; universe_count: number; assessed_count: number; eligible_count: number; visible_symbol_count?: number; rejected_symbols?: string[]; asset_classes?: Record<string,string>;
  ranked: Assessment[]; errors: {symbol: string; error: string}[]; last_scan: string | null;
  last_error: string | null; scan_interval_seconds: number; ema_journal_errors?: {symbol:string;error:string}[]; timeframe_context_errors?: {symbol:string;error:string}[]; market_structure_errors?: {symbol:string;error:string}[]; scenario_journal_errors?: {symbol:string;error:string}[]; ema_tick_history_errors?: {symbol:string;error:string}[];
  basket_management?: { basket_floating_pnl?: number; owned_positions?: number; entries_blocked?: boolean; basket_harvest?: { complete: boolean; reason?: string; remaining_tickets?: number[] } } | null;
  basket_monitor_error?: string | null;
};
type BacktestMetric = {
  sample_count: number; mean_forward_return: number; win_rate: number;
  profit_factor: number | null; max_drawdown: number; compounded_return: number;
};
type BacktestTrade = {
  signal_time: number; entry_time: number; exit_time: number; direction: string;
  entry_price: number; exit_price: number; gross_forward_return: number;
  net_forward_return: number;
};
type RegimeSampleCount = { sample_count: number; sample_fraction: number };
type RegimeTradeMetrics = {
  trade_count: number; gross_metrics: BacktestMetric; net_metrics: BacktestMetric;
};
type BacktestReport = {
  symbol: string; test_start_time: number; trade_count: number;
  gross_metrics: BacktestMetric | null; net_metrics: BacktestMetric | null;
  trades: BacktestTrade[]; interpretation: string;
};
type DirectionalMetrics = {
  trade_count: number; gross_metrics: BacktestMetric | null; net_metrics: BacktestMetric | null;
};
type MultiAssetItem = {
  symbol: string; status: "COMPLETED" | "SKIPPED" | "FAILED"; error?: string;
  history_quality?: {
    bar_count: number; gap_count: number; invalid_ohlc_count: number;
    duplicate_timestamp_count: number; out_of_order_timestamp_count: number;
  };
  history_window?: {
    requested_bars: number; received_bars: number; span_days: number; request_fulfilled: boolean;
  };
  baseline?: {
    trade_count: number; gross_metrics: BacktestMetric | null; net_metrics: BacktestMetric | null;
    directional_metrics: { BUY: DirectionalMetrics; SELL: DirectionalMetrics };
  };
  validation?: {
    parameter_stability?: {
      configuration_count: number; qualified_configuration_count: number;
      positive_net_configuration_fraction: number | null;
    } | null;
    warnings: string[];
  };
};
type MultiAssetReport = {
  universe_count: number; completed_count: number; skipped_count: number;
  failed_count: number; results: MultiAssetItem[]; interpretation: string;
};
type ScenarioOutcomeMetric = {
  symbol: string;
  scenario: string;
  scenario_status: string;
  horizon_m1_bars: number;
  observation_count: number;
  positive_net_follow_through_count: number;
  negative_net_follow_through_count: number;
  flat_after_costs_count: number;
  positive_net_follow_through_rate: number;
  mean_gross_directional_return_bps: number;
  mean_net_directional_return_bps: number;
  median_net_directional_return_bps: number;
  mean_favourable_excursion_bps: number;
  mean_adverse_excursion_bps: number;
  round_trip_cost_assumption_bps: number;
};
type ScenarioOutcomeObservation = {
  observed_at: string;
  symbol: string;
  m1_source_bar_time: number;
  m5_source_bar_time: number;
  m15_source_bar_time: number;
  m1_close_at_observation: number;
  scenario: string;
  scenario_status: string;
  direction: string;
  support_points: number;
  opposition_points: number;
  net_evidence_points: number;
  supporting_evidence: {points:number;evidence:string}[];
  opposing_evidence: {points:number;evidence:string}[];
  next_confirmation: string;
  invalidation: string;
  horizon_m1_bars: number;
  quote_midpoint_reference: number;
  future_window_start_time: number;
  future_window_end_time: number;
  future_window_bar_count: number;
  exit_close_price: number;
  gross_directional_return_bps: number;
  round_trip_cost_assumption_bps: number;
  net_directional_return_bps: number;
  favourable_excursion_bps: number;
  adverse_excursion_bps: number;
  outcome_label: string;
  sampling_rule: string;
};
type ScenarioOutcomeReport = {
  status: string;
  measurement: string;
  calibration_status: string;
  sampling_rule: string;
  horizons_m1_bars: number[];
  metrics: ScenarioOutcomeMetric[];
  observations: ScenarioOutcomeObservation[];
  diagnostics: {
    journal_snapshot_count: number;
    unique_source_bar_count: number;
    evaluated_hypothesis_count: number;
    incomplete_hypothesis_count: number;
    missing_cost_count: number;
    missing_quote_count: number;
    no_future_history_count: number;
    skipped_non_directional_count: number;
    overlapping_snapshot_horizon_skip_count: number;
    invalid_snapshot_count: number;
    invalid_history_symbols: {symbol:string;error:string}[];
  };
  history_errors?: {symbol:string;error:string}[];
  interpretation: string;
};
type EmaReactionOutcomeMetric = {
  symbol: string; ema: string; reaction_state: string; reaction_direction: string;
  horizon_m1_bars: number; observation_count: number;
  positive_net_follow_through_count: number; negative_net_follow_through_count: number;
  flat_after_costs_count: number; positive_net_follow_through_rate: number;
  mean_gross_directional_return_bps: number; mean_net_directional_return_bps: number;
  median_net_directional_return_bps: number; mean_favourable_excursion_bps: number;
  mean_adverse_excursion_bps: number; round_trip_cost_assumption_bps: number;
};
type EmaReactionOutcomeObservation = {
  observed_at: string; symbol: string; m1_source_bar_time: number; ema: string;
  event: string; reaction_state: string; reaction_direction: string; origin_side: string;
  touch_count: number; distance_atr: number; horizon_m1_bars: number;
  quote_midpoint_reference: number; future_window_start_time: number;
  future_window_end_time: number; exit_close_price: number;
  gross_directional_return_bps: number; round_trip_cost_assumption_bps: number;
  net_directional_return_bps: number; favourable_excursion_bps: number;
  adverse_excursion_bps: number; outcome_label: string; sampling_rule: string;
};
type EmaReactionOutcomeReport = {
  status: string; measurement: string; calibration_status: string;
  horizons_m1_bars: number[]; metrics: EmaReactionOutcomeMetric[];
  observations: EmaReactionOutcomeObservation[];
  diagnostics: {
    journal_snapshot_count: number; confirmed_reaction_count: number;
    evaluated_reaction_horizon_count: number; incomplete_horizon_count: number;
    missing_cost_count: number; missing_quote_count: number; missing_history_count: number;
    invalid_snapshot_count: number; overlapping_window_skip_count: number;
    skipped_unconfirmed_reaction_count: number;
    invalid_history_symbols: {symbol:string;error:string}[];
  };
  history_errors?: {symbol:string;error:string}[];
  interpretation: string;
};
type CostInputs = { spread: string; commission: string; slippage: string };
type PerformanceGroup = {
  key: string;
  position_count: number;
  win_count: number;
  loss_count: number;
  breakeven_count: number;
  win_rate: number | null;
  gross_profit: number;
  gross_loss: number;
  profit_factor: number | null;
  average_net_pnl: number | null;
  median_net_pnl: number | null;
  median_holding_seconds: number | null;
};
type BrokerJournalProgress = {
  archived_deal_count: number;
  position_count: number;
  completed_position_count: number;
  target_completed_positions: number;
  remaining_to_target: number;
  campaign_linked_position_count: number;
  campaign_partial_match_position_count: number;
  campaign_unmatched_position_count: number;
  campaign_multiple_match_review_count: number;
  signal_context_complete_count: number;
  signal_context_partial_count: number;
  signal_context_conflict_count: number;
  completed_campaign_linked_count: number;
  open_position_count: number;
  partially_closed_position_count: number;
  review_required_position_count: number;
  realized_total_net_pnl: number;
  realized_closed_net_pnl: number;
  realized_verified_net_pnl: number;
  realized_net_pnl: number;
  descriptive_performance: {
    position_count: number;
    win_rate: number | null;
    profit_factor: number | null;
    average_net_pnl: number | null;
    median_holding_seconds: number | null;
    by_symbol: PerformanceGroup[];
    by_direction: PerformanceGroup[];
    by_signal_regime: PerformanceGroup[];
    interpretation: string;
  };
  last_sync: string | null;
  last_sync_error: string | null;
};

type FeatureRow = {
  time: number; label_end_time: number; horizon_bars: number;
  forward_return: number; regime: string; regime_separation_atr: number;
  features: Record<string, number>;
};
type FeatureDatasetReport = {
  symbol: string; dataset_count: number; rows: FeatureRow[];
  interpretation: string;
};
type PredictiveReport = {
  symbol: string;
  history: { requested_bars: number; received_bars: number; feature_rows: number; request_fulfilled: boolean };
  report: {
    model: string; status: string; feature_count: number;
    training: { sample_count: number; positive_label_fraction: number };
    validation: { sample_count: number; selected_confidence_threshold: number | null };
    test: {
      sample_count: number; selected_threshold_trade_count: number;
      classification: { accuracy: number; majority_class_baseline_accuracy: number; balanced_accuracy: number | null; brier_score: number; log_loss: number };
      gross_trade_metrics: BacktestMetric | null; net_trade_metrics: BacktestMetric | null;
    };
    interpretation: string;
  };
};

type PortfolioTestReport = {
  status: string;
  initial_virtual_capital: number;
  final_virtual_equity?: number;
  net_profit?: number;
  net_return?: number;
  max_drawdown?: number;
  trade_count: number;
  win_rate?: number | null;
  profit_factor?: number | null;
  max_simultaneous_open_positions?: number;
  per_symbol_sleeve_allocation?: number;
  cash_reserved_for_excluded_symbols?: number;
  common_test_start?: number;
  common_test_end?: number;
  trades_excluded_outside_common_window?: number;
  risk_diagnostics?: {
    drawdown_episode_count: number; longest_drawdown_seconds: number;
    average_drawdown_depth: number; worst_drawdown_depth: number;
    unrecovered_drawdown_at_test_end: boolean; max_simultaneous_losing_positions: number;
    interpretation: string;
  };
  included_symbols?: string[];
  excluded_symbols?: string[];
  interpretation: string;
};
type CrossAssetIntelligenceReport = {
  ranking: Array<{
    symbol: string; validation_net_mean_return: number;
    validation_trade_count: number; selected_confidence_threshold: number;
    ranking_basis: string; research_status: string;
  }>;
  portfolio_test: PortfolioTestReport;
  common_test_window: { start: number; end: number } | null;
  test_period_redundancy: {
    threshold: number; minimum_aligned_timestamps: number;
    pairs: Array<{
      symbol_a: string; symbol_b: string; aligned_test_timestamps: number;
      test_return_correlation: number | null; redundant_at_threshold: boolean | null;
    }>;
  };
};
type PredictiveBatchReport = {
  universe_count: number; completed_count: number; candidate_count: number;
  skipped_count: number; failed_count: number;
  cross_asset_intelligence: CrossAssetIntelligenceReport;
  results: Array<{
    symbol: string; status: string; error?: string;
    report?: PredictiveReport["report"];
    history?: PredictiveReport["history"];
  }>;
  interpretation: string;
};
type CrossAssetRobustnessReport = {
  method: string; instrument_count: number; skipped_count: number; failed_count: number;
  ranking: Array<{
    symbol: string; fold_count: number; qualified_fold_count: number;
    positive_net_fold_count: number; positive_net_fold_fraction: number | null;
    total_qualified_test_trades: number; robustness_tier: string;
    cost_stress: Array<{
      cost_multiplier: number; positive_net_fold_fraction: number | null;
      pooled_net_mean_return: number | null; survives_positive_net_mean: boolean;
    }>;
  }>;
  interpretation: string; guardrails: string[];
  multiple_testing: {
    method: string; family_size: number; unassessed_count: number; alpha: number;
    bootstrap_replicates: number; minimum_observations: number; minimum_folds: number;
    results: Array<{
      symbol: string; observation_count: number; active_fold_count: number;
      mean_net_test_return: number; raw_one_sided_p_value: number;
      holm_adjusted_p_value: number; family_wise_significant: boolean; status: string;
    }>;
    unassessed: Array<{ symbol: string; status: string; reason: string }>;
    interpretation: string;
  };
};
type WalkForwardPortfolioReport = {
  status: string; initial_virtual_capital: number; final_virtual_equity?: number;
  net_profit?: number; net_return?: number; max_drawdown?: number; trade_count: number;
  win_rate?: number | null; profit_factor?: number | null;
  max_simultaneous_open_positions?: number; per_symbol_sleeve_allocation?: number;
  cash_reserved_for_excluded_symbols?: number; included_symbols?: string[];
  excluded_symbols?: string[];
  statistical_confidence?: {
    status: string; observation_count: number; fold_count: number;
    minimum_observations?: number; minimum_folds?: number;
    bootstrap_replicates?: number; block_length?: number;
    observed_net_return?: number; observed_max_drawdown?: number;
    net_return_ci_95?: { lower: number; upper: number };
    probability_positive_net_return?: number;
    bootstrap_max_drawdown_p95?: number;
    bootstrap_max_drawdown_median?: number;
    qualification_reasons?: string[]; interpretation: string;
  };
  risk_diagnostics?: {
    drawdown_episode_count: number; longest_drawdown_seconds: number;
    worst_drawdown_depth: number; unrecovered_drawdown_at_test_end: boolean;
    max_simultaneous_losing_positions: number; interpretation: string;
  };
  folds: Array<{
    fold: number; common_start: number; common_end: number;
    participating_symbols: string[]; trade_count: number;
  }>;
  interpretation: string;
};
type PredictiveWalkForwardBatchReport = {
  universe_count: number; completed_count: number; skipped_count: number; failed_count: number;
  cross_asset_robustness: CrossAssetRobustnessReport;
  walk_forward_portfolio: WalkForwardPortfolioReport;
  results: Array<{
    symbol: string; status: string; error?: string;
    report?: {
      status: string; fold_count: number; evaluated_fold_count: number;
      qualified_fold_count: number; positive_net_fold_fraction: number | null;
      total_test_trades: number; pooled_net_test_metrics: BacktestMetric | null;
      regime_definition: {
        method: string; trending_minimum_atr: number; ranging_maximum_atr: number;
        transitional: string; timing: string;
      };
      heldout_regime_sample_counts: Record<string, RegimeSampleCount>;
      heldout_regime_trade_metrics: Record<string, RegimeTradeMetrics>;
      folds: Array<{
        fold: number; status: string; test_count: number; test_trade_count: number;
        selected_confidence_threshold: number | null;
        test_net_metrics: BacktestMetric | null;
        test_regime_sample_counts: Record<string, RegimeSampleCount>;
        test_regime_trade_metrics: Record<string, RegimeTradeMetrics>;
      }>;
      cost_stress: Array<{
        cost_multiplier: number; effective_total_round_trip_bps: number;
        total_test_trades: number; qualified_fold_count: number;
        positive_net_fold_fraction: number | null;
        pooled_net_test_metrics: BacktestMetric | null;
        regime_trade_metrics: Record<string, RegimeTradeMetrics>;
        survives_positive_net_mean: boolean;
      }>;
      interpretation: string;
    };
  }>;
  interpretation: string;
};
const empty: Status = {
  connection: "CONNECTING", account_mode: "DEMO REQUIRED", execution_mode: "READ_ONLY", execution_report: null,
  entry_timeframe: "M1", virtual_capital_usd: 100, broker_balance: null, server: null,
  currency: null, universe_count: 0, assessed_count: 0, eligible_count: 0, ranked: [],
  errors: [], last_scan: null, last_error: null, scan_interval_seconds: 20
};
const fmt = (value: number, digits = 5) => Number.isFinite(value) ? value.toFixed(digits) : "—";
const formatPercent = (value: number) => `${(value * 100).toFixed(3)}%`;

export default function App() {
  const [data, setData] = useState<Status>(empty);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [controlBusy, setControlBusy] = useState(false);
  const [controlMessage, setControlMessage] = useState("");
  const [selectedLotSize, setSelectedLotSize] = useState("0.01");
  const [journalProgress, setJournalProgress] = useState<BrokerJournalProgress | null>(null);
  const [filter, setFilter] = useState("ALL");
  const [researchSymbol, setResearchSymbol] = useState("");
  const [backtestLoading, setBacktestLoading] = useState(false);
  const [backtestMessage, setBacktestMessage] = useState("");
  const [backtest, setBacktest] = useState<BacktestReport | null>(null);
  const [spreadBps, setSpreadBps] = useState("2");
  const [commissionBps, setCommissionBps] = useState("0");
  const [slippageBps, setSlippageBps] = useState("1");
  const [multiCosts, setMultiCosts] = useState<Record<string, CostInputs>>({});
  const [multiLoading, setMultiLoading] = useState(false);
  const [multiMessage, setMultiMessage] = useState("");
  const [multiReport, setMultiReport] = useState<MultiAssetReport | null>(null);
  const [scenarioOutcomeLoading, setScenarioOutcomeLoading] = useState(false);
  const [scenarioOutcomeMessage, setScenarioOutcomeMessage] = useState("");
  const [scenarioOutcomeReport, setScenarioOutcomeReport] = useState<ScenarioOutcomeReport | null>(null);
  const [emaOutcomeLoading, setEmaOutcomeLoading] = useState(false);
  const [emaOutcomeMessage, setEmaOutcomeMessage] = useState("");
  const [emaOutcomeReport, setEmaOutcomeReport] = useState<EmaReactionOutcomeReport | null>(null);
  const [featureHorizon, setFeatureHorizon] = useState("5");
  const [featureLoading, setFeatureLoading] = useState(false);
  const [featureMessage, setFeatureMessage] = useState("");
  const [marketDataLoading, setMarketDataLoading] = useState(false);
  const [marketDataMessage, setMarketDataMessage] = useState("");
  const [modelLoading, setModelLoading] = useState(false);
  const [modelMessage, setModelMessage] = useState("");
  const [modelReport, setModelReport] = useState<PredictiveReport | null>(null);
  const [modelBatchLoading, setModelBatchLoading] = useState(false);
  const [modelBatchMessage, setModelBatchMessage] = useState("");
  const [modelBatchReport, setModelBatchReport] = useState<PredictiveBatchReport | null>(null);
  const [walkForwardLoading, setWalkForwardLoading] = useState(false);
  const [walkForwardMessage, setWalkForwardMessage] = useState("");
  const [walkForwardReport, setWalkForwardReport] = useState<PredictiveWalkForwardBatchReport | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/status", { cache: "no-store" });
      if (!response.ok) throw new Error(`API returned ${response.status}`);
      setData(await response.json());
      setMessage("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Cannot reach local API");
    }
  }, []);

  const refreshJournalProgress = useCallback(async () => {
    try {
      const response = await fetch("/api/journal/progress", { cache: "no-store" });
      if (!response.ok) return;
      setJournalProgress(await response.json());
    } catch {
      // Keep the last broker-confirmed snapshot visible while the local API reconnects.
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    void refreshJournalProgress();
    const timer = window.setInterval(() => void refreshJournalProgress(), 15000);
    return () => window.clearInterval(timer);
  }, [refreshJournalProgress]);

  useEffect(() => {
    if (data.selected_lot_size != null) {
      setSelectedLotSize(String(data.selected_lot_size));
    }
  }, [data.selected_lot_size]);

  const runScan = async () => {
    setLoading(true); setMessage("Refreshing the full Market Watch universe…");
    try {
      const response = await fetch("/api/scan", { method: "POST" });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Scan failed (${response.status})`);
      await refresh(); setMessage("Market scan completed.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Scan failed");
    } finally { setLoading(false); }
  };




  const runControl = async (action: "start" | "stop" | "close") => {
    if (action === "start" && (!Number.isFinite(Number(selectedLotSize)) || Number(selectedLotSize) <= 0)) {
      setControlMessage("Choose a valid lot size greater than zero before START.");
      return;
    }
    if (action === "close" && !window.confirm(
      "CLOSE ALL KVR-OWNED DEMO POSITIONS? Manual and other-strategy positions will be left untouched. This cannot be undone."
    )) return;
    setControlBusy(true);
    setControlMessage(action === "close" ? "Submitting KVR-only close requests and reconciling broker positions…" : action === "start" ? "Checking DEMO execution gates…" : "Pausing new entries…");
    try {
      const response = await fetch(`/api/control/${action}`, {
        method: "POST",
        ...(action === "start" ? {
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ lot_size: Number(selectedLotSize) }),
        } : {}),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `${action.toUpperCase()} failed (${response.status})`);
      if (action === "close") {
        const close = body.close;
        setControlMessage(close?.complete
          ? "KVR basket confirmed flat. Manual and foreign positions were not targeted."
          : `Close pending. Remaining KVR tickets: ${(close?.remaining_tickets ?? []).join(", ") || "broker reconciliation required"}`);
      } else {
        setControlMessage(body.message ?? `${action.toUpperCase()} command accepted.`);
      }
      await refresh();
    } catch (error) {
      setControlMessage(error instanceof Error ? error.message : "Control command failed");
    } finally {
      setControlBusy(false);
    }
  };

  const downloadJournal = async () => {
    setControlBusy(true);
    setControlMessage("Preparing execution journal CSV…");
    try {
      const response = await fetch("/api/journal.csv", { cache: "no-store" });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `Journal download failed (${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `KVR_RAPID_FIRE_journal_${new Date().toISOString().replace(/[:.]/g, "-")}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setControlMessage("Execution journal downloaded.");
    } catch (error) {
      setControlMessage(error instanceof Error ? error.message : "Journal download failed");
    } finally {
      setControlBusy(false);
    }
  };

  const downloadEvidenceCsv = async (endpoint: string, filename: string) => {
    setControlBusy(true);
    setControlMessage("Preparing broker evidence export…");
    try {
      const response = await fetch(endpoint, { cache: "no-store" });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `Evidence export failed (${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setControlMessage("Broker evidence export downloaded.");
    } catch (error) {
      setControlMessage(error instanceof Error ? error.message : "Evidence export failed");
    } finally {
      setControlBusy(false);
    }
  };

  const downloadReconciledJournal = async () => {
    setControlBusy(true);
    setControlMessage("Reconciling broker deals by position identifier…");
    try {
      const response = await fetch("/api/journal/reconciled.csv", { cache: "no-store" });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `Reconciled journal failed (${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `KVR_RAPID_FIRE_reconciled_positions_${new Date().toISOString().replace(/[:.]/g, "-")}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setControlMessage("Reconciled broker position journal downloaded.");
    } catch (error) {
      setControlMessage(error instanceof Error ? error.message : "Reconciled journal download failed");
    } finally {
      setControlBusy(false);
    }
  };

  const runBacktest = async () => {
    const symbol = researchSymbol || data.ranked[0]?.symbol;
    if (!symbol) return;
    setBacktestLoading(true);
    setBacktestMessage("Loading closed M1 history and running the research backtest…");
    setBacktest(null);
    try {
      const params = new URLSearchParams({
        spread_bps_round_trip: spreadBps,
        commission_bps_round_trip: commissionBps,
        slippage_bps_per_side: slippageBps,
      });
      const response = await fetch(
        `/api/research/backtest/${encodeURIComponent(symbol)}?${params.toString()}`,
        { method: "POST" }
      );
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Backtest failed (${response.status})`);
      setBacktest(body as BacktestReport);
      setBacktestMessage(`Backtest completed for ${symbol}.`);
    } catch (error) {
      setBacktestMessage(error instanceof Error ? error.message : "Backtest failed");
    } finally {
      setBacktestLoading(false);
    }
  };

  const exportFeatureDataset = async () => {
    const symbol = researchSymbol || data.ranked[0]?.symbol;
    if (!symbol) return;
    setFeatureLoading(true);
    setFeatureMessage("Building causal features from closed M1 history…");
    try {
      const params = new URLSearchParams({ horizon_bars: featureHorizon });
      const response = await fetch(
        `/api/research/features/${encodeURIComponent(symbol)}?${params.toString()}`,
        { method: "POST" }
      );
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Feature export failed (${response.status})`);
      const report = body as FeatureDatasetReport;
      if (!report.rows.length) throw new Error("No feature rows were produced for this history window.");
      const featureNames = Object.keys(report.rows[0].features);
      const columns = ["time", "label_end_time", "horizon_bars", "forward_return", "regime", "regime_separation_atr", ...featureNames];
      const escapeCsv = (value: string | number) => {
        const text = String(value);
        return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
      };
      const csv = [
        columns.map(escapeCsv).join(","),
        ...report.rows.map(row => [
          row.time, row.label_end_time, row.horizon_bars, row.forward_return,
          row.regime, row.regime_separation_atr,
          ...featureNames.map(name => row.features[name])
        ].map(escapeCsv).join(","))
      ].join("\n");
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `KVR_M1_features_${symbol}_h${featureHorizon}.csv`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      setFeatureMessage(`Exported ${report.dataset_count} rows for ${symbol}. ${report.interpretation}`);
    } catch (error) {
      setFeatureMessage(error instanceof Error ? error.message : "Feature export failed");
    } finally {
      setFeatureLoading(false);
    }
  };

  const exportRawMarketData = async () => {
    const symbol = researchSymbol || data.ranked[0]?.symbol;
    if (!symbol) return;
    setMarketDataLoading(true);
    setMarketDataMessage("Auditing and exporting closed DEMO M1 OHLC history…");
    try {
      const params = new URLSearchParams({ bars_count: "50000" });
      const response = await fetch(
        `/api/research/market-data/${encodeURIComponent(symbol)}?${params.toString()}`,
        { method: "POST" }
      );
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Market-data export failed (${response.status})`);
      if (!Array.isArray(body.bars) || !body.bars.length) {
        throw new Error("The broker returned no closed M1 bars for this instrument.");
      }
      const columns = ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"];
      const escapeCsv = (value: unknown) => {
        const text = String(value ?? "");
        return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
      };
      const metadata = [
        `# symbol=${body.symbol}`,
        `# timeframe=${body.timeframe}`,
        `# account_mode=${body.account_mode}`,
        `# execution_mode=${body.execution_mode}`,
        `# server=${body.server ?? "unknown"}`,
        `# company=${body.company ?? "unknown"}`,
        `# currency=${body.currency ?? "unknown"}`,
        `# generated_at=${body.generated_at}`,
        `# requested_bars=${body.requested_bars}`,
        `# received_bars=${body.received_bars}`,
        `# history_window=${JSON.stringify(body.history_window)}`,
        `# history_quality=${JSON.stringify(body.history_quality)}`,
        `# symbol_contract=${JSON.stringify(body.symbol_contract)}`,
        "# commission_assumption=NOT_CAPTURED",
        "# slippage_assumption=NOT_CAPTURED",
        "# spread_field=broker-reported points per M1 bar; not tick-by-tick executable spread"
      ];
      const csv = [
        ...metadata,
        columns.join(","),
        ...body.bars.map((bar: Record<string, unknown>) =>
          columns.map(column => escapeCsv(bar[column])).join(",")
        )
      ].join("\n");
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `KVR_M2_DEMO_M1_${symbol}_${new Date().toISOString().replace(/[:.]/g, "-")}.csv`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      setMarketDataMessage(
        `Exported ${body.received_bars} closed M1 bars for ${symbol}; ${body.history_quality.gap_count} elapsed-time gaps and ${body.history_quality.invalid_ohlc_count} invalid OHLC rows. Commission and slippage still require explicit assumptions.`
      );
    } catch (error) {
      setMarketDataMessage(error instanceof Error ? error.message : "Market-data export failed");
    } finally {
      setMarketDataLoading(false);
    }
  };

  const runPredictiveModel = async () => {
    const symbol = researchSymbol || data.ranked[0]?.symbol;
    if (!symbol) return;
    const costs = {
      spread_bps_round_trip: Number(spreadBps),
      commission_bps_round_trip: Number(commissionBps),
      slippage_bps_per_side: Number(slippageBps)
    };
    if (![costs.spread_bps_round_trip, costs.commission_bps_round_trip, costs.slippage_bps_per_side]
      .every(value => Number.isFinite(value) && value >= 0)) {
      setModelMessage("Enter finite, non-negative spread, commission and slippage assumptions.");
      return;
    }
    const horizon = Math.max(1, Math.min(500, Math.floor(Number(featureHorizon) || 5)));
    setModelLoading(true);
    setModelMessage("Training on the chronological training window, selecting confidence on validation, then evaluating untouched test data…");
    setModelReport(null);
    try {
      const params = new URLSearchParams({
        horizon_bars: String(horizon),
        embargo_bars: String(horizon),
        bars_count: "50000"
      });
      const response = await fetch(
        `/api/research/model/${encodeURIComponent(symbol)}?${params.toString()}`,
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(costs) }
      );
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Predictive research failed (${response.status})`);
      const result = body as PredictiveReport;
      setModelReport(result);
      setModelMessage(`Completed ${symbol}: ${result.report.status}. ${result.history.feature_rows} feature rows from ${result.history.received_bars} M1 bars.`);
    } catch (error) {
      setModelMessage(error instanceof Error ? error.message : "Predictive research failed");
    } finally {
      setModelLoading(false);
    }
  };

  const runAllPredictiveModels = async () => {
    const costsBySymbol: Record<string, {
      spread_bps_round_trip: number;
      commission_bps_round_trip: number;
      slippage_bps_per_side: number;
    }> = {};
    for (const row of data.ranked) {
      const values = multiCosts[row.symbol];
      if (!values || values.spread.trim() === "" || values.commission.trim() === "" || values.slippage.trim() === "") continue;
      const spread = Number(values.spread);
      const commission = Number(values.commission);
      const slippage = Number(values.slippage);
      if (![spread, commission, slippage].every(value => Number.isFinite(value) && value >= 0)) {
        setModelBatchMessage(`Invalid non-negative cost assumptions for ${row.symbol}.`);
        return;
      }
      costsBySymbol[row.symbol] = {
        spread_bps_round_trip: spread,
        commission_bps_round_trip: commission,
        slippage_bps_per_side: slippage
      };
    }
    if (!Object.keys(costsBySymbol).length) {
      setModelBatchMessage("Enter explicit spread, commission and slippage assumptions for at least one instrument in the Market Watch cost table.");
      return;
    }
    const horizon = Math.max(1, Math.min(500, Math.floor(Number(featureHorizon) || 5)));
    setModelBatchLoading(true);
    setModelBatchMessage("Training independent models across the visible Market Watch universe. Each instrument uses its own costs and chronological partitions…");
    setModelBatchReport(null);
    try {
      const params = new URLSearchParams({
        bars_count: "50000",
        horizon_bars: String(horizon),
        embargo_bars: String(horizon),
        min_validation_trades: "10",
        min_test_trades: "30"
      });
      const response = await fetch(`/api/research/model-all?${params.toString()}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(costsBySymbol)
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Predictive batch failed (${response.status})`);
      const result = body as PredictiveBatchReport;
      setModelBatchReport(result);
      setModelBatchMessage(`Predictive batch finished: ${result.completed_count}/${result.universe_count} completed, ${result.candidate_count} research candidates, ${result.skipped_count} skipped, ${result.failed_count} failed.`);
    } catch (error) {
      setModelBatchMessage(error instanceof Error ? error.message : "Predictive batch failed");
    } finally {
      setModelBatchLoading(false);
    }
  };


  const runPredictiveWalkForwardAll = async () => {
    const costsBySymbol: Record<string, {
      spread_bps_round_trip: number;
      commission_bps_round_trip: number;
      slippage_bps_per_side: number;
    }> = {};
    for (const row of data.ranked) {
      const values = multiCosts[row.symbol];
      if (!values || values.spread.trim() === "" || values.commission.trim() === "" || values.slippage.trim() === "") continue;
      const spread = Number(values.spread);
      const commission = Number(values.commission);
      const slippage = Number(values.slippage);
      if (![spread, commission, slippage].every(value => Number.isFinite(value) && value >= 0)) {
        setWalkForwardMessage(`Invalid non-negative cost assumptions for ${row.symbol}.`);
        return;
      }
      costsBySymbol[row.symbol] = {
        spread_bps_round_trip: spread,
        commission_bps_round_trip: commission,
        slippage_bps_per_side: slippage
      };
    }
    if (!Object.keys(costsBySymbol).length) {
      setWalkForwardMessage("Enter explicit cost assumptions for at least one Market Watch instrument.");
      return;
    }
    const horizon = Math.max(1, Math.min(500, Math.floor(Number(featureHorizon) || 5)));
    setWalkForwardLoading(true);
    setWalkForwardMessage("Running expanding-window model retraining and non-overlapping held-out folds across Market Watch…");
    setWalkForwardReport(null);
    try {
      const params = new URLSearchParams({
        bars_count: "50000",
        horizon_bars: String(horizon),
        embargo_bars: String(horizon),
        min_validation_trades: "10",
        min_test_trades: "10",
        model_epochs: "60"
      });
      const response = await fetch(`/api/research/model-walk-forward-all?${params.toString()}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(costsBySymbol)
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Walk-forward research failed (${response.status})`);
      const result = body as PredictiveWalkForwardBatchReport;
      setWalkForwardReport(result);
      setWalkForwardMessage(`Walk-forward suite finished: ${result.completed_count}/${result.universe_count} completed, ${result.skipped_count} skipped, ${result.failed_count} failed.`);
    } catch (error) {
      setWalkForwardMessage(error instanceof Error ? error.message : "Walk-forward research failed");
    } finally {
      setWalkForwardLoading(false);
    }
  };

  const downloadScenarioOutcomeObservations = () => {
    const observations = scenarioOutcomeReport?.observations ?? [];
    if (!observations.length) {
      setScenarioOutcomeMessage("There are no completed directional outcome rows to export.");
      return;
    }
    const columns = [
      "observed_at", "symbol", "m1_source_bar_time", "m5_source_bar_time",
      "m15_source_bar_time", "m1_close_at_observation", "scenario",
      "scenario_status", "direction", "support_points", "opposition_points",
      "net_evidence_points", "supporting_evidence", "opposing_evidence",
      "next_confirmation", "invalidation", "horizon_m1_bars",
      "quote_midpoint_reference", "future_window_start_time",
      "future_window_end_time", "future_window_bar_count", "exit_close_price",
      "gross_directional_return_bps", "round_trip_cost_assumption_bps",
      "net_directional_return_bps", "favourable_excursion_bps",
      "adverse_excursion_bps", "outcome_label", "sampling_rule",
    ] as const;
    const lines = [
      columns.join(","),
      ...observations.map(row => columns.map(key =>
        JSON.stringify(row[key] ?? "")
      ).join(",")),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "KVR_RAPID_FIRE_scenario_outcomes_" +
      new Date().toISOString().replace(/[:.]/g, "-") + ".csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setScenarioOutcomeMessage("Exported " + observations.length + " row-level scenario outcomes.");
  };
  const downloadScenarioOutcomeSummary = () => {
    const metrics = scenarioOutcomeReport?.metrics ?? [];
    if (!metrics.length) {
      setScenarioOutcomeMessage("There are no aggregate scenario metrics to export.");
      return;
    }
    const columns = [
      "symbol", "scenario", "scenario_status", "horizon_m1_bars",
      "observation_count", "positive_net_follow_through_count",
      "negative_net_follow_through_count", "flat_after_costs_count",
      "positive_net_follow_through_rate", "mean_gross_directional_return_bps",
      "mean_net_directional_return_bps", "median_net_directional_return_bps",
      "mean_favourable_excursion_bps", "mean_adverse_excursion_bps",
      "round_trip_cost_assumption_bps",
    ] as const;
    const lines = [
      columns.join(","),
      ...metrics.map(row => columns.map(key =>
        JSON.stringify(row[key] ?? "")
      ).join(",")),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "KVR_RAPID_FIRE_scenario_summary_" +
      new Date().toISOString().replace(/[:.]/g, "-") + ".csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    setScenarioOutcomeMessage("Exported " + metrics.length + " aggregate scenario rows.");
  };

  const runScenarioOutcomeReplay = async () => {
    const roundTripCosts: Record<string, number> = {};
    for (const row of data.ranked) {
      const values = multiCosts[row.symbol];
      if (!values || values.spread.trim() === "" || values.commission.trim() === ""
          || values.slippage.trim() === "") continue;
      const spread = Number(values.spread);
      const commission = Number(values.commission);
      const slippage = Number(values.slippage);
      if (![spread, commission, slippage].every(
        value => Number.isFinite(value) && value >= 0
      )) {
        setScenarioOutcomeMessage(`Invalid non-negative cost assumptions for ${row.symbol}.`);
        return;
      }
      roundTripCosts[row.symbol] = spread + commission + 2 * slippage;
    }
    if (!Object.keys(roundTripCosts).length) {
      setScenarioOutcomeMessage(
        "Enter explicit spread, commission and per-side slippage for at least one recorded instrument."
      );
      return;
    }
    setScenarioOutcomeLoading(true);
    setScenarioOutcomeMessage("Replaying recorded hypotheses against strictly future closed M1 bars…");
    setScenarioOutcomeReport(null);
    try {
      const response = await fetch("/api/research/scenario-outcomes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(roundTripCosts),
      });
      const body = await response.json();
      if (!response.ok) {
        throw new Error(body.detail ?? `Scenario replay failed (${response.status})`);
      }
      const result = body as ScenarioOutcomeReport;
      setScenarioOutcomeReport(result);
      setScenarioOutcomeMessage(
        `Replay ${result.status}: ${result.diagnostics.evaluated_hypothesis_count} directional outcomes, ${result.diagnostics.incomplete_hypothesis_count} incomplete, ${result.diagnostics.missing_cost_count} missing cost assumptions.`
      );
    } catch (error) {
      setScenarioOutcomeMessage(
        error instanceof Error ? error.message : "Scenario outcome replay failed"
      );
    } finally {
      setScenarioOutcomeLoading(false);
    }
  };


  const downloadEmaReactionOutcomes = () => {
    const rows = emaOutcomeReport?.observations ?? [];
    if (!rows.length) return;
    const columns: (keyof EmaReactionOutcomeObservation)[] = [
      "observed_at", "symbol", "m1_source_bar_time", "ema", "event",
      "reaction_state", "reaction_direction", "origin_side", "touch_count",
      "distance_atr", "horizon_m1_bars", "quote_midpoint_reference",
      "future_window_start_time", "future_window_end_time", "exit_close_price",
      "gross_directional_return_bps", "round_trip_cost_assumption_bps",
      "net_directional_return_bps", "favourable_excursion_bps",
      "adverse_excursion_bps", "outcome_label", "sampling_rule",
    ];
    const lines = [
      columns.join(","),
      ...rows.map(row => columns.map(key => JSON.stringify(row[key] ?? "")).join(",")),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "KVR_RAPID_FIRE_ema_reaction_outcomes_" +
      new Date().toISOString().replace(/[:.]/g, "-") + ".csv";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const runEmaReactionOutcomeReplay = async () => {
    const roundTripCosts: Record<string, number> = {};
    for (const row of data.ranked) {
      const values = multiCosts[row.symbol];
      if (!values || values.spread.trim() === "" || values.commission.trim() === ""
          || values.slippage.trim() === "") continue;
      const spread = Number(values.spread);
      const commission = Number(values.commission);
      const slippage = Number(values.slippage);
      if (![spread, commission, slippage].every(
        value => Number.isFinite(value) && value >= 0
      )) {
        setEmaOutcomeMessage("Invalid non-negative cost assumptions for " + row.symbol + ".");
        return;
      }
      roundTripCosts[row.symbol] = spread + commission + 2 * slippage;
    }
    if (!Object.keys(roundTripCosts).length) {
      setEmaOutcomeMessage(
        "Enter explicit spread, commission and per-side slippage for at least one recorded instrument."
      );
      return;
    }
    setEmaOutcomeLoading(true);
    setEmaOutcomeMessage("Replaying confirmed EMA reactions against future closed M1 bars…");
    setEmaOutcomeReport(null);
    try {
      const response = await fetch("/api/research/ema-reaction-outcomes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(roundTripCosts),
      });
      const body = await response.json();
      if (!response.ok) {
        throw new Error(body.detail ?? "EMA reaction replay failed (" + response.status + ")");
      }
      const result = body as EmaReactionOutcomeReport;
      setEmaOutcomeReport(result);
      setEmaOutcomeMessage(
        "Replay " + result.status + ": " +
        result.diagnostics.evaluated_reaction_horizon_count + " reaction outcomes, " +
        result.diagnostics.incomplete_horizon_count + " incomplete, " +
        result.diagnostics.overlapping_window_skip_count + " overlapping windows skipped."
      );
    } catch (error) {
      setEmaOutcomeMessage(
        error instanceof Error ? error.message : "EMA reaction outcome replay failed"
      );
    } finally {
      setEmaOutcomeLoading(false);
    }
  };

  const updateMultiCost = (symbol: string, field: keyof CostInputs, value: string) => {
    setMultiCosts(current => {
      const previous = current[symbol] ?? { spread: "", commission: "", slippage: "" };
      return { ...current, [symbol]: { ...previous, [field]: value } };
    });
  };

  const runAllBacktests = async () => {
    const costsBySymbol: Record<string, { spread_bps_round_trip: number; commission_bps_round_trip: number; slippage_bps_per_side: number }> = {};
    for (const row of data.ranked) {
      const values = multiCosts[row.symbol];
      if (!values || values.spread.trim() === "" || values.commission.trim() === "" || values.slippage.trim() === "") continue;
      const spread = Number(values.spread), commission = Number(values.commission), slippage = Number(values.slippage);
      if (![spread, commission, slippage].every(value => Number.isFinite(value) && value >= 0)) {
        setMultiMessage(`Invalid non-negative cost assumptions for ${row.symbol}.`);
        return;
      }
      costsBySymbol[row.symbol] = {
        spread_bps_round_trip: spread,
        commission_bps_round_trip: commission,
        slippage_bps_per_side: slippage
      };
    }
    if (!Object.keys(costsBySymbol).length) {
      setMultiMessage("Enter explicit spread, commission, and slippage assumptions for at least one instrument.");
      return;
    }
    setMultiLoading(true); setMultiMessage("Running data audits, directional backtests, EMA stability and walk-forward validation across Market Watch…"); setMultiReport(null);
    try {
      const params = new URLSearchParams({ holding_bars: "5", bars_count: "50000", test_start_fraction: "0.70" });
      const response = await fetch(`/api/research/validate-all?${params.toString()}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(costsBySymbol)
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Multi-asset research failed (${response.status})`);
      setMultiReport(body as MultiAssetReport);
      setMultiMessage(`Completed ${body.completed_count} of ${body.universe_count} instruments; ${body.skipped_count} skipped, ${body.failed_count} failed.`);
    } catch (error) {
      setMultiMessage(error instanceof Error ? error.message : "Multi-asset research failed");
    } finally { setMultiLoading(false); }
  };

  const exportBacktestCsv = () => {
    if (!backtest?.trades.length) return;
    const columns = ["signal_time","entry_time","exit_time","direction","entry_price","exit_price","gross_forward_return","net_forward_return"] as const;
    const lines = [columns.join(","), ...backtest.trades.map(trade =>
      columns.map(key => JSON.stringify(trade[key])).join(",")
    )];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `kvr_m2_backtest_${backtest.symbol}_${new Date().toISOString().replace(/[:.]/g,"-")}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const visible = useMemo(() => data.ranked.filter(row =>
    filter === "ALL" || (filter === "ELIGIBLE" ? row.eligible : row.direction === filter)
  ), [data.ranked, filter]);

  const exportCsv = () => {
    const columns = ["symbol","eligible","direction","regime","score","close","atr","spread","spread_atr_fraction","history_gaps","max_gap_seconds","invalid_ohlc_count","duplicate_timestamp_count","out_of_order_timestamp_count","reason"] as const;
    const lines = [columns.join(","), ...data.ranked.map(row => columns.map(key => JSON.stringify(key === "history_gaps" ? row.history_quality?.gap_count ?? 0 : key === "max_gap_seconds" ? row.history_quality?.max_gap_seconds ?? 0 : key === "invalid_ohlc_count" ? row.history_quality?.invalid_ohlc_count ?? 0 : key === "duplicate_timestamp_count" ? row.history_quality?.duplicate_timestamp_count ?? 0 : key === "out_of_order_timestamp_count" ? row.history_quality?.out_of_order_timestamp_count ?? 0 : row[key as keyof Assessment])).join(","))];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob); const link = document.createElement("a");
    link.href = url; link.download = `kvr_m2_scan_${new Date().toISOString().replace(/[:.]/g,"-")}.csv`;
    link.click(); URL.revokeObjectURL(url);
  };

  const connected = data.connection === "CONNECTED";
  const accountIdentityFault = (data.last_error ?? "")
    .toLowerCase()
    .includes("account identity changed");
  const performanceBreakdownRows = journalProgress
    ? [
        ...journalProgress.descriptive_performance.by_symbol.map((item) => ({
          dimension: "Symbol",
          ...item,
        })),
        ...journalProgress.descriptive_performance.by_direction.map((item) => ({
          dimension: "Direction",
          ...item,
        })),
        ...journalProgress.descriptive_performance.by_signal_regime.map((item) => ({
          dimension: "Signal regime",
          ...item,
        })),
      ]
    : [];
  return <main className="shell">
    <header className="topbar">
      <div><p className="eyebrow">KANDA DEVOPS · TRADING SYSTEMS</p>
        <h1>KVR RAPID FIRE <span>MILLION MAKER</span></h1>
        <p className="muted">M2 Market Intelligence · Full Market Watch · M1 Entry Analysis</p></div>
      <div className={`status ${connected ? "good" : "bad"}`}><i />{data.connection} · DEMO ONLY</div>
    </header>

    <nav className="section-nav" aria-label="Dashboard sections">\n      <a href="#scanner">Overview</a>\n      <a href="#execution">Execution</a>\n      <a href="#evidence">Trade evidence</a>\n      <a href="#opportunities">Opportunities</a>\n      <a href="#research">Research lab</a>\n      <a href="#diagnostics">Diagnostics</a>\n    </nav>\n\n    <section className="safety-strip"><b>{accountIdentityFault ? "ACCOUNT IDENTITY MISMATCH" : data.execution_mode === "DEMO_AUTO" ? "DEMO AUTO EXECUTION" : "DEMO MANAGEMENT / ENTRIES PAUSED"}</b><span>{accountIdentityFault ? "MT5 DEMO account changed; all KVR operations are blocked until restart" : data.execution_mode === "DEMO_AUTO" ? "M1 entries active after risk checks" : "New entries paused; protection and basket management remain active"}</span><span>Global basket profit harvest: +{fmt(data.basket_profit_target_usd ?? 10, 2)} {data.currency ?? "account currency"}</span><span>Global basket loss close: -{fmt(data.basket_loss_limit_usd ?? 20, 2)} {data.currency ?? "account currency"}</span><span>Basket P/L: {data.basket_management?.basket_floating_pnl == null ? "waiting for monitor" : `${fmt(data.basket_management.basket_floating_pnl, 2)} ${data.currency ?? ""}`}</span><span>Close scope: KVR magic only</span></section>

    <section className="metrics">
      <Metric label="Virtual allocation" value={`$${fmt(data.virtual_capital_usd,2)}`} sub="Strategy ledger · isolated" />
      <Metric label="Broker balance" value={data.broker_balance == null ? "—" : `${fmt(data.broker_balance,2)} ${data.currency ?? ""}`} sub={data.server ?? "Waiting for DEMO connection"} />
      <Metric label="Approved symbols" value={String(data.universe_count)} sub={`${data.visible_symbol_count ?? data.universe_count} visible · ${data.rejected_symbols?.length ?? 0} excluded`} />
      <Metric label="Universe mix" value={`Gold ${Object.values(data.asset_classes ?? {}).filter(value => value === "GOLD").length} · FX ${Object.values(data.asset_classes ?? {}).filter(value => value === "FOREX_MAJOR").length} · Boom ${Object.values(data.asset_classes ?? {}).filter(value => value === "BOOM_INDEX").length} · Crash ${Object.values(data.asset_classes ?? {}).filter(value => value === "CRASH_INDEX").length} · Synthetic ${Object.values(data.asset_classes ?? {}).filter(value => value === "DERIV_SYNTHETIC").length}`} sub="Gold + FX both ways · Boom BUY · Crash SELL" />
      <Metric label="Trend-aligned" value={String(data.eligible_count)} sub="EMA structure candidates" />
      <Metric label="Confirmed triggers" value={String(data.ranked.filter(row => row.setup).length)} sub="Pullback + breakout on closed M1" />
    </section>

    <section id="scanner" className="toolbar panel">
      <div><h2>Market Intelligence Scanner</h2><p className="muted">Automatic refresh · {data.scan_interval_seconds}s scan cycle</p></div>
      <div className="actions"><button onClick={() => void runScan()} disabled={loading || !connected}>{loading ? "Scanning…" : "Refresh scan"}</button><button className="secondary" onClick={exportCsv} disabled={!data.ranked.length}>Export CSV</button></div>
    </section>

    <section id="execution" className="toolbar panel control-panel">
      <div>
        <h2>Execution Controls</h2>
        <p className="muted">DEMO only · Global basket harvest target +{fmt(data.basket_profit_target_usd ?? 10, 2)} {data.currency ?? "account currency"} · Stop pauses new entries but keeps position management active</p>
        <p className={data.execution_active ? "control-state active" : "control-state"}>{data.execution_active ? "AUTOMATED ENTRIES ACTIVE" : "NEW ENTRIES PAUSED"} · {data.execution_mode} · {data.execution_active ? `LOT ${data.selected_lot_size ?? selectedLotSize}` : `NEXT START LOT ${selectedLotSize}`}</p>
      </div>
      <div className="lot-size-control">
        <label htmlFor="selected-lot-size">LOT SIZE · PER POSITION</label>
        <input id="selected-lot-size" type="number" min="0.000001" step="any"
          value={selectedLotSize} onChange={event => setSelectedLotSize(event.target.value)}
          disabled={controlBusy || Boolean(data.execution_active)} />
        <small>Applied to each opening and pyramid order. Broker volume rules and the $15 combined initial stop-risk ceiling still apply.</small>
      </div>
      <div className="actions control-actions">
        <button onClick={() => void runControl("start")} disabled={controlBusy || !connected || Boolean(data.execution_active)}>START</button>
        <button className="secondary" onClick={() => void runControl("stop")} disabled={controlBusy || !Boolean(data.execution_active)}>STOP</button>
        <button className="danger" onClick={() => void runControl("close")} disabled={controlBusy || !connected}>CLOSE KVR POSITIONS</button>
        <button className="secondary" onClick={() => void downloadJournal()} disabled={controlBusy}>DOWNLOAD JOURNAL</button>
        <button className="secondary" onClick={() => void downloadReconciledJournal()} disabled={controlBusy || !connected}>DOWNLOAD RECONCILED TRADES</button>
      </div>
    </section>

    <section id="evidence" className="panel research-results">
      <div className="research-heading">
        <div><h2>Broker-confirmed trade evidence</h2><p className="muted">Unique MT5 positions · DEMO magic-number records · target 500 closed positions</p></div>
        <div className="actions">
          <button className="secondary" onClick={() => void downloadEvidenceCsv("/api/journal/archive.csv", "KVR_RAPID_FIRE_broker_deals.csv")} disabled={!journalProgress}>DOWNLOAD BROKER DEALS</button>
          <button className="secondary" onClick={() => void downloadEvidenceCsv("/api/journal/campaigns.csv", "KVR_RAPID_FIRE_campaign_reconciliation.csv")} disabled={!journalProgress}>DOWNLOAD CAMPAIGNS</button>
          <button className="secondary" onClick={() => void downloadEvidenceCsv("/api/journal/ema-interactions.csv", "KVR_RAPID_FIRE_ema_interactions.csv")} disabled={!connected}>DOWNLOAD EMA INTERACTIONS</button>
        </div>
      </div>
      {journalProgress ? <>
        <div className="research-metrics">
          <Metric featured tone={journalProgress.realized_total_net_pnl >= 0 ? "positive" : "negative"} label="REALIZED TOTAL P/L" value={`${journalProgress.realized_total_net_pnl >= 0 ? "+" : ""}${fmt(journalProgress.realized_total_net_pnl, 2)} ${data.currency ?? ""}`} sub={`All KVR broker positions · includes booked partial exits and costs · excludes floating P/L`} />
          <Metric label="Verified closed P/L" value={`${journalProgress.realized_verified_net_pnl >= 0 ? "+" : ""}${fmt(journalProgress.realized_verified_net_pnl, 2)} ${data.currency ?? ""}`} sub="Fully closed positions without reconciliation flags" />
          <Metric label="Completed positions" value={`${journalProgress.completed_position_count}/${journalProgress.target_completed_positions}`} sub={`${journalProgress.remaining_to_target} remaining to target`} />
          <Metric label="Archived broker deals" value={String(journalProgress.archived_deal_count)} sub={`${journalProgress.position_count} unique positions`} />
          <Metric label="Campaign-linked positions" value={String(journalProgress.campaign_linked_position_count)} sub={`${journalProgress.completed_campaign_linked_count} completed and matched`} />
        </div>
        <p className="muted">Descriptive DEMO sample: {journalProgress.descriptive_performance.position_count} closed positions · win rate {journalProgress.descriptive_performance.win_rate == null ? "—" : `${(journalProgress.descriptive_performance.win_rate * 100).toFixed(1)}%`} · profit factor {journalProgress.descriptive_performance.profit_factor == null ? "—" : fmt(journalProgress.descriptive_performance.profit_factor, 2)} · average net {journalProgress.descriptive_performance.average_net_pnl == null ? "—" : fmt(journalProgress.descriptive_performance.average_net_pnl, 2)} {data.currency ?? ""} · median hold {journalProgress.descriptive_performance.median_holding_seconds == null ? "—" : `${journalProgress.descriptive_performance.median_holding_seconds}s`}</p>
        <p className="muted">{journalProgress.descriptive_performance.interpretation}</p>
        {performanceBreakdownRows.length > 0 && <div className="table-wrap">
          <table>
            <thead><tr><th>Dimension</th><th>Group</th><th>Trades</th><th>Win rate</th><th>Profit factor</th><th>Average net P/L</th></tr></thead>
            <tbody>{performanceBreakdownRows.map((item) => <tr key={`${item.dimension}-${item.key}`}>
              <td>{item.dimension}</td><td>{item.key}</td><td>{item.position_count}</td>
              <td>{item.win_rate == null ? "—" : `${(item.win_rate * 100).toFixed(1)}%`}</td>
              <td>{item.profit_factor == null ? "—" : fmt(item.profit_factor, 2)}</td>
              <td>{item.average_net_pnl == null ? "—" : fmt(item.average_net_pnl, 2)} {data.currency ?? ""}</td>
            </tr>)}</tbody>
          </table>
        </div>}
        <p className="muted">Signal context: {journalProgress.signal_context_complete_count} complete · {journalProgress.signal_context_partial_count} partial · {journalProgress.signal_context_conflict_count} conflicting</p>
        <p className="muted">Open: {journalProgress.open_position_count} · Partial: {journalProgress.partially_closed_position_count} · Review required: {journalProgress.review_required_position_count} · Partial campaign links: {journalProgress.campaign_partial_match_position_count} · Unmatched: {journalProgress.campaign_unmatched_position_count} · Multiple campaigns: {journalProgress.campaign_multiple_match_review_count}</p>
        <p className="muted">Last archive sync: {journalProgress.last_sync ? new Date(journalProgress.last_sync).toLocaleString() : "Waiting for first broker-history sync"}{journalProgress.last_sync_error ? ` · Sync warning: ${journalProgress.last_sync_error}` : ""}</p>
      </> : <p className="muted">Waiting for the local DEMO broker archive to initialize. No trade count is assumed before MT5 history is captured.</p>}
    </section>

    {(controlMessage || message || data.last_error || data.basket_monitor_error || data.ema_journal_errors?.length || data.timeframe_context_errors?.length || data.market_structure_errors?.length || data.scenario_journal_errors?.length || data.ema_tick_history_errors?.length) && <div className="notice">{controlMessage || data.basket_monitor_error || data.last_error || (data.ema_journal_errors?.length ? `EMA evidence journal write errors: ${data.ema_journal_errors.map(item => `${item.symbol}: ${item.error}`).join(" · ")}` : "") || (data.timeframe_context_errors?.length ? `M5/M15 context errors: ${data.timeframe_context_errors.map(item => `${item.symbol}: ${item.error}`).join(" · ")}` : "") || (data.market_structure_errors?.length ? `Entry blocked: confirmed M1 protective swing unavailable: ${data.market_structure_errors.map(item => `${item.symbol}: ${item.error}`).join(" · ")}` : "") || (data.scenario_journal_errors?.length ? `Scenario journal errors: ${data.scenario_journal_errors.map(item => `${item.symbol}: ${item.error}`).join(" · ")}` : "") || (data.ema_tick_history_errors?.length ? `EMA tick-history fallback/errors: ${data.ema_tick_history_errors.map(item => `${item.symbol}: ${item.error}`).join(" · ")}` : "") || message}</div>}
    <section id="opportunities" className="panel table-panel">
      <div className="table-head"><div><h2>Ranked opportunities</h2><p className="muted">Sorted by eligibility and transparent 0–100 score</p></div>
        <div className="actions"><button className="secondary" onClick={() => void downloadEvidenceCsv("/api/journal/scenarios.csv", "KVR_RAPID_FIRE_scenario_hypotheses.csv")} disabled={!connected}>DOWNLOAD SCENARIO EVIDENCE</button><select value={filter} onChange={e => setFilter(e.target.value)} aria-label="Filter instruments">
          <option value="ALL">All instruments</option><option value="ELIGIBLE">Eligible only</option><option value="BUY">BUY bias</option><option value="SELL">SELL bias</option><option value="NEUTRAL">Neutral</option>
        </select></div></div>
      <div className="table-wrap"><table><thead><tr><th>#</th><th>Instrument</th><th>Asset class</th><th>Status</th><th>Trigger</th><th>Bias</th><th>Regime</th><th>Score</th><th>Close</th><th>ATR(14)</th><th>Spread/ATR</th><th>EMA live interaction</th><th>EMA tick feed</th><th>Tick dynamics</th><th>MTF context</th><th>Scenario view</th><th>Data gaps</th><th>Max gap (s)</th><th>Bad OHLC</th><th>Assessment</th></tr></thead>
        <tbody>{visible.map((row,index) => <tr key={row.symbol}><td>{index+1}</td><td className="symbol">{row.symbol}</td><td>{({GOLD:"GOLD · BUY/SELL",FOREX_MAJOR:"FOREX MAJOR · BUY/SELL",BOOM_INDEX:"BOOM · BUY ONLY",CRASH_INDEX:"CRASH · SELL ONLY",DERIV_SYNTHETIC:"DERIV SYNTHETIC · BUY/SELL"} as Record<string,string>)[data.asset_classes?.[row.symbol] ?? ""] ?? "—"}</td>
          <td><span className={`pill ${row.eligible ? "eligible" : "rejected"}`}>{row.eligible ? "TREND" : "FILTERED"}</span></td>
          <td><span className={`pill ${row.setup ? "eligible" : "rejected"}`}>{row.setup ? "READY" : "WAIT"}</span></td>
          <td className={row.direction.toLowerCase()}>{row.direction}</td><td>{row.regime}</td><td className="score">{fmt(row.score,1)}</td>
          <td>{fmt(row.close)}</td><td>{fmt(row.atr)}</td><td>{fmt(row.spread_atr_fraction,3)}</td><td>{row.ema_interactions?.filter(item => item.event !== "CLEAR" || item.reaction_state !== "NONE").map(item => `${item.ema} ${item.event} / ${item.reaction_state}${item.reaction_direction !== "NONE" ? ` ${item.reaction_direction}` : ""}`).join(" · ") || "—"}</td><td>{row.ema_tick_feed ? `${row.ema_tick_feed.status} · ${row.ema_tick_feed.ticks_processed}/${row.ema_tick_feed.ticks_received}${row.ema_tick_feed.ticks_skipped_no_m1_context ? ` · NO M1 CONTEXT ${row.ema_tick_feed.ticks_skipped_no_m1_context}` : ""}${row.ema_tick_feed.batch_limit_reached ? " · LIMIT" : ""}` : "—"}</td><td>{row.tick_dynamics ? `${row.tick_dynamics.status} · ${row.tick_dynamics.quote_direction} ${fmt(row.tick_dynamics.price_change_bps,1)} bps · ${fmt(row.tick_dynamics.tick_rate_per_second,1)} ticks/s · spread ×${row.tick_dynamics.spread_expansion_ratio == null ? "—" : fmt(row.tick_dynamics.spread_expansion_ratio,2)}` : "—"}</td><td>{row.multi_timeframe_context ? `${row.multi_timeframe_context.alignment} ${row.multi_timeframe_context.directional_bias} · M1 ${row.multi_timeframe_context.m1_entry_direction} · M5 EMA ${row.multi_timeframe_context.m5_ema_bias} · M5 structure ${row.multi_timeframe_context.m5_structure_bias} · ${row.multi_timeframe_context.m5_structure_event} · ${row.multi_timeframe_context.m5_liquidity_sweep}${row.multi_timeframe_context.m5_equal_high_liquidity ? " · EQH" : ""}${row.multi_timeframe_context.m5_equal_low_liquidity ? " · EQL" : ""}` : "—"}</td><td>{row.scenario_analysis ? `${row.scenario_analysis.favored_scenario} · ${row.scenario_analysis.scenarios.slice(0,2).map(item => `${item.scenario} ${item.status} +${item.support_points}/-${item.opposition_points} (net ${item.net_evidence_points})`).join(" / ")} · ${row.scenario_analysis.calibration_status}` : "—"}</td><td>{row.history_quality?.gap_count ?? "—"}</td><td>{row.history_quality?.max_gap_seconds ?? "—"}</td><td>{row.history_quality?.invalid_ohlc_count ?? "—"}</td><td className="reason">{row.reason}</td></tr>)}
          {!visible.length && <tr><td colSpan={20} className="empty">{connected ? "No assessed instruments yet. Waiting for the first scan." : "Waiting for the local MT5 service. Start KVR_START.bat with MetaTrader 5 open and logged into DEMO."}</td></tr>}
        </tbody></table></div>
      <div className="table-foot"><span>{visible.length} displayed · {data.rejected_symbols?.length ?? 0} excluded · {data.errors.length} symbol errors</span><span>Last scan: {data.last_scan ? new Date(data.last_scan).toLocaleString() : "Not yet completed"}</span></div>
      {data.execution_report && <p className="muted">Execution cycle: {data.execution_report.submitted} order(s) submitted · {data.execution_report.blocked.length} blocked · mode {data.execution_report.mode}</p>}
      {data.execution_report?.blocked.length ? <div className="notice">{data.execution_report.blocked.map(item => item.symbol + ": " + item.reason).join(" · ")}</div> : null}
    </section>


    <section id="research" className="panel research-panel">
      <div className="research-heading">
        <div><h2>Historical M1 Research Backtest</h2><p className="muted">DEMO MT5 history · next-bar-open entries · fixed holding horizon · no execution</p></div>
        <span className="research-tag">READ ONLY</span>
      </div>
      <nav className="research-subnav" aria-label="Research workspaces">\n        <a href="#research-backtest">Single-symbol backtest</a>\n        <a href="#research-market">Market Watch validation</a>\n        <a href="#research-ema">EMA reaction audit</a>\n        <a href="#research-walkforward">Walk-forward</a>\n        <a href="#research-modelbatch">Predictive portfolio</a>\n        <a href="#research-journal">Trade journal</a>\n      </nav>\n      <div id="research-backtest" className="research-controls">
        <label>Market Watch symbol
          <select value={researchSymbol || data.ranked[0]?.symbol || ""} onChange={e => setResearchSymbol(e.target.value)} disabled={!data.ranked.length}>
            {data.ranked.map(row => <option key={row.symbol} value={row.symbol}>{row.symbol}</option>)}
          </select>
        </label>
        <label>Spread (round trip bps)
          <input type="number" min="0" step="0.1" value={spreadBps} onChange={e => setSpreadBps(e.target.value)} />
        </label>
        <label>Commission (round trip bps)
          <input type="number" min="0" step="0.1" value={commissionBps} onChange={e => setCommissionBps(e.target.value)} />
        </label>
        <label>Slippage (per side bps)
          <input type="number" min="0" step="0.1" value={slippageBps} onChange={e => setSlippageBps(e.target.value)} />
        </label>
        <button onClick={() => void runBacktest()} disabled={!connected || !data.ranked.length || backtestLoading}>
          {backtestLoading ? "Running…" : "Run historical backtest"}
        </button>
        <label>Feature target horizon (M1 bars)
          <input type="number" min="1" max="500" value={featureHorizon} onChange={e => setFeatureHorizon(e.target.value)} />
        </label>
        <button className="secondary" onClick={() => void exportFeatureDataset()} disabled={!connected || !data.ranked.length || featureLoading}>
          {featureLoading ? "Building dataset…" : "Export causal feature dataset"}
        </button>
        <button className="secondary" onClick={() => void exportRawMarketData()} disabled={!connected || !data.ranked.length || marketDataLoading}>
          {marketDataLoading ? "Exporting M1 history…" : "Export raw DEMO M1 history"}
        </button>
        <button onClick={() => void runPredictiveModel()} disabled={!connected || !data.ranked.length || modelLoading}>
          {modelLoading ? "Training / validating…" : "Train predictive baseline"}
        </button>
      </div>
      <p className="muted">Default model: EMA 9/21/50, five-bar holding period, 5,000-bar request (terminal history may return fewer). Only the final 30% is evaluated; earlier candles warm the indicators.</p>
      {featureMessage && <div className="notice">{featureMessage}</div>}
      {marketDataMessage && <div className="notice">{marketDataMessage}</div>}
      {modelMessage && <div className="notice">{modelMessage}</div>}
      {modelReport && <div className="research-results">
        <div className="research-heading">
          <div><h3>Predictive model · {modelReport.symbol}</h3>
            <p className="muted">{modelReport.report.model} · {modelReport.report.feature_count} causal features · {modelReport.report.status}</p></div>
          <span className="research-tag">RESEARCH ONLY</span>
        </div>
        <div className="research-metrics">
          <Metric label="Training rows" value={String(modelReport.report.training.sample_count)} sub="Model fit and scaling only" />
          <Metric label="Validation threshold" value={modelReport.report.validation.selected_confidence_threshold?.toFixed(2) ?? "Unavailable"} sub="Selected on validation only" />
          <Metric label="Test balanced accuracy" value={modelReport.report.test.classification.balanced_accuracy == null ? "—" : formatPercent(modelReport.report.test.classification.balanced_accuracy)} sub={`Accuracy ${formatPercent(modelReport.report.test.classification.accuracy)} · baseline ${formatPercent(modelReport.report.test.classification.majority_class_baseline_accuracy)}`} />
          <Metric label="Test net mean" value={modelReport.report.test.net_trade_metrics ? formatPercent(modelReport.report.test.net_trade_metrics.mean_forward_return) : "—"} sub={`${modelReport.report.test.selected_threshold_trade_count} non-overlapping test trades`} />
        </div>
        <p className="muted">Test Brier score: {fmt(modelReport.report.test.classification.brier_score,4)} · Log loss: {fmt(modelReport.report.test.classification.log_loss,4)} · Net win rate: {modelReport.report.test.net_trade_metrics ? formatPercent(modelReport.report.test.net_trade_metrics.win_rate) : "—"}</p>
        <p className="research-disclaimer">{modelReport.report.interpretation}</p>
      </div>}
      <p className="muted">Feature export creates time-aligned predictors from current and earlier completed candles, plus a future close-to-close target. Target columns are labels only, never live inputs.</p>
      <div id="research-market" className="multi-research">
        <h3>Full Market Watch empirical validation</h3>
        <p className="muted">Set costs independently for each instrument. Instruments without all three assumptions are skipped; no Gold assumptions are copied to other markets. Scenario replay uses spread RT + commission RT + 2 × slippage per side as its round-trip cost assumption.</p>
        <div className="table-wrap"><table><thead><tr><th>Instrument</th><th>Spread RT (bps)</th><th>Commission RT (bps)</th><th>Slippage / side (bps)</th></tr></thead>
          <tbody>{data.ranked.map(row => {
            const values = multiCosts[row.symbol] ?? { spread: "", commission: "", slippage: "" };
            return <tr key={row.symbol}><td className="symbol">{row.symbol}</td>
              <td><input aria-label={`${row.symbol} spread round trip bps`} type="number" min="0" step="0.1" value={values.spread} onChange={e => updateMultiCost(row.symbol, "spread", e.target.value)} /></td>
              <td><input aria-label={`${row.symbol} commission round trip bps`} type="number" min="0" step="0.1" value={values.commission} onChange={e => updateMultiCost(row.symbol, "commission", e.target.value)} /></td>
              <td><input aria-label={`${row.symbol} slippage per side bps`} type="number" min="0" step="0.1" value={values.slippage} onChange={e => updateMultiCost(row.symbol, "slippage", e.target.value)} /></td>
            </tr>;
          })}</tbody></table></div>
        <button onClick={() => void runAllBacktests()} disabled={!connected || !data.ranked.length || multiLoading}>
          {multiLoading ? "Researching all instruments…" : "Run full empirical validation"}
        </button>
        <button onClick={() => void runAllPredictiveModels()} disabled={!connected || !data.ranked.length || modelBatchLoading}>
          {modelBatchLoading ? "Training all predictive models…" : "Run full Market Watch predictive batch"}
        </button>
        <button onClick={() => void runPredictiveWalkForwardAll()} disabled={!connected || !data.ranked.length || walkForwardLoading}>
          {walkForwardLoading ? "Running predictive walk-forward…" : "Run predictive walk-forward across Market Watch"}
        </button>
        <button onClick={() => void runScenarioOutcomeReplay()} disabled={!connected || scenarioOutcomeLoading}>
          {scenarioOutcomeLoading ? "Replaying scenario outcomes…" : "Replay recorded scenario hypotheses"}
        </button>
        {scenarioOutcomeMessage && <div className="notice">{scenarioOutcomeMessage}</div>}
        {scenarioOutcomeReport && <>
          <button className="secondary" onClick={downloadScenarioOutcomeSummary} disabled={!scenarioOutcomeReport.metrics.length}>DOWNLOAD AGGREGATE SUMMARY CSV ({scenarioOutcomeReport.metrics.length})</button>
          <button className="secondary" onClick={downloadScenarioOutcomeObservations} disabled={!scenarioOutcomeReport.observations.length}>
            DOWNLOAD ROW-LEVEL OUTCOME CSV ({scenarioOutcomeReport.observations.length})
          </button>
          <p className="research-disclaimer">{scenarioOutcomeReport.interpretation}</p>
          <p className="muted">
            {scenarioOutcomeReport.measurement} · horizons: {scenarioOutcomeReport.horizons_m1_bars.join(", ")} M1 bars ·
            unique source bars: {scenarioOutcomeReport.diagnostics.unique_source_bar_count} ·
            overlapping windows skipped: {scenarioOutcomeReport.diagnostics.overlapping_snapshot_horizon_skip_count} ·
            calibration: {scenarioOutcomeReport.calibration_status}
          </p>
          <div className="table-wrap"><table>
            <thead><tr>
              <th>Instrument</th><th>Scenario</th><th>Class</th><th>Horizon</th>
              <th>Samples</th><th>Positive net</th><th>Mean net (bps)</th>
              <th>Median net (bps)</th><th>MFE (bps)</th><th>MAE (bps)</th><th>Costs (bps)</th>
            </tr></thead>
            <tbody>{scenarioOutcomeReport.metrics.map((item,index) => <tr key={`${item.symbol}-${item.scenario}-${item.horizon_m1_bars}-${index}`}>
              <td className="symbol">{item.symbol}</td><td>{item.scenario}</td><td>{item.scenario_status}</td>
              <td>{item.horizon_m1_bars}</td><td>{item.observation_count}</td>
              <td>{formatPercent(item.positive_net_follow_through_rate)}</td>
              <td>{fmt(item.mean_net_directional_return_bps,1)}</td>
              <td>{fmt(item.median_net_directional_return_bps,1)}</td>
              <td>{fmt(item.mean_favourable_excursion_bps,1)}</td>
              <td>{fmt(item.mean_adverse_excursion_bps,1)}</td>
              <td>{fmt(item.round_trip_cost_assumption_bps,1)}</td>
            </tr>)}
              {!scenarioOutcomeReport.metrics.length && <tr><td colSpan={11} className="empty">No complete directional outcome samples are available yet.</td></tr>}
            </tbody>
          </table></div>
          {(scenarioOutcomeReport.history_errors?.length || scenarioOutcomeReport.diagnostics.invalid_history_symbols.length) ? <div className="notice">
            History warnings: {[...(scenarioOutcomeReport.history_errors ?? []), ...scenarioOutcomeReport.diagnostics.invalid_history_symbols].map(item => `${item.symbol}: ${item.error}`).join(" · ")}
          </div> : null}
        </>}

        <div id="research-ema" className="panel research-panel">
          <div><h3>EMA Touch / Reaction Outcome Audit</h3>
            <p className="muted">Confirmed EMA rejection, penetration and reclaim episodes · future closed M1 candles · explicit costs</p>
          </div>
          <button onClick={() => void runEmaReactionOutcomeReplay()} disabled={!connected || emaOutcomeLoading}>
            {emaOutcomeLoading ? "Replaying EMA reactions…" : "Replay confirmed EMA reactions"}
          </button>
          {emaOutcomeMessage && <div className="notice">{emaOutcomeMessage}</div>}
          {emaOutcomeReport && <>
            <button className="secondary" onClick={downloadEmaReactionOutcomes} disabled={!emaOutcomeReport.observations.length}>
              DOWNLOAD EMA REACTION OUTCOMES CSV ({emaOutcomeReport.observations.length})
            </button>
            <p className="research-disclaimer">{emaOutcomeReport.interpretation}</p>
            <p className="muted">
              {emaOutcomeReport.measurement} · horizons: {emaOutcomeReport.horizons_m1_bars.join(", ")} M1 bars ·
              confirmed reactions: {emaOutcomeReport.diagnostics.confirmed_reaction_count} ·
              overlapping windows skipped: {emaOutcomeReport.diagnostics.overlapping_window_skip_count} ·
              calibration: {emaOutcomeReport.calibration_status}
            </p>
            <div className="table-wrap"><table>
              <thead><tr>
                <th>Instrument</th><th>EMA</th><th>Reaction</th><th>Direction</th>
                <th>Horizon</th><th>Samples</th><th>Positive net rate</th><th>Positive / Negative / Flat</th>
                <th>Mean net (bps)</th><th>Median net (bps)</th><th>MFE (bps)</th>
                <th>MAE (bps)</th><th>Costs (bps)</th>
              </tr></thead>
              <tbody>{emaOutcomeReport.metrics.map((item,index) =>
                <tr key={item.symbol + "-" + item.ema + "-" + item.reaction_state + "-" + item.horizon_m1_bars + "-" + index}>
                  <td className="symbol">{item.symbol}</td><td>{item.ema}</td>
                  <td>{item.reaction_state}</td><td>{item.reaction_direction}</td>
                  <td>{item.horizon_m1_bars}</td><td>{item.observation_count}</td>
                  <td>{formatPercent(item.positive_net_follow_through_rate)}</td>
                  <td>{item.positive_net_follow_through_count} / {item.negative_net_follow_through_count} / {item.flat_after_costs_count}</td>
                  <td>{fmt(item.mean_net_directional_return_bps,1)}</td>
                  <td>{fmt(item.median_net_directional_return_bps,1)}</td>
                  <td>{fmt(item.mean_favourable_excursion_bps,1)}</td>
                  <td>{fmt(item.mean_adverse_excursion_bps,1)}</td>
                  <td>{fmt(item.round_trip_cost_assumption_bps,1)}</td>
                </tr>
              )}
                {!emaOutcomeReport.metrics.length && <tr><td colSpan={13} className="empty">No complete confirmed EMA reaction outcomes are available yet.</td></tr>}
              </tbody>
            </table></div>
            {(emaOutcomeReport.history_errors?.length || emaOutcomeReport.diagnostics.invalid_history_symbols.length) ? <div className="notice">
              History warnings: {[...(emaOutcomeReport.history_errors ?? []), ...emaOutcomeReport.diagnostics.invalid_history_symbols].map(item => item.symbol + ": " + item.error).join(" · ")}
            </div> : null}
          </>}
        </div>

        <div id="research-walkforward" className="research-anchor" />\n        {walkForwardMessage && <div className="notice">{walkForwardMessage}</div>}
        {walkForwardReport && <>
          <div className="research-metrics">
            <Metric label="Universe" value={String(walkForwardReport.universe_count)} sub="Visible Market Watch instruments" />
            <Metric label="Completed" value={String(walkForwardReport.completed_count)} sub="Walk-forward evaluations" />
            <Metric label="Skipped / failed" value={`${walkForwardReport.skipped_count} / ${walkForwardReport.failed_count}`} sub="Missing costs or isolated errors" />
          </div>
          <div className="table-wrap"><table><thead><tr>
            <th>Instrument</th><th>Status</th><th>Folds</th><th>Qualified folds</th><th>Positive net folds</th><th>Held-out trades</th><th>Pooled net mean</th><th>Pooled compounded</th>
          </tr></thead><tbody>{walkForwardReport.results.map(item => <tr key={item.symbol}>
            <td className="symbol">{item.symbol}</td>
            <td>{item.status === "COMPLETED" ? item.report?.status ?? item.status : item.status}</td>
            <td>{item.report?.fold_count ?? "—"}</td>
            <td>{item.report?.qualified_fold_count ?? "—"}</td>
            <td>{item.report?.positive_net_fold_fraction == null ? "—" : formatPercent(item.report.positive_net_fold_fraction)}</td>
            <td>{item.report?.total_test_trades ?? "—"}</td>
            <td>{item.report?.pooled_net_test_metrics ? formatPercent(item.report.pooled_net_test_metrics.mean_forward_return) : "—"}</td>
            <td>{item.report?.pooled_net_test_metrics ? formatPercent(item.report.pooled_net_test_metrics.compounded_return) : "—"}</td>
          </tr>)}</tbody></table></div>
          <p className="research-disclaimer">{walkForwardReport.interpretation}</p>
          <section className="research-results">
            <h3>Cross-asset robustness · walk-forward consistency</h3>
            <p className="research-disclaimer">{walkForwardReport.cross_asset_robustness.interpretation}</p>
            <div className="table-wrap"><table><thead><tr>
              <th>Instrument</th><th>Qualified folds</th><th>Positive net folds</th><th>1.5× cost net mean</th><th>Robustness tier</th>
            </tr></thead><tbody>{walkForwardReport.cross_asset_robustness.ranking.map(row => {
              const stress = row.cost_stress.find(item => item.cost_multiplier === 1.5);
              return <tr key={row.symbol}>
                <td className="symbol">{row.symbol}</td>
                <td>{row.qualified_fold_count}</td>
                <td>{row.positive_net_fold_fraction == null ? "—" : formatPercent(row.positive_net_fold_fraction)}</td>
                <td>{stress?.pooled_net_mean_return == null ? "—" : formatPercent(stress.pooled_net_mean_return)}</td>
                <td>{row.robustness_tier.replace(/_/g, " ")}</td>
              </tr>;
            })}</tbody></table></div>
            <h4>Per-instrument significance · Holm family-wise correction</h4>
            <p className="research-disclaimer">{walkForwardReport.cross_asset_robustness.multiple_testing.interpretation}</p>
            <div className="table-wrap"><table><thead><tr><th>Instrument</th><th>Held-out trades</th><th>Active folds</th><th>Mean net return</th><th>Raw p-value</th><th>Holm-adjusted p</th><th>Decision</th></tr></thead>
              <tbody>{walkForwardReport.cross_asset_robustness.multiple_testing.results.map(row => <tr key={row.symbol}>
                <td>{row.symbol}</td><td>{row.observation_count}</td><td>{row.active_fold_count}</td>
                <td>{formatPercent(row.mean_net_test_return)}</td><td>{row.raw_one_sided_p_value.toFixed(4)}</td>
                <td>{row.holm_adjusted_p_value.toFixed(4)}</td><td>{row.status.replace(/_/g, " ")}</td>
              </tr>)}</tbody></table></div>
            <p className="research-disclaimer">{walkForwardReport.cross_asset_robustness.guardrails.join(" ")}</p>
          </section>
          <section className="research-results">
            <h3>Synchronized walk-forward portfolio replay · $100 virtual capital</h3>
            <p className="research-disclaimer">{walkForwardReport.walk_forward_portfolio.interpretation}</p>
            <p className="research-disclaimer">{walkForwardReport.walk_forward_portfolio.statistical_confidence?.interpretation}</p>
            <p className="research-disclaimer">Qualification requires at least 100 portfolio exit events, 5 active held-out folds, a strictly positive 95% bootstrap return interval, and at least 95% bootstrap probability of positive return. Passing is only a gate for further DEMO research.</p>
            <div className="research-metrics">
              <Metric label="Portfolio status" value={walkForwardReport.walk_forward_portfolio.status} sub="Common held-out fold windows" />
              <Metric label="Final virtual equity" value={walkForwardReport.walk_forward_portfolio.final_virtual_equity == null ? "—" : walkForwardReport.walk_forward_portfolio.final_virtual_equity.toFixed(2)} sub={walkForwardReport.walk_forward_portfolio.trade_count + " synchronized test trades"} />
              <Metric label="Net return" value={walkForwardReport.walk_forward_portfolio.net_return == null ? "—" : formatPercent(walkForwardReport.walk_forward_portfolio.net_return)} sub="Fixed equal per-symbol sleeves" />
              <Metric label="Maximum drawdown" value={walkForwardReport.walk_forward_portfolio.max_drawdown == null ? "—" : formatPercent(walkForwardReport.walk_forward_portfolio.max_drawdown)} sub="Realized exit-event equity" />
              <Metric label="Longest underwater" value={walkForwardReport.walk_forward_portfolio.risk_diagnostics == null ? "—" : Math.round(walkForwardReport.walk_forward_portfolio.risk_diagnostics.longest_drawdown_seconds / 3600) + "h"} sub={walkForwardReport.walk_forward_portfolio.risk_diagnostics?.unrecovered_drawdown_at_test_end ? "Unrecovered at test end" : "Maximum realized duration"} />
              <Metric label="Concurrent positions" value={String(walkForwardReport.walk_forward_portfolio.max_simultaneous_open_positions ?? "—")} sub="Across synchronized symbols" />
              <Metric label="Statistical evidence" value={walkForwardReport.walk_forward_portfolio.statistical_confidence?.status?.replace(/_/g, " ") ?? "UNAVAILABLE"} sub={(walkForwardReport.walk_forward_portfolio.statistical_confidence?.observation_count ?? 0) + " exit events · " + (walkForwardReport.walk_forward_portfolio.statistical_confidence?.fold_count ?? 0) + " active folds"} />
              <Metric label="95% return interval" value={walkForwardReport.walk_forward_portfolio.statistical_confidence?.net_return_ci_95 ? formatPercent(walkForwardReport.walk_forward_portfolio.statistical_confidence.net_return_ci_95.lower) + " to " + formatPercent(walkForwardReport.walk_forward_portfolio.statistical_confidence.net_return_ci_95.upper) : "—"} sub="Moving-block bootstrap" />
              <Metric label="Positive-return probability" value={walkForwardReport.walk_forward_portfolio.statistical_confidence?.probability_positive_net_return == null ? "—" : formatPercent(walkForwardReport.walk_forward_portfolio.statistical_confidence.probability_positive_net_return)} sub="Bootstrap resamples" />
              <Metric label="95th percentile drawdown" value={walkForwardReport.walk_forward_portfolio.statistical_confidence?.bootstrap_max_drawdown_p95 == null ? "—" : formatPercent(walkForwardReport.walk_forward_portfolio.statistical_confidence.bootstrap_max_drawdown_p95)} sub="Bootstrap stress distribution" />
            </div>
            <div className="table-wrap"><table><thead><tr><th>Fold</th><th>Common start</th><th>Common end</th><th>Participating instruments</th><th>Trades</th></tr></thead>
              <tbody>{walkForwardReport.walk_forward_portfolio.folds.map(fold => <tr key={fold.fold}>
                <td>{fold.fold}</td><td>{new Date(fold.common_start * 1000).toLocaleString()}</td>
                <td>{new Date(fold.common_end * 1000).toLocaleString()}</td>
                <td>{fold.participating_symbols.join(", ")}</td><td>{fold.trade_count}</td>
              </tr>)}</tbody></table></div>
          </section>
          {walkForwardReport.results.filter(item => item.status === "COMPLETED" && item.report).map(item => <div key={item.symbol}>
            <h4>{item.symbol} · Transaction-cost stress</h4>
            <div className="table-wrap"><table><thead><tr><th>Cost multiplier</th><th>Total round-trip bps</th><th>Held-out trades</th><th>Qualified folds</th><th>Positive folds</th><th>Pooled net mean</th><th>Pooled compounded</th><th>Positive net mean?</th></tr></thead>
              <tbody>{item.report!.cost_stress.map(scenario => <tr key={scenario.cost_multiplier}><td>{scenario.cost_multiplier.toFixed(1)}×</td><td>{scenario.effective_total_round_trip_bps.toFixed(2)}</td><td>{scenario.total_test_trades}</td><td>{scenario.qualified_fold_count}</td><td>{scenario.positive_net_fold_fraction == null ? "—" : formatPercent(scenario.positive_net_fold_fraction)}</td><td>{scenario.pooled_net_test_metrics ? formatPercent(scenario.pooled_net_test_metrics.mean_forward_return) : "—"}</td><td>{scenario.pooled_net_test_metrics ? formatPercent(scenario.pooled_net_test_metrics.compounded_return) : "—"}</td><td>{scenario.pooled_net_test_metrics == null ? "—" : scenario.survives_positive_net_mean ? "Yes" : "No"}</td></tr>)}</tbody>
            </table></div>
          </div>)}
          {walkForwardReport.results.filter(item => item.status === "COMPLETED" && item.report).map(item => <section className="research-results" key={item.symbol + "-regimes"}>
            <h4>{item.symbol} · Held-out regime coverage and outcomes</h4>
            <p className="research-disclaimer">
              {item.report!.regime_definition.method.replace(/_/g, " ")}; TRENDING ≥ {item.report!.regime_definition.trending_minimum_atr.toFixed(2)} ATR,
              RANGING ≤ {item.report!.regime_definition.ranging_maximum_atr.toFixed(2)} ATR, TRANSITIONAL otherwise.
              Labels are calculated from each completed signal bar.
            </p>
            <div className="table-wrap"><table><thead><tr>
              <th>Regime</th><th>Held-out M1 samples</th><th>Sample share</th><th>Trades</th><th>Net mean</th><th>Net compounded</th><th>Win rate</th>
            </tr></thead><tbody>{Object.entries(item.report!.heldout_regime_sample_counts).map(([regime, coverage]) => {
              const metrics = item.report!.heldout_regime_trade_metrics[regime];
              return <tr key={regime}>
                <td>{regime}</td><td>{coverage.sample_count}</td><td>{formatPercent(coverage.sample_fraction)}</td>
                <td>{metrics?.trade_count ?? 0}</td>
                <td>{metrics?.net_metrics ? formatPercent(metrics.net_metrics.mean_forward_return) : "—"}</td>
                <td>{metrics?.net_metrics ? formatPercent(metrics.net_metrics.compounded_return) : "—"}</td>
                <td>{metrics?.net_metrics ? formatPercent(metrics.net_metrics.win_rate) : "—"}</td>
              </tr>;
            })}</tbody></table></div>
          </section>)}
          {walkForwardReport.results.filter(item => item.status === "COMPLETED" && item.report).map(item => <div key={item.symbol + "-folds"}>
            <h4>{item.symbol} · Fold diagnostics</h4>
            <div className="table-wrap"><table><thead><tr><th>Fold</th><th>Status</th><th>Selected threshold</th><th>Test trades</th><th>Net mean</th><th>Net drawdown</th></tr></thead>
              <tbody>{item.report!.folds.map(fold => <tr key={fold.fold}><td>{fold.fold}</td><td>{fold.status}</td><td>{fold.selected_confidence_threshold == null ? "—" : formatPercent(fold.selected_confidence_threshold)}</td><td>{fold.test_trade_count}</td><td>{fold.test_net_metrics ? formatPercent(fold.test_net_metrics.mean_forward_return) : "—"}</td><td>{fold.test_net_metrics ? formatPercent(fold.test_net_metrics.max_drawdown) : "—"}</td></tr>)}</tbody>
            </table></div>
          </div>)}
        </>}
        <div id="research-modelbatch" className="research-anchor" />\n        {modelBatchMessage && <div className="notice">{modelBatchMessage}</div>}
        {modelBatchReport && <>
          <div className="research-metrics">
            <Metric label="Universe" value={String(modelBatchReport.universe_count)} sub="Visible Market Watch instruments" />
            <Metric label="Completed" value={String(modelBatchReport.completed_count)} sub="Independent model evaluations" />
            <Metric label="Research candidates" value={String(modelBatchReport.candidate_count)} sub="Passed research-only promotion gate" />
            <Metric label="Skipped / failed" value={`${modelBatchReport.skipped_count} / ${modelBatchReport.failed_count}`} sub="Missing costs or isolated errors" />
          </div>
          <section className="research-results">
            <h3>Held-out portfolio replay · $100 virtual allocation</h3>
            <div className="research-metrics">
              <Metric label="Portfolio status" value={modelBatchReport.cross_asset_intelligence.portfolio_test.status} sub="Synchronized untouched test window" />
              <Metric label="Final virtual equity" value={modelBatchReport.cross_asset_intelligence.portfolio_test.final_virtual_equity == null ? "—" : `${modelBatchReport.cross_asset_intelligence.portfolio_test.final_virtual_equity.toFixed(2)}`} sub={modelBatchReport.cross_asset_intelligence.portfolio_test.trade_count + " test trades"} />
              <Metric label="Net return" value={modelBatchReport.cross_asset_intelligence.portfolio_test.net_return == null ? "—" : formatPercent(modelBatchReport.cross_asset_intelligence.portfolio_test.net_return)} sub="Equal fixed per-symbol sleeves" />
              <Metric label="Maximum drawdown" value={modelBatchReport.cross_asset_intelligence.portfolio_test.max_drawdown == null ? "—" : formatPercent(modelBatchReport.cross_asset_intelligence.portfolio_test.max_drawdown)} sub="Observed on realized exit events" />
              <Metric label="Win rate" value={modelBatchReport.cross_asset_intelligence.portfolio_test.win_rate == null ? "—" : formatPercent(modelBatchReport.cross_asset_intelligence.portfolio_test.win_rate)} sub="Held-out portfolio trades" />
              <Metric label="Drawdown episodes" value={String(modelBatchReport.cross_asset_intelligence.portfolio_test.risk_diagnostics?.drawdown_episode_count ?? "—")} sub="Observed peak-to-recovery periods" />
              <Metric label="Longest underwater" value={String(Math.round((modelBatchReport.cross_asset_intelligence.portfolio_test.risk_diagnostics?.longest_drawdown_seconds ?? 0) / 3600)) + "h"} sub={modelBatchReport.cross_asset_intelligence.portfolio_test.risk_diagnostics?.unrecovered_drawdown_at_test_end ? "Still unrecovered at test end" : "Maximum realized duration"} />
              <Metric label="Concurrent losing trades" value={String(modelBatchReport.cross_asset_intelligence.portfolio_test.risk_diagnostics?.max_simultaneous_losing_positions ?? "—")} sub="Overlapping negative-return intervals" />

              <Metric label="Profit factor" value={modelBatchReport.cross_asset_intelligence.portfolio_test.profit_factor == null ? "—" : modelBatchReport.cross_asset_intelligence.portfolio_test.profit_factor.toFixed(2)} sub="Net sleeve P&L" />
              <Metric label="Max simultaneous positions" value={String(modelBatchReport.cross_asset_intelligence.portfolio_test.max_simultaneous_open_positions ?? "—")} sub="Across included symbols" />
            </div>
            <p className="research-disclaimer">{modelBatchReport.cross_asset_intelligence.portfolio_test.interpretation}</p>
            {modelBatchReport.cross_asset_intelligence.common_test_window && <p className="muted">Common held-out window: {new Date(modelBatchReport.cross_asset_intelligence.common_test_window.start * 1000).toLocaleString()} – {new Date(modelBatchReport.cross_asset_intelligence.common_test_window.end * 1000).toLocaleString()}</p>}
            <h3>Validation-only instrument ranking</h3>
            <div className="table-wrap"><table><thead><tr><th>Rank</th><th>Instrument</th><th>Validation net mean</th><th>Validation trades</th><th>Selected threshold</th></tr></thead>
              <tbody>{modelBatchReport.cross_asset_intelligence.ranking.map((row, index) => <tr key={row.symbol}><td>{index + 1}</td><td className="symbol">{row.symbol}</td><td>{formatPercent(row.validation_net_mean_return)}</td><td>{row.validation_trade_count}</td><td>{formatPercent(row.selected_confidence_threshold)}</td></tr>)}</tbody>
            </table></div>
            <h3>Held-out cross-asset redundancy</h3>
            <div className="table-wrap"><table><thead><tr><th>Instrument A</th><th>Instrument B</th><th>Aligned trade timestamps</th><th>Test return correlation</th><th>Redundant ≥ {formatPercent(modelBatchReport.cross_asset_intelligence.test_period_redundancy.threshold)}</th></tr></thead>
              <tbody>{modelBatchReport.cross_asset_intelligence.test_period_redundancy.pairs.map(pair => <tr key={pair.symbol_a + pair.symbol_b}><td>{pair.symbol_a}</td><td>{pair.symbol_b}</td><td>{pair.aligned_test_timestamps}</td><td>{pair.test_return_correlation == null ? "Insufficient / constant data" : pair.test_return_correlation.toFixed(3)}</td><td>{pair.redundant_at_threshold == null ? "—" : pair.redundant_at_threshold ? "Yes" : "No"}</td></tr>)}</tbody>
            </table></div>
          </section>
          <div className="table-wrap"><table><thead><tr>
            <th>Instrument</th><th>Status</th><th>Test balanced accuracy</th><th>Test trades</th><th>Net mean return</th>
          </tr></thead><tbody>{modelBatchReport.results.map(item => <tr key={item.symbol}>
            <td className="symbol">{item.symbol}</td>
            <td>{item.status === "COMPLETED" ? item.report?.status ?? item.status : item.status}</td>
            <td>{item.report?.test.classification.balanced_accuracy == null ? "—" : formatPercent(item.report.test.classification.balanced_accuracy)}</td>
            <td>{item.report?.test.selected_threshold_trade_count ?? "—"}</td>
            <td>{item.report?.test.net_trade_metrics ? formatPercent(item.report.test.net_trade_metrics.mean_forward_return) : "—"}</td>
          </tr>)}</tbody></table></div>
          <p className="research-disclaimer">{modelBatchReport.interpretation}</p>
        </>}

        {multiMessage && <div className="notice">{multiMessage}</div>}
        {multiReport && <><div className="research-metrics">
          <Metric label="Universe" value={String(multiReport.universe_count)} sub="Visible Market Watch instruments" />
          <Metric label="Completed" value={String(multiReport.completed_count)} sub="Backtests completed" />
          <Metric label="Skipped" value={String(multiReport.skipped_count)} sub="Missing explicit costs or assumptions" />
          <Metric label="Failed" value={String(multiReport.failed_count)} sub="Instrument-level errors" />
        </div>
        <div className="table-wrap"><table><thead><tr><th>Instrument</th><th>Status</th><th>Bars received/requested</th><th>History days</th><th>Gaps</th><th>Trades</th><th>BUY</th><th>SELL</th><th>Gross mean</th><th>Net mean</th><th>Net win rate</th><th>Stable configs</th><th>Details</th></tr></thead>
          <tbody>{multiReport.results.map(item => <tr key={item.symbol}><td className="symbol">{item.symbol}</td><td>{item.status}</td>
            <td>{item.history_window ? `${item.history_window.received_bars}/${item.history_window.requested_bars}` : item.history_quality?.bar_count ?? "—"}</td><td>{item.history_window?.span_days.toFixed(2) ?? "—"}</td><td>{item.history_quality?.gap_count ?? "—"}</td>
            <td>{item.baseline?.trade_count ?? "—"}</td>
            <td>{item.baseline?.directional_metrics.BUY.trade_count ?? "—"}</td>
            <td>{item.baseline?.directional_metrics.SELL.trade_count ?? "—"}</td>
            <td>{item.baseline?.gross_metrics ? formatPercent(item.baseline.gross_metrics.mean_forward_return) : "—"}</td>
            <td>{item.baseline?.net_metrics ? formatPercent(item.baseline.net_metrics.mean_forward_return) : "—"}</td>
            <td>{item.baseline?.net_metrics ? formatPercent(item.baseline.net_metrics.win_rate) : "—"}</td>
            <td>{item.validation?.parameter_stability?.positive_net_configuration_fraction != null ? formatPercent(item.validation.parameter_stability.positive_net_configuration_fraction) : "—"}</td>
            <td className="reason">{item.error ?? item.validation?.warnings.join(" | ") ?? "—"}</td></tr>)}</tbody></table></div>
        <p className="research-disclaimer">{multiReport.interpretation}</p></>}
      </div>

      <div id="research-journal" className="research-anchor" />\n      {backtestMessage && <div className="notice">{backtestMessage}</div>}
      {backtest && <div className="research-results">
        <div className="research-metrics">
          <Metric label="Symbol" value={backtest.symbol} sub={`${backtest.trade_count} non-overlapping trades`} />
          <Metric label="Gross mean return" value={backtest.gross_metrics ? formatPercent(backtest.gross_metrics.mean_forward_return) : "—"} sub="Before estimated costs" />
          <Metric label="Net mean return" value={backtest.net_metrics ? formatPercent(backtest.net_metrics.mean_forward_return) : "—"} sub="After stated cost assumptions" />
          <Metric label="Net win rate" value={backtest.net_metrics ? formatPercent(backtest.net_metrics.win_rate) : "—"} sub="Trade-level observations" />
        </div>
        <div className="research-heading"><div><h3>Trade journal</h3><p className="muted">Latest 10 trades · timestamps are broker candle times</p></div>
          <button className="secondary" onClick={exportBacktestCsv} disabled={!backtest.trades.length}>Export journal CSV</button>
        </div>
        <div className="table-wrap"><table><thead><tr><th>Signal time</th><th>Entry time</th><th>Exit time</th><th>Direction</th><th>Entry</th><th>Exit</th><th>Gross</th><th>Net</th></tr></thead>
          <tbody>{backtest.trades.slice(-10).reverse().map((trade,index) => <tr key={`${trade.signal_time}-${index}`}>
            <td>{new Date(trade.signal_time * 1000).toLocaleString()}</td><td>{new Date(trade.entry_time * 1000).toLocaleString()}</td>
            <td>{new Date(trade.exit_time * 1000).toLocaleString()}</td><td className={trade.direction.toLowerCase()}>{trade.direction}</td>
            <td>{fmt(trade.entry_price)}</td><td>{fmt(trade.exit_price)}</td>
            <td>{formatPercent(trade.gross_forward_return)}</td><td>{formatPercent(trade.net_forward_return)}</td>
          </tr>)}
          {!backtest.trades.length && <tr><td colSpan={8} className="empty">No trades were generated in the test window.</td></tr>}</tbody></table></div>
        <p className="research-disclaimer">{backtest.interpretation}</p>
      </div>}
    </section>

    <section id="diagnostics" className="lower-grid">
      <article className="panel"><h2>Safety contract</h2><ul className="checks"><li>DEMO account verified before scanning</li><li>M1 closed candles only (forming candle excluded)</li><li>All visible Market Watch symbols discovered dynamically</li><li>$100 virtual allocation kept separate from broker balance</li><li>Order entry requires explicit DEMO arming</li><li>Manual close targets KVR magic-number positions only</li><li>Stop pauses entries while configured protection remains active</li><li>Execution events are recorded in the downloadable journal</li></ul></article>
      <article className="panel"><h2>Scanner diagnostics</h2><p className="muted">Individual symbol failures do not stop the full scan.</p>
        {data.errors.length ? <div className="error-list">{data.errors.slice(0,8).map(err => <div key={err.symbol}><b>{err.symbol}</b><span>{err.error}</span></div>)}</div> : <div className="healthy">No symbol-level errors reported.</div>}
      </article>
    </section>
    <footer>DEMO only. START requires explicit local arming. STOP pauses new entries; CLOSE closes KVR-owned positions only.</footer>
  </main>;
}
function Metric({label,value,sub,featured=false,tone}:{label:string;value:string;sub:string;featured?:boolean;tone?:"positive"|"negative"}) {
  const className = ["metric", featured ? "realized-total" : "", tone ?? ""].filter(Boolean).join(" ");
  return <article className={className}><p>{label}</p><strong>{value}</strong><small>{sub}</small></article>;
}
