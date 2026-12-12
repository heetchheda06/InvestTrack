import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AlertCircle,
  Bell,
  IndianRupee,
  Percent,
  Plus,
  TrendingDown,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { api } from "../api/client";
import AlertsPanel from "../components/AlertsPanel";
import AnimatedNumber from "../components/AnimatedNumber";
import { AssetAvatar } from "../components/AssetBadge";
import InvestmentModal from "../components/InvestmentModal";
import { DashboardSkeleton } from "../components/Skeleton";
import {
  ASSET_TYPE_MAP,
  formatDate,
  formatINR,
  formatSignedINR,
  formatSignedPct,
  formatTrendPct,
  pnlClass,
} from "../utils/format";

function ChartTooltip({ active, payload, label, isCurrency = true }) {
  if (!active || !payload || !payload.length) return null;
  const item = payload[0];
  return (
    <div className="chart-tooltip">
      <div style={{ fontWeight: 700, marginBottom: 2 }}>
        {label || item.name}
      </div>
      <div className="tabular-nums" style={{ color: "var(--primary)", fontWeight: 600 }}>
        {isCurrency ? formatINR(item.value) : item.value}
      </div>
    </div>
  );
}

export default function Dashboard() {
  const [data, setData] = useState(null);
  const [activeAlerts, setActiveAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [showAdd, setShowAdd] = useState(false);

  const loadSummary = async () => {
    setLoading(true);
    setError("");
    try {
      const [res, alertsRes] = await Promise.all([
        api.getPortfolioSummary(),
        api.getAlerts(),
      ]);
      setData(res);
      setActiveAlerts(alertsRes.alerts || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSummary();
    const handler = () => loadSummary();
    window.addEventListener("investtrack:alerts-updated", handler);
    return () => window.removeEventListener("investtrack:alerts-updated", handler);
  }, []);

  if (loading) {
    return <DashboardSkeleton />;
  }

  if (error) {
    return <div className="alert-banner alert-error">{error}</div>;
  }

  const { summary, allocation, top_gainers, top_losers, monthly_invested, alerts } =
    data;

  if (summary.investment_count === 0) {
    return (
      <div className="page-enter">
        <div className="page-header">
          <div>
            <h1 className="page-title">Dashboard</h1>
            <p className="page-subtitle">Your personal wealth overview in INR</p>
          </div>
        </div>
        <div className="empty-state">
          <div className="empty-state-icon">
            <Wallet size={24} />
          </div>
          <h3>No investments tracked yet</h3>
          <p>
            Add your first stock, mutual fund, FD, gold, or LIC policy to start
            tracking returns and XIRR.
          </p>
          <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
            <Plus size={16} /> Add Your First Investment
          </button>
        </div>
        <InvestmentModal
          open={showAdd}
          onClose={() => setShowAdd(false)}
          onSaved={() => {
            setShowAdd(false);
            loadSummary();
          }}
        />
      </div>
    );
  }

  return (
    <div className="page-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Portfolio Dashboard</h1>
          <p className="page-subtitle">
            Tracking {summary.investment_count} active investment
            {summary.investment_count === 1 ? "" : "s"}
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
          <Plus size={16} /> Add Investment
        </button>
      </div>

      {/* Alerts Panel */}
      <div className="card" style={{ marginBottom: "1.5rem" }}>
        <div className="card-title">
          <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <Bell size={17} style={{ color: "var(--primary)" }} />
            Alerts
            {activeAlerts.length > 0 && (
              <span className="badge badge-warn">{activeAlerts.length}</span>
            )}
          </span>
        </div>
        <AlertsPanel
          alerts={activeAlerts}
          onRefresh={() => {
            loadSummary();
            window.dispatchEvent(new Event("investtrack:alerts-updated"));
          }}
        />
      </div>

      {/* Summary KPIs */}
      <div className="kpi-grid">
        <div className="card card-interactive kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label">Total Invested</span>
            <span className="kpi-icon-chip">
              <IndianRupee size={16} />
            </span>
          </div>
          <div className="kpi-value">
            <AnimatedNumber value={summary.total_invested} formatter={formatINR} />
          </div>
          <div className="kpi-sub">
            Returned: <span className="tabular-nums">{formatINR(summary.total_returned)}</span>
          </div>
        </div>

        <div className="card card-interactive kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label">Current Value</span>
            <span className="kpi-icon-chip">
              <Wallet size={16} />
            </span>
          </div>
          <div className="kpi-value">
            <AnimatedNumber value={summary.current_value} formatter={formatINR} />
          </div>
          <div className="kpi-sub">Across all asset classes</div>
        </div>

        <div className="card card-interactive kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label">Total P&amp;L</span>
            <span
              className="kpi-icon-chip"
              style={{
                background:
                  summary.total_pnl >= 0 ? "var(--gain-soft)" : "var(--loss-soft)",
                color: summary.total_pnl >= 0 ? "var(--gain)" : "var(--loss)",
              }}
            >
              {summary.total_pnl >= 0 ? (
                <TrendingUp size={16} />
              ) : (
                <TrendingDown size={16} />
              )}
            </span>
          </div>
          <div className={`kpi-value ${pnlClass(summary.total_pnl)}`}>
            <AnimatedNumber value={summary.total_pnl} formatter={formatSignedINR} />
          </div>
          <div className="kpi-sub">
            <span
              className={`badge ${
                summary.return_pct >= 0 ? "badge-gain" : "badge-loss"
              }`}
            >
              {formatTrendPct(summary.return_pct)}
            </span>
            <span>overall return</span>
          </div>
        </div>

        <div className="card card-interactive kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label">Portfolio XIRR</span>
            <span className="kpi-icon-chip">
              <Percent size={16} />
            </span>
          </div>
          <div
            className={`kpi-value ${
              summary.xirr !== null ? pnlClass(summary.xirr) : "text-muted"
            }`}
          >
            {summary.xirr !== null ? (
              <AnimatedNumber value={summary.xirr} formatter={formatSignedPct} />
            ) : (
              "—"
            )}
          </div>
          <div className="kpi-sub">
            {summary.xirr !== null
              ? "Annualized return (p.a.)"
              : "Shown after 30+ days"}
          </div>
        </div>
      </div>

      {/* Charts */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">Asset Allocation</div>
          {allocation.length === 0 ? (
            <p className="text-muted">No allocation data yet.</p>
          ) : (
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "1.25rem" }}>
              <div style={{ position: "relative", width: 228, height: 228, flexShrink: 0 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={allocation}
                      dataKey="current_value"
                      nameKey="label"
                      innerRadius={68}
                      outerRadius={96}
                      paddingAngle={4}
                      cornerRadius={6}
                      stroke="none"
                    >
                      {allocation.map((entry) => (
                        <Cell
                          key={entry.asset_type}
                          fill={ASSET_TYPE_MAP[entry.asset_type]?.color || "#64748b"}
                        />
                      ))}
                    </Pie>
                    <Tooltip content={<ChartTooltip />} />
                  </PieChart>
                </ResponsiveContainer>
                <div
                  style={{
                    position: "absolute",
                    inset: 0,
                    display: "flex",
                    flexDirection: "column",
                    alignItems: "center",
                    justifyContent: "center",
                    pointerEvents: "none",
                  }}
                >
                  <span className="kpi-label" style={{ fontSize: "0.65rem" }}>
                    Total
                  </span>
                  <span
                    className="tabular-nums"
                    style={{ fontWeight: 800, fontSize: "0.95rem" }}
                  >
                    {formatINR(summary.current_value, { compact: true })}
                  </span>
                </div>
              </div>
              <div className="list-stack" style={{ flex: 1, minWidth: 190 }}>
                {allocation.map((item) => (
                  <div
                    key={item.asset_type}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      fontSize: "0.86rem",
                    }}
                  >
                    <span style={{ display: "flex", alignItems: "center", gap: "0.55rem" }}>
                      <span
                        style={{
                          width: 10,
                          height: 10,
                          borderRadius: 999,
                          background:
                            ASSET_TYPE_MAP[item.asset_type]?.color || "#64748b",
                        }}
                      />
                      {item.label}
                    </span>
                    <span className="tabular-nums" style={{ fontWeight: 600 }}>
                      {item.percentage}% ({formatINR(item.current_value, { compact: true })})
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Monthly Investments</div>
          {monthly_invested.length === 0 ? (
            <p className="text-muted">No outflow transactions recorded yet.</p>
          ) : (
            <div style={{ width: "100%", height: 235 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={monthly_invested.slice(-12)}>
                  <defs>
                    <linearGradient id="investBarGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#6366F1" stopOpacity={1} />
                      <stop offset="100%" stopColor="#8B5CF6" stopOpacity={0.75} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid
                    vertical={false}
                    strokeDasharray="3 3"
                    stroke="var(--border)"
                  />
                  <XAxis
                    dataKey="month"
                    tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fontSize: 11, fill: "var(--text-muted)" }}
                    axisLine={false}
                    tickLine={false}
                    tickFormatter={(v) => `₹${Math.round(v / 1000)}k`}
                  />
                  <Tooltip content={<ChartTooltip />} />
                  <Bar
                    dataKey="amount"
                    fill="url(#investBarGrad)"
                    radius={[8, 8, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>

      {/* Gainers & Losers */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Top Gainers</span>
            <TrendingUp size={16} className="text-gain" />
          </div>
          {top_gainers.length === 0 ? (
            <p className="text-muted" style={{ fontSize: "0.88rem" }}>
              No gainers yet.
            </p>
          ) : (
            <div className="list-stack">
              {top_gainers.map((item) => (
                <Link
                  key={item.id}
                  to={`/investments/${item.id}`}
                  className="list-item"
                >
                  <div className="inv-cell">
                    <AssetAvatar assetType={item.asset_type} size={16} />
                    <div>
                      <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>
                        {item.name}
                      </div>
                      <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                        {ASSET_TYPE_MAP[item.asset_type]?.label || item.asset_type}
                      </div>
                    </div>
                  </div>
                  <div className="text-right tabular-nums">
                    <div className="text-gain" style={{ fontWeight: 700 }}>
                      {formatSignedINR(item.total_pnl)}
                    </div>
                    <span className="badge badge-gain">
                      {formatTrendPct(item.return_pct)}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>Top Losers</span>
            <TrendingDown size={16} className="text-loss" />
          </div>
          {top_losers.length === 0 ? (
            <p className="text-muted" style={{ fontSize: "0.88rem" }}>
              No losing positions right now.
            </p>
          ) : (
            <div className="list-stack">
              {top_losers.map((item) => (
                <Link
                  key={item.id}
                  to={`/investments/${item.id}`}
                  className="list-item"
                >
                  <div className="inv-cell">
                    <AssetAvatar assetType={item.asset_type} size={16} />
                    <div>
                      <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>
                        {item.name}
                      </div>
                      <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                        {ASSET_TYPE_MAP[item.asset_type]?.label || item.asset_type}
                      </div>
                    </div>
                  </div>
                  <div className="text-right tabular-nums">
                    <div className="text-loss" style={{ fontWeight: 700 }}>
                      {formatSignedINR(item.total_pnl)}
                    </div>
                    <span className="badge badge-loss">
                      {formatTrendPct(item.return_pct)}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Upcoming Maturities & Premiums */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            <span>Upcoming Maturities (Next 90 Days)</span>
            <Bell size={16} className="text-muted" />
          </div>
          {alerts.upcoming_maturities.length === 0 ? (
            <p className="text-muted" style={{ fontSize: "0.88rem" }}>
              No FD or LIC maturities in the next 90 days.
            </p>
          ) : (
            <div className="list-stack">
              {alerts.upcoming_maturities.map((m) => (
                <Link
                  key={m.investment_id}
                  to={`/investments/${m.investment_id}`}
                  className="list-item"
                >
                  <div className="inv-cell">
                    <AssetAvatar assetType={m.asset_type} size={16} />
                    <div>
                      <div style={{ fontWeight: 600 }}>{m.name}</div>
                      <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                        Matures {formatDate(m.maturity_date)}
                      </div>
                    </div>
                  </div>
                  <div className="text-right tabular-nums">
                    <span className="badge badge-warn">
                      In {m.days_remaining} day{m.days_remaining === 1 ? "" : "s"}
                    </span>
                    <div style={{ fontSize: "0.82rem", marginTop: 3, fontWeight: 600 }}>
                      {formatINR(m.current_value)}
                    </div>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>LIC Premiums Due</span>
            <AlertCircle size={16} className="text-muted" />
          </div>
          {alerts.upcoming_premiums.length === 0 ? (
            <p className="text-muted" style={{ fontSize: "0.88rem" }}>
              No upcoming or overdue LIC premiums in the next 90 days.
            </p>
          ) : (
            <div className="list-stack">
              {alerts.upcoming_premiums.map((p) => (
                <Link
                  key={p.investment_id}
                  to={`/investments/${p.investment_id}`}
                  className="list-item"
                >
                  <div className="inv-cell">
                    <AssetAvatar assetType="lic" size={16} />
                    <div>
                      <div style={{ fontWeight: 600 }}>{p.name}</div>
                      <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                        Due {formatDate(p.due_date)} ({p.premium_frequency})
                      </div>
                    </div>
                  </div>
                  <div className="text-right tabular-nums">
                    <span
                      className={`badge ${p.is_overdue ? "badge-loss" : "badge-warn"}`}
                    >
                      {p.is_overdue
                        ? `Overdue ${Math.abs(p.days_until_due)}d`
                        : `In ${p.days_until_due}d`}
                    </span>
                    {p.estimated_amount && (
                      <div style={{ fontSize: "0.82rem", marginTop: 3, fontWeight: 600 }}>
                        {formatINR(p.estimated_amount)}
                      </div>
                    )}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      <InvestmentModal
        open={showAdd}
        onClose={() => setShowAdd(false)}
        onSaved={() => {
          setShowAdd(false);
          loadSummary();
        }}
      />
    </div>
  );
}
