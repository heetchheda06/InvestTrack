import { useState } from "react";
import { Link } from "react-router-dom";
import { BellOff, CheckCircle2, Clock, Edit2, IndianRupee, X } from "lucide-react";
import { api } from "../api/client";
import { formatDate } from "../utils/format";
import { AssetTypeBadge } from "./AssetBadge";
import InvestmentModal from "./InvestmentModal";
import TransactionModal from "./TransactionModal";
import { useToast } from "./ToastContext";

export default function AlertsPanel({ alerts = [], onRefresh, compact = false }) {
  const { showToast } = useToast();
  const [busyKey, setBusyKey] = useState("");
  const [editingInv, setEditingInv] = useState(null);
  const [maturityTarget, setMaturityTarget] = useState(null);

  if (alerts.length === 0) {
    return (
      <div className="alert-empty">
        <CheckCircle2 size={20} className="text-gain" />
        <span>All good, no alerts right now.</span>
      </div>
    );
  }

  // Group by alert_type while preserving severity-sorted order
  const groups = [];
  const groupMap = new Map();
  for (const alert of alerts) {
    if (!groupMap.has(alert.alert_type)) {
      const grp = {
        type: alert.alert_type,
        label: alert.alert_type_label,
        items: [],
      };
      groupMap.set(alert.alert_type, grp);
      groups.push(grp);
    }
    groupMap.get(alert.alert_type).items.push(alert);
  }

  const handleDismiss = async (alert) => {
    const key = `${alert.investment_id}:${alert.alert_type}:dismiss`;
    setBusyKey(key);
    try {
      await api.dismissAlert(alert.investment_id, alert.alert_type);
      showToast("Alert hidden.");
      onRefresh?.();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setBusyKey("");
    }
  };

  const handleSnooze = async (alert) => {
    const key = `${alert.investment_id}:${alert.alert_type}:snooze`;
    setBusyKey(key);
    try {
      await api.snoozeAlert(alert.investment_id, alert.alert_type, 7);
      showToast("We'll remind you again in 7 days.");
      onRefresh?.();
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      setBusyKey("");
    }
  };

  const handleEdit = async (alert) => {
    try {
      const inv = await api.getInvestment(alert.investment_id);
      setEditingInv(inv);
    } catch (err) {
      showToast(err.message, "error");
    }
  };

  return (
    <div className="alerts-groups">
      {groups.map((grp) => (
        <div key={grp.type} className="alert-group">
          <div className="alert-group-title">
            {grp.label} ({grp.items.length})
          </div>
          <div className="list-stack">
            {grp.items.map((a) => {
              const keyBase = `${a.investment_id}:${a.alert_type}`;
              const isBusy = busyKey.startsWith(keyBase);
              return (
                <div
                  key={keyBase}
                  className={`alert-row alert-color-${a.color}`}
                >
                  <div className="alert-row-main">
                    <div className="alert-row-header">
                      <Link
                        to={`/investments/${a.investment_id}`}
                        className="alert-inv-link"
                      >
                        {a.investment_name}
                      </Link>
                      <AssetTypeBadge assetType={a.asset_type} />
                      <span
                        className={`badge ${
                          a.severity === "critical"
                            ? "badge-loss"
                            : a.severity === "high" || a.severity === "medium"
                            ? "badge-warn"
                            : "badge-neutral"
                        }`}
                        style={{ textTransform: "capitalize" }}
                      >
                        {a.severity}
                      </span>
                      <span className="text-muted" style={{ fontSize: "0.78rem" }}>
                        {formatDate(a.date)}
                      </span>
                    </div>
                    <div className="alert-row-msg">{a.message}</div>
                  </div>

                  <div className="alert-row-actions">
                    {(a.alert_type === "expired" ||
                      a.alert_type === "expiring_soon") && (
                      <button
                        className="btn btn-primary btn-sm"
                        disabled={isBusy}
                        onClick={() =>
                          setMaturityTarget({
                            investment_id: a.investment_id,
                            amount: a.suggested_amount ?? "",
                          })
                        }
                      >
                        <IndianRupee size={13} /> Record maturity
                      </button>
                    )}

                    <button
                      className="btn btn-secondary btn-sm"
                      disabled={isBusy}
                      onClick={() => handleEdit(a)}
                    >
                      <Edit2 size={13} /> Renew / Edit
                    </button>

                    {!compact && (
                      <button
                        className="btn btn-secondary btn-sm"
                        disabled={isBusy}
                        onClick={() => handleSnooze(a)}
                        title="Remind me in 7 days"
                      >
                        <Clock size={13} /> Remind in 7d
                      </button>
                    )}

                    {compact && (
                      <button
                        className="btn btn-ghost btn-sm"
                        disabled={isBusy}
                        onClick={() => handleSnooze(a)}
                        title="Remind me in 7 days"
                      >
                        <Clock size={13} /> 7d
                      </button>
                    )}

                    <button
                      className="btn btn-ghost btn-sm"
                      disabled={isBusy}
                      onClick={() => handleDismiss(a)}
                      title="Hide alert"
                      aria-label="Hide alert"
                    >
                      {compact ? <X size={14} /> : <BellOff size={13} />}
                      {!compact && " Hide"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ))}

      <InvestmentModal
        open={Boolean(editingInv)}
        initial={editingInv}
        onClose={() => setEditingInv(null)}
        onSaved={() => {
          setEditingInv(null);
          onRefresh?.();
        }}
      />

      <TransactionModal
        open={Boolean(maturityTarget)}
        fixedInvestmentId={maturityTarget?.investment_id ?? null}
        presetType="maturity"
        presetAmount={maturityTarget?.amount ?? ""}
        onClose={() => setMaturityTarget(null)}
        onSaved={() => {
          setMaturityTarget(null);
          onRefresh?.();
        }}
      />
    </div>
  );
}
