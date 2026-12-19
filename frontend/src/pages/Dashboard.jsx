import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import {
  Area,
  AreaChart,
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
import { api, getCachedSnapshot } from "../api/client";
import AlertsPanel from "../components/AlertsPanel";
import { Amount, FloatingPrivacyEyeButton, Percent as PercentValue, PrivacyEyeButton } from "../components/Amount";
import AnimatedNumber from "../components/AnimatedNumber";
import { AssetAvatar } from "../components/AssetBadge";
import ErrorBoundary from "../components/ErrorBoundary";
import InvestmentModal from "../components/InvestmentModal";
import { DashboardSkeleton } from "../components/Skeleton";
import TiltCard from "../components/TiltCard";
import { usePrivacy } from "../context/PrivacyContext";
import { useScene } from "../context/SceneContext";
import {
  ASSET_TYPE_MAP,
  formatDate,
  formatINR,
  formatSignedINR,
  formatSignedPct,
  pnlClass,
} from "../utils/format";

const PortfolioHero3D = lazy(() => import("../three/PortfolioHero3D"));

function LazyPortfolio3DSection({ summary, allocation, gainers, losers }) {
  const hostRef = useRef(null);
  const [enteredView, setEnteredView] = useState(false);

  useEffect(() => {
    if (enteredView) return;
    if (typeof IntersectionObserver === "undefined") {
      setEnteredView(true);
      return;
    }
    const el = hostRef.current;
    if (!el) return;
    const obs = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setEnteredView(true);
          obs.disconnect();
        }
      },
      { rootMargin: "120px" }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, [enteredView]);

  const placeholder = (
    <div className="card hero-3d-card" style={{ padding: 0, overflow: "hidden" }}>
      <div className="hero-3d-header">
        <div>
          <span className="kpi-label">Your portfolio in 3D</span>
          <p className="text-muted" style={{ fontSize: "0.8rem" }}>
            Drag to spin • Hover over a planet for details • Tap a planet to filter
          </p>
        </div>
      </div>
      <div className="skeleton hero-3d-stage" style={{ borderRadius: 0 }} />
    </div>
  );

  return (
    <section
      ref={hostRef}
      aria-label="Your portfolio in 3D"
      style={{ marginTop: "1.5rem", marginBottom: "1.5rem" }}
    >
      {enteredView ? (
        <ErrorBoundary fallback={null}>
          <Suspense fallback={placeholder}>
            <PortfolioHero3D
              summary={summary}
              allocation={allocation}
              gainers={top_gainers_or_empty(gainers)}
              losers={top_gainers_or_empty(losers)}
            />
          </Suspense>
        </ErrorBoundary>
      ) : (
        placeholder
      )}
    </section>
  );
}

function top_gainers_or_empty(arr) {
  return Array.isArray(arr) ? arr : [];
}

gsap.registerPlugin(ScrollTrigger);

function ChartTooltip({ active, payload, label, isCurrency = true }) {
  if (!active || !payload || !payload.length) return null;
  const item = payload[0];
  return (
    <div className="chart-tooltip">
      <div style={{ fontWeight: 700, marginBottom: 2 }}>
        {label || item.name}
      </div>
      <div className="tabular-nums" style={{ color: "var(--highlight)", fontWeight: 700 }}>
        {isCurrency ? <Amount value={item.value} /> : item.value}
      </div>
    </div>
  );
}

