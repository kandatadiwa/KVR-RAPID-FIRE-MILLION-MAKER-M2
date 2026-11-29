import { useCallback, useEffect, useMemo, useState } from "react";

type Assessment = {
  symbol: string; eligible: boolean; reason: string; direction: string; regime: string;
  score: number; close: number; atr: number; ema9: number; ema21: number; ema50: number;
  spread: number; spread_atr_fraction: number; bars: number;
  history_quality?: {gap_count:number;max_gap_seconds:number;invalid_ohlc_count:number;duplicate_timestamp_count:number;out_of_order_timestamp_count:number};
};
type Status = {
  connection: string; account_mode: string; execution_mode: string; entry_timeframe: string;
  virtual_capital_usd: number; broker_balance: number | null; server: string | null;
  currency: string | null; universe_count: number; assessed_count: number; eligible_count: number;
  ranked: Assessment[]; errors: {symbol: string; error: string}[]; last_scan: string | null;
  last_error: string | null; scan_interval_seconds: number;
};
const empty: Status = {
  connection: "CONNECTING", account_mode: "DEMO REQUIRED", execution_mode: "READ_ONLY",
  entry_timeframe: "M1", virtual_capital_usd: 100, broker_balance: null, server: null,
  currency: null, universe_count: 0, assessed_count: 0, eligible_count: 0, ranked: [],
  errors: [], last_scan: null, last_error: null, scan_interval_seconds: 20
};
const fmt = (value: number, digits = 5) => Number.isFinite(value) ? value.toFixed(digits) : "—";

export default function App() {
  const [data, setData] = useState<Status>(empty);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [filter, setFilter] = useState("ALL");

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

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3000);
    return () => window.clearInterval(timer);
  }, [refresh]);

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
  return <main className="shell">
    <header className="topbar">
      <div><p className="eyebrow">KANDA DEVOPS · TRADING SYSTEMS</p>
        <h1>KVR RAPID FIRE <span>MILLION MAKER</span></h1>
        <p className="muted">M2 Market Intelligence · Full Market Watch · M1 Entry Analysis</p></div>
      <div className={`status ${connected ? "good" : "bad"}`}><i />{data.connection} · DEMO ONLY</div>
    </header>

    <section className="safety-strip"><b>READ-ONLY MODE</b><span>Order submission disabled</span><span>Modification disabled</span><span>Position closing disabled</span></section>

    <section className="metrics">
      <Metric label="Virtual allocation" value={`$${fmt(data.virtual_capital_usd,2)}`} sub="Strategy ledger · isolated" />
      <Metric label="Broker balance" value={data.broker_balance == null ? "—" : `${fmt(data.broker_balance,2)} ${data.currency ?? ""}`} sub={data.server ?? "Waiting for DEMO connection"} />
      <Metric label="Market Watch" value={String(data.universe_count)} sub={`${data.assessed_count} instruments assessed`} />
      <Metric label="Eligible setups" value={String(data.eligible_count)} sub="Research candidates only" />
    </section>

    <section className="toolbar panel">
      <div><h2>Market Intelligence Scanner</h2><p className="muted">Automatic refresh · {data.scan_interval_seconds}s scan cycle</p></div>
      <div className="actions"><button onClick={() => void runScan()} disabled={loading || !connected}>{loading ? "Scanning…" : "Refresh scan"}</button><button className="secondary" onClick={exportCsv} disabled={!data.ranked.length}>Export CSV</button></div>
    </section>

    {(message || data.last_error) && <div className="notice">{data.last_error ?? message}</div>}
    <section className="panel table-panel">
      <div className="table-head"><div><h2>Ranked opportunities</h2><p className="muted">Sorted by eligibility and transparent 0–100 score</p></div>
        <select value={filter} onChange={e => setFilter(e.target.value)} aria-label="Filter instruments">
          <option value="ALL">All instruments</option><option value="ELIGIBLE">Eligible only</option><option value="BUY">BUY bias</option><option value="SELL">SELL bias</option><option value="NEUTRAL">Neutral</option>
        </select></div>
      <div className="table-wrap"><table><thead><tr><th>#</th><th>Instrument</th><th>Status</th><th>Bias</th><th>Regime</th><th>Score</th><th>Close</th><th>ATR(14)</th><th>Spread/ATR</th><th>Data gaps</th><th>Max gap (s)</th><th>Bad OHLC</th><th>Assessment</th></tr></thead>
        <tbody>{visible.map((row,index) => <tr key={row.symbol}><td>{index+1}</td><td className="symbol">{row.symbol}</td>
          <td><span className={`pill ${row.eligible ? "eligible" : "rejected"}`}>{row.eligible ? "ELIGIBLE" : "FILTERED"}</span></td>
          <td className={row.direction.toLowerCase()}>{row.direction}</td><td>{row.regime}</td><td className="score">{fmt(row.score,1)}</td>
          <td>{fmt(row.close)}</td><td>{fmt(row.atr)}</td><td>{fmt(row.spread_atr_fraction,3)}</td><td>{row.history_quality?.gap_count ?? "—"}</td><td>{row.history_quality?.max_gap_seconds ?? "—"}</td><td>{row.history_quality?.invalid_ohlc_count ?? "—"}</td><td className="reason">{row.reason}</td></tr>)}
          {!visible.length && <tr><td colSpan={13} className="empty">{connected ? "No assessed instruments yet. Waiting for the first scan." : "Waiting for the local MT5 service. Start KVR_START.bat with MetaTrader 5 open and logged into DEMO."}</td></tr>}
        </tbody></table></div>
      <div className="table-foot"><span>{visible.length} displayed · {data.errors.length} symbol errors</span><span>Last scan: {data.last_scan ? new Date(data.last_scan).toLocaleString() : "Not yet completed"}</span></div>
    </section>

    <section className="lower-grid">
      <article className="panel"><h2>Safety contract</h2><ul className="checks"><li>DEMO account verified before scanning</li><li>M1 closed candles only (forming candle excluded)</li><li>All visible Market Watch symbols discovered dynamically</li><li>$100 virtual allocation kept separate from broker balance</li><li>No order, modify, or close methods exposed by adapter</li></ul></article>
      <article className="panel"><h2>Scanner diagnostics</h2><p className="muted">Individual symbol failures do not stop the full scan.</p>
        {data.errors.length ? <div className="error-list">{data.errors.slice(0,8).map(err => <div key={err.symbol}><b>{err.symbol}</b><span>{err.error}</span></div>)}</div> : <div className="healthy">No symbol-level errors reported.</div>}
      </article>
    </section>
    <footer>Research first. Validate every edge. Execution remains disabled by design.</footer>
  </main>;
}
function Metric({label,value,sub}:{label:string;value:string;sub:string}) {
  return <article className="metric"><p>{label}</p><strong>{value}</strong><small>{sub}</small></article>;
}
