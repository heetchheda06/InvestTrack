import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, ArrowLeft, Check, Edit2, Pause, Play, Plus, Trash2 } from "lucide-react";
import { api } from "../api/client";
import { Amount, Percent as PercentValue, PrivacyEyeButton } from "../components/Amount";
import { AssetAvatar, AssetTypeBadge } from "../components/AssetBadge";
import ConfirmModal from "../components/ConfirmModal";
import InvestmentModal from "../components/InvestmentModal";
import { DashboardSkeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastContext";
import TransactionModal from "../components/TransactionModal";
import {
  TRANSACTION_TYPE_MAP,
  UNIT_BASED_TYPES,
  formatDate,
  formatTenureShort,
  getInvestmentTenureParts,
  pnlClass,
} from "../utils/format";

export default function InvestmentDetail() {
  const { id } = useParams();
  const { showToast } = useToast();
  const [inv, setInv] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [quickVal, setQuickVal] = useState("");
  const [quickSaving, setQuickSaving] = useState(false);
  const [quickMsg, setQuickMsg] = useState("");

  const [editOpen, setEditOpen] = useState(false);
  const [txModalOpen, setTxModalOpen] = useState(false);
  const [editingTx, setEditingTx] = useState(null);
  const [deletingTx, setDeletingTx] = useState(null);
  const [deleteLoading, setDeleteLoading] = useState(false);
  const [paidUpToInput, setPaidUpToInput] = useState("");
  const [manualTotalInput, setManualTotalInput] = useState("");
  const [editingPremDate, setEditingPremDate] = useState(null);
  const [editingPremAmt, setEditingPremAmt] = useState("");
  const [premSaving, setPremSaving] = useState(false);

  const loadDetail = async () => {
    setLoading(true);
    setError("");
    try {
      const data = await api.getInvestment(id);
      setInv(data);
      const isUnit = UNIT_BASED_TYPES.has(data.asset_type);
      setQuickVal(
        isUnit ? data.current_price ?? "" : data.current_value ?? ""
      );
      setPaidUpToInput(data.premium_paid_up_to || "");
      setManualTotalInput(
        data.premium_manual_total !== null && data.premium_manual_total !== undefined
          ? String(data.premium_manual_total)
          : ""
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDetail();
  }, [id]);

  const handleQuickUpdate = async (e) => {
    e.preventDefault();
    setQuickMsg("");
    if (quickVal === "" || Number(quickVal) < 0) {
      setError("Enter a valid non-negative number.");
      return;
    }
    setQuickSaving(true);
    setError("");
    try {
      const isUnit = UNIT_BASED_TYPES.has(inv.asset_type);
      await api.quickUpdateValue(
        inv.id,
        isUnit
          ? { current_price: Number(quickVal) }
          : { current_value: Number(quickVal) }
      );
      setQuickMsg("Updated!");
      showToast("Value updated.");
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
      await loadDetail();
    } catch (err) {
      setError(err.message);
    } finally {
      setQuickSaving(false);
    }
  };

  const handleToggleSip = async () => {
    if (!inv) return;
    const nextStatus = inv.sip_status === "active" ? "stopped" : "active";
    try {
      await api.updateSipStatus(inv.id, { sip_status: nextStatus });
      showToast(nextStatus === "stopped" ? "SIP paused / stopped." : "SIP resumed.");
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
      loadDetail();
    } catch (err) {
      setError(err.message);
    }
  };

  const confirmDeleteTx = async () => {
    if (!deletingTx) return;
    setDeleteLoading(true);
    try {
      await api.deleteTransaction(deletingTx.id);
      setDeletingTx(null);
      showToast("Transaction deleted.");
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
      loadDetail();
    } catch (err) {
      setError(err.message);
      setDeletingTx(null);
    } finally {
      setDeleteLoading(false);
    }
  };

  if (loading) return <DashboardSkeleton />;
  if (error && !inv) return <div className="alert-banner alert-error">{error}</div>;
  if (!inv) return null;

  const isUnit = UNIT_BASED_TYPES.has(inv.asset_type);
  const m = inv.metrics;

  return (
    <div className="page-enter">
      <div style={{ marginBottom: "0.75rem" }}>
        <Link to="/investments" className="btn btn-ghost btn-sm">
          <ArrowLeft size={15} /> Back to Investments
        </Link>
      </div>

      <div className="page-header">
        <div className="inv-cell" style={{ gap: "1rem" }}>
          <AssetAvatar assetType={inv.asset_type} size={22} />
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
              <h1 className="page-title">{inv.name}</h1>
              <AssetTypeBadge assetType={inv.asset_type} />
              <span
                className={`badge ${
                  inv.status === "closed"
                    ? "badge-neutral"
                    : inv.status === "matured"
                    ? "badge-warn"
                    : "badge-gain"
                }`}
                style={{ textTransform: "capitalize" }}
              >
                {inv.status || "active"}
              </span>
              {inv.asset_type === "mutual_fund" && inv.sip_status === "active" && (
                <span className="badge badge-gain">SIP Active</span>
              )}
              {inv.asset_type === "mutual_fund" && inv.sip_status === "stopped" && (
                <span className="badge badge-neutral">SIP Stopped</span>
              )}
            </div>
            <p className="page-subtitle">
              {[inv.symbol, inv.platform].filter(Boolean).join(" • ") || "Personal holding"}
            </p>
          </div>
        </div>

        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
          <PrivacyEyeButton />
          {inv.asset_type === "mutual_fund" && (inv.sip_status === "active" || inv.sip_status === "stopped") && (
            <button className="btn btn-secondary" onClick={handleToggleSip}>
              {inv.sip_status === "active" ? <Pause size={15} /> : <Play size={15} />}
              {inv.sip_status === "active" ? "Pause / Stop SIP" : "Resume SIP"}
            </button>
          )}
          <button className="btn btn-secondary" onClick={() => setEditOpen(true)}>
            <Edit2 size={15} /> Edit Details
          </button>
          <button
            className="btn btn-primary"
            onClick={() => {
              setEditingTx(null);
              setTxModalOpen(true);
            }}
          >
            <Plus size={16} /> Add Transaction
          </button>
        </div>
      </div>

      {error && <div className="alert-banner alert-error">{error}</div>}

      {/* Stats */}
      <div className="kpi-grid">
        <div className="card">
          <div
            className="kpi-label"
            title={
              inv.asset_type === "lic"
                ? "Calculated from your premium schedule. Edit it if your payments were different."
                : undefined
            }
          >
            {inv.asset_type === "lic"
              ? m.premium_is_manual
                ? "Premiums paid (Manually set)"
                : "Premiums paid (estimated)"
              : "Total Invested"}
          </div>
          <div className="kpi-value"><Amount value={m.total_invested} /></div>
          <div className="kpi-sub">
            {inv.asset_type === "lic" ? (
              <>
                {m.premiums_paid_count ?? 0} paid
                {m.last_premium_paid_date ? ` · Last: ${formatDate(m.last_premium_paid_date)}` : ""}
                {m.missing_premium_data ? " · Add start date & frequency to estimate" : ""}
              </>
            ) : (
              <>Returned: <Amount value={m.total_returned} /></>
            )}
          </div>
        </div>

        <div className="card">
          <div className="kpi-label">
            {inv.asset_type === "lic" ? "Policy value now" : "Current Value"}
          </div>
          <div className="kpi-value">
            {m.current_value === null || m.current_value === undefined ? (
              <span className="text-muted">—</span>
            ) : (
              <Amount value={m.current_value} />
            )}
          </div>
          <div className="kpi-sub">
            {isUnit ? (
              <>{m.units_held} units @ avg <Amount value={m.average_buy_price} /></>
            ) : inv.asset_type === "fd" && !inv.start_date && inv.current_value === null ? (
              "Add a start date to see accrued interest"
            ) : inv.asset_type === "lic" && (m.current_value === null || m.current_value === undefined) ? (
              "Insurance is for protection; value stays blank unless you enter one."
            ) : (
              <>Cost basis: <Amount value={m.cost_basis} /></>
            )}
          </div>
        </div>

        <div className="card">
          <div className="kpi-label">Total P&amp;L</div>
          <div className={`kpi-value ${m.total_pnl !== null && m.total_pnl !== undefined ? pnlClass(m.total_pnl) : "text-muted"}`}>
            {m.total_pnl === null || m.total_pnl === undefined ? "—" : <Amount value={m.total_pnl} signed />}
          </div>
          <div className="kpi-sub">
            {m.total_pnl === null || m.total_pnl === undefined ? (
              "Not shown without a policy value"
            ) : (
              <>
                Realised <Amount value={m.realised_pnl} signed /> • Unrealised{" "}
                <Amount value={m.unrealised_pnl} signed />
              </>
            )}
          </div>
        </div>

        <div className="card">
          <div className="kpi-label">Return % / XIRR</div>
          <div className={`kpi-value ${m.return_pct !== null && m.return_pct !== undefined ? pnlClass(m.return_pct) : "text-muted"}`}>
            {m.return_pct === null || m.return_pct === undefined ? "—" : <PercentValue value={m.return_pct} trend />}
          </div>
          <div
            className="kpi-sub"
            title={
              inv.asset_type === "fd" && !inv.start_date && m.xirr === null
                ? "Add a start date to calculate XIRR"
                : undefined
            }
          >
            XIRR:{" "}
            {m.xirr !== null ? (
              <>
                {m.xirr_is_approximate ? "~" : ""}
                <PercentValue value={m.xirr} signed />
              </>
            ) : (
              "—"
            )}
            {m.xirr_is_approximate && (
              <span className="text-muted" style={{ display: "block", fontSize: "0.72rem" }}>
                Approximate (no transaction history)
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Quick Update Price / Value + Details */}
      <div className="grid-2">
        <div className="card">
          <div className="card-title">
            Quick Update {isUnit ? "Current Price" : inv.asset_type === "mutual_fund" ? "Current Amount" : "Current Value"}
          </div>
          <form
            onSubmit={handleQuickUpdate}
            style={{ display: "flex", gap: "0.6rem", alignItems: "center", flexWrap: "wrap" }}
          >
            <input
              className="input"
              type="number"
              step="any"
              min="0"
              style={{ flex: "1 1 180px" }}
              placeholder={isUnit ? "Enter current price (₹)" : "Enter current value (₹)"}
              value={quickVal}
              onChange={(e) => setQuickVal(e.target.value)}
            />
            <button type="submit" className="btn btn-primary" disabled={quickSaving}>
              <Check size={15} /> {quickSaving ? "Updating..." : "Update"}
            </button>
            {quickMsg && (
              <span className="text-gain" style={{ fontSize: "0.85rem", fontWeight: 600 }}>
                {quickMsg}
              </span>
            )}
          </form>
        </div>

        <div className="card">
          <div className="card-title">Asset Details</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.5rem", fontSize: "0.86rem" }}>
            {inv.folio_number && (
              <div>
                <span className="text-muted">Folio No:</span>{" "}
                <strong>{inv.folio_number}</strong>
              </div>
            )}
            {inv.sip_amount !== null && (
              <div>
                <span className="text-muted">SIP Amount:</span>{" "}
                <strong><Amount value={inv.sip_amount} /></strong>
              </div>
            )}
            {inv.sip_status === "active" && m.next_sip_date && (
              <div>
                <span className="text-muted">Next SIP Date:</span>{" "}
                <strong>{formatDate(m.next_sip_date)}</strong>
              </div>
            )}
            {inv.sip_stop_date && (
              <div>
                <span className="text-muted">SIP Stopped:</span>{" "}
                <strong>{formatDate(inv.sip_stop_date)}</strong>
              </div>
            )}
            {inv.fd_number && (
              <div>
                <span className="text-muted">FD No:</span>{" "}
                <strong>{inv.fd_number}</strong>
              </div>
            )}
            {inv.principal_amount !== null && (
              <div>
                <span className="text-muted">Principal:</span>{" "}
                <strong><Amount value={inv.principal_amount} /></strong>
              </div>
            )}
            {(() => {
              const tp = getInvestmentTenureParts(inv);
              const label = formatTenureShort(tp.years, tp.months, tp.days);
              return label !== "—" ? (
                <div>
                  <span className="text-muted">Tenure:</span>{" "}
                  <strong>{label}</strong>
                </div>
              ) : null;
            })()}
            {inv.compounding_frequency && (
              <div>
                <span className="text-muted">Compounding:</span>{" "}
                <strong style={{ textTransform: "capitalize" }}>
                  {inv.compounding_frequency.replace(/_/g, " ")}
                </strong>
              </div>
            )}
            {inv.fd_calc_method && (
              <div>
                <span className="text-muted">Method:</span>{" "}
                <strong style={{ textTransform: "capitalize" }}>
                  {inv.fd_calc_method.replace(/_/g, " ")}
                </strong>
              </div>
            )}
            {m.fd_maturity_amount !== null && (
              <div>
                <span className="text-muted">Maturity Amount:</span>{" "}
                <strong><Amount value={m.fd_maturity_amount} /></strong>{" "}
                {inv.maturity_amount_is_manual && (
                  <span className="badge badge-neutral" style={{ fontSize: "0.68rem" }}>
                    Manually set
                  </span>
                )}
              </div>
            )}
            {m.fd_effective_yield !== null && (
              <div>
                <span className="text-muted">Effective Yield:</span>{" "}
                <strong><PercentValue value={m.fd_effective_yield} /></strong>
              </div>
            )}
            {inv.interest_rate !== null && (
              <div>
                <span className="text-muted">Interest Rate:</span>{" "}
                <strong>{inv.interest_rate}% p.a.</strong>
              </div>
            )}
            {inv.start_date && (
              <div>
                <span className="text-muted">Start Date:</span>{" "}
                <strong>{formatDate(inv.start_date)}</strong>
              </div>
            )}
            {inv.maturity_date && (
              <div>
                <span className="text-muted">Maturity Date:</span>{" "}
                <strong>{formatDate(inv.maturity_date)}</strong>
              </div>
            )}
            {inv.policy_number && (
              <div>
                <span className="text-muted">Policy No:</span>{" "}
                <strong>{inv.policy_number}</strong>
              </div>
            )}
            {inv.sum_assured !== null && (
              <div>
                <span className="text-muted">Sum Assured:</span>{" "}
                <strong><Amount value={inv.sum_assured} /></strong>
              </div>
            )}
            {inv.premium_frequency && (
              <div>
                <span className="text-muted">Premium Freq:</span>{" "}
                <strong style={{ textTransform: "capitalize" }}>{inv.premium_frequency}</strong>
              </div>
            )}
            {inv.asset_type === "lic" && (
              <div style={{ gridColumn: "1 / -1", display: "flex", flexDirection: "column", gap: "0.55rem", paddingTop: "0.35rem" }}>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "1rem", alignItems: "center" }}>
                  <div>
                    <span className="text-muted">Next Due Date:</span>{" "}
                    <strong>{m.next_premium_due ? formatDate(m.next_premium_due) : "—"}</strong>
                  </div>
                  {m.premium_due_day && (
                    <div>
                      <span className="text-muted">Due Day:</span>{" "}
                      <strong>{m.premium_due_day}</strong>
                    </div>
                  )}
                  {m.premium_per_year !== null && m.premium_per_year !== undefined && (
                    <div>
                      <span className="text-muted">Premium Per Year:</span>{" "}
                      <strong><Amount value={m.premium_per_year} /></strong>
                    </div>
                  )}
                  {m.premiums_remaining !== null && m.premiums_remaining !== undefined && (
                    <div>
                      <span className="text-muted">Premiums Remaining:</span>{" "}
                      <strong>{m.premiums_remaining}</strong>
                    </div>
                  )}
                  {m.next_premium_due && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={async () => {
                        try {
                          await api.markPremiumPaid(inv.id);
                          showToast("Premium marked paid.");
                          loadDetail();
                          window.dispatchEvent(new Event("investtrack:alerts-updated"));
                        } catch (err) {
                          showToast(err.message, "error");
                        }
                      }}
                    >
                      <Check size={14} /> Mark premium paid
                    </button>
                  )}
                </div>
                {m.premium_due_months && Object.keys(m.premium_due_months).length > 0 ? (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "0.4rem", alignItems: "center" }}>
                    <span className="text-muted" style={{ fontSize: "0.82rem", marginRight: 4 }}>
                      Due Months:
                    </span>
                    {Object.entries(m.premium_due_months).map(([mKey, amt]) => {
                      const labels = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
                      return (
                        <span key={mKey} className="badge badge-neutral" style={{ fontSize: "0.78rem" }}>
                          {labels[Number(mKey)] || mKey}: <Amount value={amt} />
                        </span>
                      );
                    })}
                  </div>
                ) : (
                  <div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setEditOpen(true)}
                    >
                      <Plus size={14} /> Add premium months
                    </button>
                  </div>
                )}

                {/* Premium history & schedule adjustments */}
                <div style={{ marginTop: "0.75rem", paddingTop: "0.75rem", borderTop: "1px solid var(--border)" }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.75rem", marginBottom: "0.75rem" }}>
                    <div>
                      <strong style={{ fontSize: "0.95rem" }}>Premium history</strong>
                      <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                        Generated from your schedule up to today. Mark any missed payment or adjust past amounts.
                      </div>
                    </div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", alignItems: "center" }}>
                      <label className="text-muted" style={{ fontSize: "0.78rem" }}>
                        Paid up to:
                      </label>
                      <input
                        type="date"
                        className="input"
                        style={{ width: "auto", padding: "0.3rem 0.5rem", fontSize: "0.82rem" }}
                        value={paidUpToInput}
                        onChange={(e) => setPaidUpToInput(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={premSaving}
                        onClick={async () => {
                          setPremSaving(true);
                          try {
                            await api.adjustPremiumSchedule(inv.id, {
                              premium_paid_up_to: paidUpToInput || null,
                            });
                            showToast("Premium paid-up-to date saved.");
                            loadDetail();
                          } catch (err) {
                            showToast(err.message, "error");
                          } finally {
                            setPremSaving(false);
                          }
                        }}
                      >
                        Save
                      </button>
                      <label className="text-muted" style={{ fontSize: "0.78rem", marginLeft: 4 }}>
                        My total paid (₹):
                      </label>
                      <input
                        type="number"
                        step="any"
                        min="0"
                        className="input"
                        placeholder="Auto"
                        style={{ width: 110, padding: "0.3rem 0.5rem", fontSize: "0.82rem" }}
                        value={manualTotalInput}
                        onChange={(e) => setManualTotalInput(e.target.value)}
                      />
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={premSaving}
                        onClick={async () => {
                          setPremSaving(true);
                          try {
                            await api.adjustPremiumSchedule(inv.id, {
                              premium_manual_total: manualTotalInput === "" ? null : Number(manualTotalInput),
                            });
                            showToast(manualTotalInput === "" ? "Reset to estimated total." : "Manual total saved.");
                            loadDetail();
                          } catch (err) {
                            showToast(err.message, "error");
                          } finally {
                            setPremSaving(false);
                          }
                        }}
                      >
                        {manualTotalInput === "" ? "Use estimated" : "Set total"}
                      </button>
                    </div>
                  </div>

                  {Array.isArray(inv.premium_history) && inv.premium_history.length > 0 ? (
                    <div className="table-wrap" style={{ maxHeight: 280, overflowY: "auto" }}>
                      <table className="table">
                        <thead>
                          <tr>
                            <th>Due Date</th>
                            <th className="text-right">Amount</th>
                            <th>Status</th>
                            <th className="text-right">Actions</th>
                          </tr>
                        </thead>
                        <tbody>
                          {[...inv.premium_history].reverse().map((item) => {
                            const isEditingAmt = editingPremDate === item.date;
                            const badgeCls =
                              item.status === "paid"
                                ? "badge-gain"
                                : item.status === "missed"
                                ? "badge-loss"
                                : "badge-neutral";
                            const statusLabel =
                              item.status === "paid"
                                ? "Paid"
                                : item.status === "missed"
                                ? "Missed"
                                : "Assumed paid";
                            return (
                              <tr key={item.date}>
                                <td>{formatDate(item.date)}</td>
                                <td className="text-right">
                                  {isEditingAmt ? (
                                    <div style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center" }}>
                                      <input
                                        type="number"
                                        step="any"
                                        min="0"
                                        className="input"
                                        style={{ width: 95, padding: "0.2rem 0.4rem", fontSize: "0.8rem" }}
                                        value={editingPremAmt}
                                        onChange={(e) => setEditingPremAmt(e.target.value)}
                                      />
                                      <button
                                        type="button"
                                        className="btn btn-primary btn-sm"
                                        disabled={premSaving}
                                        onClick={async () => {
                                          setPremSaving(true);
                                          try {
                                            await api.adjustPremiumSchedule(inv.id, {
                                              date_override: {
                                                date: item.date,
                                                amount: Number(editingPremAmt),
                                                status: item.status === "missed" ? "missed" : "assumed_paid",
                                              },
                                            });
                                            setEditingPremDate(null);
                                            loadDetail();
                                          } catch (err) {
                                            showToast(err.message, "error");
                                          } finally {
                                            setPremSaving(false);
                                          }
                                        }}
                                      >
                                        Save
                                      </button>
                                    </div>
                                  ) : (
                                    <Amount value={item.amount} />
                                  )}
                                </td>
                                <td>
                                  <span className={`badge ${badgeCls}`}>{statusLabel}</span>
                                </td>
                                <td className="text-right">
                                  <div style={{ display: "inline-flex", gap: "0.35rem" }}>
                                    {item.status !== "paid" && (
                                      <button
                                        type="button"
                                        className="btn btn-ghost btn-sm"
                                        disabled={premSaving}
                                        onClick={async () => {
                                          setPremSaving(true);
                                          try {
                                            await api.adjustPremiumSchedule(inv.id, {
                                              date_override: {
                                                date: item.date,
                                                status: item.status === "missed" ? "assumed_paid" : "missed",
                                              },
                                            });
                                            loadDetail();
                                          } catch (err) {
                                            showToast(err.message, "error");
                                          } finally {
                                            setPremSaving(false);
                                          }
                                        }}
                                      >
                                        {item.status === "missed" ? "Mark paid" : "Mark missed"}
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      className="btn btn-ghost btn-sm"
                                      onClick={() => {
                                        if (isEditingAmt) {
                                          setEditingPremDate(null);
                                        } else {
                                          setEditingPremDate(item.date);
                                          setEditingPremAmt(String(item.amount));
                                        }
                                      }}
                                    >
                                      {isEditingAmt ? "Cancel" : "Edit"}
                                    </button>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <div className="text-muted" style={{ fontSize: "0.84rem" }}>
                      No past premium dates generated yet.
                    </div>
                  )}
                </div>
              </div>
            )}
            {inv.tds_note && (
              <div style={{ gridColumn: "1 / -1" }}>
                <span className="text-muted">TDS / Senior Citizen Note:</span> {inv.tds_note}
              </div>
            )}
            {inv.notes && (
              <div style={{ gridColumn: "1 / -1" }}>
                <span className="text-muted">Notes:</span> {inv.notes}
              </div>
            )}
            {inv.asset_type === "fd" && m.fd_maturity_amount !== null && (
              <div
                style={{
                  gridColumn: "1 / -1",
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "0.55rem",
                  padding: "0.65rem 0.8rem",
                  borderRadius: "var(--radius-sm)",
                  background: "var(--warn-soft)",
                  border: "1px solid rgba(251, 191, 36, 0.35)",
                  fontSize: "0.82rem",
                  marginTop: "0.3rem",
                }}
              >
                <AlertTriangle size={15} style={{ color: "var(--warn)", flexShrink: 0, marginTop: 2 }} />
                <span>
                  Please double-check the maturity amount. This app may make mistakes, so verify it with your bank&apos;s FD receipt or certificate.
                </span>
              </div>
            )}
            {!inv.interest_rate &&
              !inv.start_date &&
              !inv.maturity_date &&
              !inv.policy_number &&
              !inv.notes && (
                <span className="text-muted">No additional metadata recorded.</span>
              )}
          </div>
        </div>
      </div>

      {/* Transaction History */}
      <div className="card" style={{ padding: 0 }}>
        <div
          style={{
            padding: "1rem 1.2rem",
            borderBottom: "1px solid var(--border)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
          }}
        >
          <h3 style={{ fontSize: "1rem", fontWeight: 600 }}>
            Transaction History ({inv.transactions.length})
          </h3>
        </div>
        {inv.transactions.length === 0 ? (
          <div style={{ padding: "2rem", textAlign: "center" }}>
            <p className="text-muted" style={{ marginBottom: "0.75rem" }}>
              No transactions recorded for this investment yet.
            </p>
            <button
              className="btn btn-primary btn-sm"
              onClick={() => {
                setEditingTx(null);
                setTxModalOpen(true);
              }}
            >
              <Plus size={14} /> Add First Transaction
            </button>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Type</th>
                  <th className="text-right">Qty</th>
                  <th className="text-right">Price</th>
                  <th className="text-right">Amount</th>
                  <th className="text-right">Fees</th>
                  <th>Notes</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {inv.transactions.map((tx) => {
                  const meta = TRANSACTION_TYPE_MAP[tx.type];
                  const isInflow = meta?.direction === "inflow";
                  return (
                    <tr key={tx.id}>
                      <td>{formatDate(tx.date)}</td>
                      <td>
                        <span
                          className={`badge ${
                            isInflow ? "badge-gain" : "badge-neutral"
                          }`}
                        >
                          {meta?.label || tx.type}
                        </span>
                      </td>
                      <td className="text-right">
                        {tx.quantity !== null ? tx.quantity : "—"}
                      </td>
                      <td className="text-right">
                        <Amount value={tx.price} />
                      </td>
                      <td className="text-right" style={{ fontWeight: 600 }}>
                        <Amount value={tx.amount} />
                      </td>
                      <td className="text-right"><Amount value={tx.fees} /></td>
                      <td className="text-muted">{tx.notes || "—"}</td>
                      <td className="text-right">
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() => {
                            setEditingTx(tx);
                            setTxModalOpen(true);
                          }}
                          title="Edit"
                        >
                          <Edit2 size={14} />
                        </button>
                        <button
                          className="btn btn-ghost btn-sm text-loss"
                          onClick={() => setDeletingTx(tx)}
                          title="Delete"
                        >
                          <Trash2 size={14} />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <InvestmentModal
        open={editOpen}
        initial={inv}
        onClose={() => setEditOpen(false)}
        onSaved={() => {
          setEditOpen(false);
          loadDetail();
        }}
      />

      <TransactionModal
        open={txModalOpen}
        initial={editingTx}
        fixedInvestmentId={inv.id}
        onClose={() => setTxModalOpen(false)}
        onSaved={() => {
          setTxModalOpen(false);
          loadDetail();
        }}
      />

      <ConfirmModal
        open={Boolean(deletingTx)}
        title="Delete Transaction"
        message="Are you sure you want to delete this transaction?"
        loading={deleteLoading}
        onConfirm={confirmDeleteTx}
        onCancel={() => setDeletingTx(null)}
      />
    </div>
  );
}
