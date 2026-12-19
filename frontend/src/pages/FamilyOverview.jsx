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
import { Bell, Lock, Users } from "lucide-react";
import { api } from "../api/client";
import { Amount, MASKED_AMOUNT, Percent as PercentValue, PrivacyEyeButton } from "../components/Amount";
import { DashboardSkeleton } from "../components/Skeleton";
import { usePrivacy } from "../context/PrivacyContext";
import { parseProfileAvatar, useProfiles } from "../context/ProfileContext";
import {
  ASSET_TYPE_MAP,
  formatDate,
  formatINR,
  pnlClass,
} from "../utils/format";

export default function FamilyOverview() {
  const { selectProfile } = useProfiles();
  const { amountsVisible } = usePrivacy();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const loadOverview = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.getFamilyOverview();
      setData(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadOverview();
  }, []);

  if (loading) return <DashboardSkeleton />;
  if (error) return <div className="alert-banner alert-error">{error}</div>;
  if (!data) return null;

  const { summary, allocation, members, member_breakdown, alerts } = data;

  return (
    <div className="page-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title" style={{ display: "flex", alignItems: "center", gap: "0.55rem" }}>
            <Users size={24} style={{ color: "var(--highlight)" }} />
            Family Overview
          </h1>
          <p className="page-subtitle">
            Combined read-only portfolio across unlocked family profiles
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
          <PrivacyEyeButton />
          <Link to="/profiles" className="btn btn-secondary">
            Manage Profiles
          </Link>
        </div>
      </div>

      {/* Combined KPIs */}
      <div className="kpi-grid">
        <div className="card">
          <div className="kpi-label">Family Invested</div>
          <div className="kpi-value tabular-nums"><Amount value={summary.total_invested} /></div>
        </div>
        <div className="card">
          <div className="kpi-label">Family Current Value</div>
          <div className="kpi-value tabular-nums"><Amount value={summary.current_value} /></div>
        </div>
        <div className="card">
          <div className="kpi-label">Family P&amp;L</div>
          <div className={`kpi-value tabular-nums ${pnlClass(summary.total_pnl)}`}>
            <Amount value={summary.total_pnl} signed />
          </div>
          <div className="kpi-sub">
            <span className={`badge ${summary.return_pct >= 0 ? "badge-gain" : "badge-loss"}`}>
              <PercentValue value={summary.return_pct} trend />
            </span>
          </div>
        </div>
        <div className="card">
          <div className="kpi-label">Family XIRR</div>
          <div className={`kpi-value tabular-nums ${summary.xirr !== null ? pnlClass(summary.xirr) : "text-muted"}`}>
            {summary.xirr !== null ? <PercentValue value={summary.xirr} signed /> : "—"}
          </div>
        </div>
      </div>

      {/* Charts: Asset Allocation & Member Breakdown */}
      <div className="grid-2" style={{ marginBottom: "1.5rem" }}>
        <div className="card">
          <div className="card-title">Family Asset Allocation</div>
          {allocation.length === 0 ? (
            <p className="text-muted">No holdings yet.</p>
          ) : (
            <div style={{ width: "100%", height: 240 }}>
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={allocation} dataKey="current_value" nameKey="label" innerRadius={55} outerRadius={88} paddingAngle={3}>
                    {allocation.map((entry) => (
                      <Cell key={entry.asset_type} fill={ASSET_TYPE_MAP[entry.asset_type]?.color || "#64748B"} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(val) => (amountsVisible ? formatINR(val) : MASKED_AMOUNT)} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">Breakdown by Member</div>
          {member_breakdown.length === 0 ? (
            <p className="text-muted">Unlock at least one profile to view breakdown.</p>
          ) : (
            <div style={{ width: "100%", height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={member_breakdown}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.16)" />
                  <XAxis dataKey="name" />
                  <YAxis tickFormatter={(v) => (amountsVisible ? `₹${Math.round(v / 1000)}k` : "₹ •••")} />
                  <Tooltip formatter={(val) => (amountsVisible ? formatINR(val) : MASKED_AMOUNT)} />
                  <Bar dataKey="current_value" fill="#10b981" radius={[8, 8, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>

      {/* Per-Member Summary Table */}
      <div className="card" style={{ padding: 0, marginBottom: "1.5rem", overflow: "hidden" }}>
        <div style={{ padding: "1rem 1.25rem", borderBottom: "1px solid var(--border)", fontWeight: 700 }}>
          Per-Member Summary
        </div>
        <div className="table-wrap">
          <table className="table-row-hover responsive-table">
            <thead>
              <tr>
                <th>Member</th>
                <th>Relationship</th>
                <th className="text-right">Invested</th>
                <th className="text-right">Current Value</th>
                <th className="text-right">P&amp;L</th>
                <th className="text-right">XIRR</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => {
                const av = parseProfileAvatar(m.avatar);
                return (
                  <tr
                    key={m.id}
                    onClick={() => {
                      if (!m.is_locked) selectProfile(m);
                    }}
                    style={{ cursor: m.is_locked ? "default" : "pointer" }}
                  >
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: "0.55rem", fontWeight: 600 }}>
                        <span>{av.emoji}</span>
                        <span>{m.name}</span>
                      </div>
                    </td>
                    <td>{m.relationship}</td>
                    <td className="text-right tabular-nums">
                      {m.is_locked ? "—" : <Amount value={m.total_invested} />}
                    </td>
                    <td className="text-right tabular-nums" style={{ fontWeight: 700 }}>
                      {m.is_locked ? "—" : <Amount value={m.current_value} />}
                    </td>
                    <td className={`text-right tabular-nums ${m.is_locked ? "text-muted" : pnlClass(m.total_pnl)}`}>
                      {m.is_locked ? "—" : <Amount value={m.total_pnl} signed />}
                    </td>
                    <td className="text-right tabular-nums">
                      {m.is_locked || m.xirr === null ? "—" : <PercentValue value={m.xirr} signed />}
                    </td>
                    <td>
                      {m.is_locked ? (
                        <Link to="/profiles" className="badge badge-warn">
                          <Lock size={11} /> Locked
                        </Link>
                      ) : (
                        <span className="badge badge-gain">Unlocked</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Upcoming Maturities & Premiums Across Family */}
      {(alerts.upcoming_maturities.length > 0 || alerts.upcoming_premiums.length > 0) && (
        <div className="card">
          <div className="card-title">
            <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <Bell size={16} style={{ color: "var(--warn)" }} />
              Upcoming Family Maturities &amp; Premiums
            </span>
          </div>
          <div style={{ display: "grid", gap: "0.5rem", fontSize: "0.9rem" }}>
            {alerts.upcoming_maturities.map((mat) => (
              <div key={`mat-${mat.investment_id}`} style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap" }}>
                <span><strong>{mat.name}</strong> matures on {formatDate(mat.maturity_date)}</span>
                <span className="badge badge-warn">{mat.days_remaining}d left</span>
              </div>
            ))}
            {alerts.upcoming_premiums.map((prem) => (
              <div key={`prem-${prem.investment_id}`} style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap" }}>
                <span><strong>{prem.name}</strong> premium due on {formatDate(prem.due_date)}</span>
                <span className="badge badge-warn">{prem.days_until_due}d</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