export default function Dashboard() {
  const { effectsDisabled, celebrate } = useScene();
  const { amountsVisible } = usePrivacy();
  const initialDash = getCachedSnapshot("/dashboard?premium_scope=profile");
  const [data, setData] = useState(initialDash);
  const [activeAlerts, setActiveAlerts] = useState(initialDash?.active_alerts?.alerts || []);
  const [loading, setLoading] = useState(!initialDash);
  const [error, setError] = useState("");
  const [showAdd, setShowAdd] = useState(false);
  const [premScope, setPremScope] = useState("profile");
  const [premCalendar, setPremCalendar] = useState(initialDash?.premium_calendar || null);
  const rootRef = useRef(null);
  const summaryHeaderRef = useRef(null);

  const loadSummary = async (scopeOverride = premScope) => {
    const cached = getCachedSnapshot(`/dashboard?premium_scope=${encodeURIComponent(scopeOverride)}`);
    if (!cached && !data) setLoading(true);
    setError("");
    try {
      const res = await api.getDashboard(scopeOverride);
      setData(res);
      setActiveAlerts(res?.active_alerts?.alerts || []);
      if (res?.premium_calendar) setPremCalendar(res.premium_calendar);

      if (
        res?.summary?.current_value >= 1_000_000 &&
        !sessionStorage.getItem("investtrack_milestone_10l")
      ) {
        sessionStorage.setItem("investtrack_milestone_10l", "1");
        celebrate("milestone");
      }
    } catch (err) {
      if (!data) setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSummary();
    const idleTimer = setTimeout(() => {
      api.prefetchInvestments();
    }, 1200);
    const handler = () => loadSummary();
    window.addEventListener("investtrack:alerts-updated", handler);
    return () => {
      clearTimeout(idleTimer);
      window.removeEventListener("investtrack:alerts-updated", handler);
    };
  }, []);

  useEffect(() => {
    if (loading || effectsDisabled || !rootRef.current) return;
    const ctx = gsap.context(() => {
      gsap.from(".gsap-reveal", {
        opacity: 0,
        y: 18,
        duration: 0.45,
        stagger: 0.07,
        ease: "power2.out",
        clearProps: "transform,opacity",
        scrollTrigger: {
          trigger: rootRef.current,
          start: "top 85%",
          once: true,
        },
      });
    }, rootRef);
    return () => ctx.revert();
  }, [loading, effectsDisabled]);

  const cumulativeSeries = useMemo(() => {
    const monthly = data?.monthly_invested || [];
    let running = 0;
    return monthly.slice(-12).map((m) => {
      running += m.amount;
      return { month: m.month, cumulative: Math.round(running) };
    });
  }, [data]);

  const handleAckNotice = async (id) => {
    try {
      await api.ackNotice(id);
      setData((prev) =>
        prev
          ? {
              ...prev,
              migration_notices: (prev.migration_notices || []).filter(
                (n) => n.id !== id
              ),
            }
          : prev
      );
    } catch {
      // ignore
    }
  };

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
            Add your first stock, mutual fund, FD, or LIC policy to start
            tracking returns and XIRR.
          </p>
          <button className="btn btn-primary" onClick={() => setShowAdd(true)}>
            <Plus size={16} /> Add Your First Investment
          </button>
        </div>
        {/* 12-Month Premium Calendar */}
      {premCalendar && premCalendar.policy_count > 0 && (
        <div className="card gsap-reveal" style={{ marginBottom: "1.5rem" }}>
          <div className="card-title" style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: "0.75rem" }}>
            <span>
              Premium Calendar · Yearly: <Amount value={premCalendar.yearly_total} />
            </span>
            <div className="segmented-control" role="radiogroup" aria-label="Premium calendar scope">
              <button
                type="button"
                className={`segmented-btn ${premScope === "profile" ? "active" : ""}`}
                onClick={() => {
                  setPremScope("profile");
                  api.getPremiumCalendar("profile").then(setPremCalendar).catch(() => {});
                }}
              >
                Active member
              </button>
              <button
                type="button"
                className={`segmented-btn ${premScope === "family" ? "active" : ""}`}
                onClick={() => {
                  setPremScope("family");
                  api.getPremiumCalendar("family").then(setPremCalendar).catch(() => {});
                }}
              >
                Whole family
              </button>
            </div>
          </div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(92px, 1fr))",
              gap: "0.6rem",
            }}
          >
            {premCalendar.months.map((m) => (
              <div
                key={m.month}
                style={{
                  padding: "0.6rem 0.65rem",
                  borderRadius: "var(--radius-sm)",
                  background: m.total > 0 ? "var(--surface-2)" : "transparent",
                  border: m.total > 0 ? "1px solid var(--border)" : "1px dashed var(--border)",
                  textAlign: "center",
                }}
              >
                <div className="text-muted" style={{ fontSize: "0.75rem", fontWeight: 700 }}>
                  {m.label}
                </div>
                <div className="tabular-nums" style={{ fontWeight: 700, fontSize: "0.88rem", marginTop: 4 }}>
                  {m.total > 0 ? <Amount value={m.total} /> : "—"}
                </div>
                {m.policies.length > 0 && (
                  <div className="text-muted" style={{ fontSize: "0.7rem", marginTop: 2 }}>
                    {m.policies.length} {m.policies.length === 1 ? "policy" : "policies"}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <LazyPortfolio3DSection
        summary={summary}
        allocation={allocation}
        gainers={top_gainers}
        losers={top_losers}
      />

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
    <div ref={rootRef} className="page-enter">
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

      {/* One-time Migration Notice */}
      {data.migration_notices?.length > 0 &&
        data.migration_notices.map((notice) => (
          <div
            key={notice.id}
            className="alert-banner"
            style={{
              marginBottom: "1rem",
              background: "var(--warn-soft)",
              borderColor: "rgba(251, 191, 36, 0.35)",
              color: "var(--text)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "1rem",
              flexWrap: "wrap",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "0.6rem" }}>
              <AlertCircle size={18} style={{ color: "var(--warn)", flexShrink: 0 }} />
              <div>
                <strong>{notice.title}:</strong> {notice.message}
              </div>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => handleAckNotice(notice.id)}
            >
              Got it
            </button>
          </div>
        ))}

      {/* Alerts Panel */}
      <div className="card glow-panel" style={{ marginBottom: "1.5rem" }}>
        <div className="card-title">
          <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <Bell size={17} style={{ color: "var(--highlight)" }} />
            Coming up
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

      {/* Summary KPIs with Group Header & Tilt-on-Hover */}
      <div
        ref={summaryHeaderRef}
        style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap", marginBottom: "0.65rem" }}
      >
        <span className="kpi-label" style={{ margin: 0 }}>Portfolio Summary</span>
        <PrivacyEyeButton />
      </div>
      <FloatingPrivacyEyeButton targetRef={summaryHeaderRef} />
      <div className="kpi-grid">
        <TiltCard className="kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label">Total Invested</span>
            <span className="kpi-icon-chip">
              <IndianRupee size={16} />
            </span>
          </div>
          <div className="kpi-value">
            {amountsVisible ? (
              <AnimatedNumber value={summary.total_invested} formatter={formatINR} />
            ) : (
              <Amount value={summary.total_invested} />
            )}
          </div>
          <div className="kpi-sub">
            Returned: <Amount value={summary.total_returned} />
          </div>
        </TiltCard>

        <TiltCard className="kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label">Current Value</span>
            <span className="kpi-icon-chip">
              <Wallet size={16} />
            </span>
          </div>
          <div className="kpi-value">
            {amountsVisible ? (
              <AnimatedNumber value={summary.current_value} formatter={formatINR} />
            ) : (
              <Amount value={summary.current_value} />
            )}
          </div>
          <div className="kpi-sub">Across all asset classes</div>
        </TiltCard>

        <TiltCard className="kpi-card">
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
            {amountsVisible ? (
              <AnimatedNumber value={summary.total_pnl} formatter={formatSignedINR} />
            ) : (
              <Amount value={summary.total_pnl} signed />
            )}
          </div>
          <div className="kpi-sub">
            <span
              className={`badge ${
                summary.return_pct >= 0 ? "badge-gain" : "badge-loss"
              }`}
            >
              <PercentValue value={summary.return_pct} trend />
            </span>
            <span>overall return</span>
          </div>
        </TiltCard>

        <TiltCard className="kpi-card">
          <div className="kpi-card-head">
            <span className="kpi-label" title="Your yearly return, adjusted for when you invested">Portfolio XIRR</span>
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
              <PercentValue value={summary.xirr} signed />
            ) : (
              "—"
            )}
          </div>
          <div className="kpi-sub">
            {summary.xirr !== null
              ? "Annualized return (p.a.)"
              : "Shown after 30+ days"}
          </div>
        </TiltCard>
      </div>

      {/* Active SIPs Summary Strip */}
      <Link
        to="/investments?type=mutual_fund"
        className="card"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "1rem",
          padding: "0.9rem 1.25rem",
          marginBottom: "1.5rem",
          textDecoration: "none",
          color: "inherit",
          borderLeft: "4px solid var(--asset-mf)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
          <span
            className="badge"
            style={{ background: "rgba(14, 165, 233, 0.14)", color: "#0EA5E9" }}
          >
            Mutual Funds
          </span>
          <span style={{ fontWeight: 700, fontSize: "0.98rem" }}>
            Active SIPs: {summary.active_sips_count ?? 0} ·{" "}
            <Amount value={summary.active_sips_monthly_total ?? 0} />{" "}
            per month
          </span>
        </div>
        <span className="text-muted" style={{ fontSize: "0.85rem" }}>
          Manage SIPs →
        </span>
      </Link>

      {/* Insurance Premiums Summary Strip */}
      {((summary.insurance_premiums_paid ?? 0) > 0 || (summary.insurance_yearly_premium ?? 0) > 0) && (
        <Link
          to="/investments?type=lic"
          className="card"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "1rem",
            padding: "0.9rem 1.25rem",
            marginBottom: "1.5rem",
            textDecoration: "none",
            color: "inherit",
            borderLeft: "4px solid var(--asset-lic, #F97316)",
          }}
        >
          <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", flexWrap: "wrap" }}>
              <span
                className="badge"
                style={{ background: "rgba(249, 115, 22, 0.14)", color: "#F97316" }}
              >
                Insurance
              </span>
              <span style={{ fontWeight: 700, fontSize: "0.98rem" }}>
                Insurance premiums paid:{" "}
                <Amount value={summary.insurance_premiums_paid ?? 0} />
                {" · "}
                Yearly premium:{" "}
                <Amount value={summary.insurance_yearly_premium ?? 0} />
              </span>
            </div>
            <span className="text-muted" style={{ fontSize: "0.78rem" }}>
              {summary.include_insurance_in_invested
                ? "Included in Total Invested (change in Settings)."
                : "Kept separate from investment returns (change in Settings)."}
            </span>
          </div>
          <span className="text-muted" style={{ fontSize: "0.85rem", flexShrink: 0 }}>
            View policies →
          </span>
        </Link>
      )}

      {/* Charts */}
      <div className="grid-2 gsap-reveal">
        <div className="card">
          <div className="card-title">3D Allocation Donut</div>
          {allocation.length === 0 ? (
            <p className="text-muted">No allocation data yet.</p>
          ) : (
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "1.25rem" }}>
              <div className="donut-3d-wrap" style={{ position: "relative", width: 228, height: 228, flexShrink: 0 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={allocation}
                      dataKey="current_value"
                      nameKey="label"
                      innerRadius={66}
                      outerRadius={96}
                      paddingAngle={4}
                      cornerRadius={6}
                      stroke="rgba(255,255,255,0.12)"
                      strokeWidth={1.5}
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
                <div className="donut-center-label">
                  <span className="kpi-label" style={{ fontSize: "0.65rem" }}>
                    Total
                  </span>
                  <span
                    className="tabular-nums"
                    style={{ fontWeight: 800, fontSize: "0.95rem" }}
                  >
                    <Amount value={summary.current_value} compact />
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
                          boxShadow: `0 0 8px ${ASSET_TYPE_MAP[item.asset_type]?.color || "#64748b"}`,
                        }}
                      />
                      {item.label}
                    </span>
                    <span className="tabular-nums" style={{ fontWeight: 600 }}>
                      <PercentValue value={item.percentage} /> (<Amount value={item.current_value} compact />)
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
                      <stop offset="0%" stopColor="#34D399" stopOpacity={0.95} />
                      <stop offset="100%" stopColor="#047857" stopOpacity={0.85} />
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
                    tickFormatter={(v) => (amountsVisible ? `₹${Math.round(v / 1000)}k` : "₹ •••")}
                  />
                  <Tooltip content={<ChartTooltip />} />
                  <Bar
                    dataKey="amount"
                    fill="url(#investBarGrad)"
                    radius={[8, 8, 2, 2]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>

      {/* Cumulative Capital Growth Ribbon */}
      {cumulativeSeries.length > 1 && (
        <div className="card gsap-reveal" style={{ marginBottom: "1.5rem" }}>
          <div className="card-title">Cumulative Capital Deployed</div>
          <div style={{ width: "100%", height: 210 }}>
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={cumulativeSeries}>
                <defs>
                  <linearGradient id="growthRibbonGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#10B981" stopOpacity={0.45} />
                    <stop offset="100%" stopColor="#047857" stopOpacity={0.02} />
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
                <Area
                  type="monotone"
                  dataKey="cumulative"
                  stroke="#22D3EE"
                  strokeWidth={2.5}
                  fill="url(#growthRibbonGrad)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Gainers & Losers */}
      <div className="grid-2 gsap-reveal">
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
                  className="list-item list-item-gain"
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
                      <Amount value={item.total_pnl} signed />
                    </div>
                    <span className="badge badge-gain">
                      <PercentValue value={item.return_pct} trend />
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
                  className="list-item list-item-loss"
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
                      <Amount value={item.total_pnl} signed />
                    </div>
                    <span className="badge badge-loss">
                      <PercentValue value={item.return_pct} trend />
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Upcoming Maturities & Premiums */}
      <div className="grid-2 gsap-reveal">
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
                      <Amount value={m.current_value} />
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
                        <Amount value={p.estimated_amount} />
                      </div>
                    )}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 12-Month Premium Calendar */}
      {premCalendar && premCalendar.policy_count > 0 && (
        <div className="card gsap-reveal" style={{ marginBottom: "1.5rem" }}>
          <div className="card-title" style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: "0.75rem" }}>
            <span>
              Premium Calendar · Yearly: <Amount value={premCalendar.yearly_total} />
            </span>
            <div className="segmented-control" role="radiogroup" aria-label="Premium calendar scope">
              <button
                type="button"
                className={`segmented-btn ${premScope === "profile" ? "active" : ""}`}
                onClick={() => {
                  setPremScope("profile");
                  api.getPremiumCalendar("profile").then(setPremCalendar).catch(() => {});
                }}
              >
                Active member
              </button>
              <button
                type="button"
                className={`segmented-btn ${premScope === "family" ? "active" : ""}`}
                onClick={() => {
                  setPremScope("family");
                  api.getPremiumCalendar("family").then(setPremCalendar).catch(() => {});
                }}
              >
                Whole family
              </button>
            </div>
          </div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(92px, 1fr))",
              gap: "0.6rem",
            }}
          >
            {premCalendar.months.map((m) => (
              <div
                key={m.month}
                style={{
                  padding: "0.6rem 0.65rem",
                  borderRadius: "var(--radius-sm)",
                  background: m.total > 0 ? "var(--surface-2)" : "transparent",
                  border: m.total > 0 ? "1px solid var(--border)" : "1px dashed var(--border)",
                  textAlign: "center",
                }}
              >
                <div className="text-muted" style={{ fontSize: "0.75rem", fontWeight: 700 }}>
                  {m.label}
                </div>
                <div className="tabular-nums" style={{ fontWeight: 700, fontSize: "0.88rem", marginTop: 4 }}>
                  {m.total > 0 ? <Amount value={m.total} /> : "—"}
                </div>
                {m.policies.length > 0 && (
                  <div className="text-muted" style={{ fontSize: "0.7rem", marginTop: 2 }}>
                    {m.policies.length} {m.policies.length === 1 ? "policy" : "policies"}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <LazyPortfolio3DSection
        summary={summary}
        allocation={allocation}
        gainers={top_gainers}
        losers={top_losers}
      />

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
