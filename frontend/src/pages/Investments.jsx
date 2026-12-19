import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { motion } from "framer-motion";
import { Download, Edit2, IndianRupee, Pause, Play, Plus, Search, Sparkles, Tag, Trash2, TrendingDown, TrendingUp, Wallet, X } from "lucide-react";
import { api, getCachedSnapshot } from "../api/client";
import { Amount, FloatingPrivacyEyeButton, Percent as PercentValue, PrivacyEyeButton } from "../components/Amount";
import { AssetAvatar, AssetIcon, AssetTypeBadge } from "../components/AssetBadge";
import ConfirmModal from "../components/ConfirmModal";
import ExportAllModal from "../components/ExportAllModal";
import InvestmentModal from "../components/InvestmentModal";
import TransactionModal from "../components/TransactionModal";
import { TableSkeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastContext";
import {
  ASSET_TYPES,
  ASSET_TYPE_MAP,
  UNIT_BASED_TYPES,
  formatDate,
  formatTenureShort,
  getInvestmentTenureParts,
  pnlClass,
} from "../utils/format";

const TABS = [
  { value: "", label: "All", color: "#10B981", soft: "rgba(16, 185, 129, 0.12)" },
  ...ASSET_TYPES,
];

const VALID_TAB_VALUES = new Set(TABS.map((t) => t.value));

function getDaysLeftLabel(maturityDate) {
  if (!maturityDate) return "—";
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const mat = new Date(`${maturityDate}T00:00:00`);
  if (Number.isNaN(mat.getTime())) return "—";
  const diff = Math.round((mat - today) / (1000 * 60 * 60 * 24));
  if (diff < 0) return "Matured";
  if (diff === 0) return "Today";
  return `${diff}d`;
}

export default function Investments() {
  const navigate = useNavigate();
  const { showToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();

  const rawType = searchParams.get("type") || "";
  const activeTab = VALID_TAB_VALUES.has(rawType) ? rawType : "";

  const [items, setItems] = useState([]);
  const [allItems, setAllItems] = useState([]);
  const [tabSummary, setTabSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [sortBy, setSortBy] = useState("current_value");
  const [sortDir, setSortDir] = useState("desc");

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [deleteLoading, setDeleteLoading] = useState(false);
  const [stockTxState, setStockTxState] = useState(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [quickAmountInv, setQuickAmountInv] = useState(null);
  const [quickAmountVal, setQuickAmountVal] = useState("");
  const [quickAmountSaving, setQuickAmountSaving] = useState(false);

  const tabRefs = useRef([]);
  const summaryStripRef = useRef(null);

  const selectTab = (value) => {
    const next = new URLSearchParams(searchParams);
    if (value) {
      next.set("type", value);
    } else {
      next.delete("type");
    }
    setSearchParams(next);
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
    }, 280);
    return () => clearTimeout(timer);
  }, [search]);

  const loadInvestments = async () => {
    const qs = new URLSearchParams();
    if (activeTab) qs.set("asset_type", activeTab);
    if (debouncedSearch) qs.set("search", debouncedSearch);
    qs.set("sort_by", sortBy);
    qs.set("sort_dir", sortDir);
    const cacheSnap = getCachedSnapshot(`/investments/overview?${qs.toString()}`);
    if (cacheSnap) {
      setItems(cacheSnap.items || []);
      setTabSummary(cacheSnap.summary || null);
      if (!activeTab && !debouncedSearch) {
        setAllItems(cacheSnap.items || []);
      }
      setLoading(false);
    } else if (items.length === 0) {
      setLoading(true);
    }
    setError("");
    try {
      const overview = await api.getInvestmentsOverview({
        asset_type: activeTab,
        search: debouncedSearch,
        sort_by: sortBy,
        sort_dir: sortDir,
      });
      setItems(overview.items || []);
      setTabSummary(overview.summary || null);
      if (!activeTab && !debouncedSearch) {
        setAllItems(overview.items || []);
      } else if (allItems.length === 0) {
        const unfiltered = await api.listInvestments();
        setAllItems(unfiltered);
      }
    } catch (err) {
      if (!cacheSnap) setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadInvestments();
  }, [activeTab, debouncedSearch, sortBy, sortDir]);

  const counts = useMemo(() => {
    const map = { "": allItems.length };
    for (const t of ASSET_TYPES) map[t.value] = 0;
    for (const item of allItems) {
      map[item.asset_type] = (map[item.asset_type] || 0) + 1;
    }
    return map;
  }, [allItems]);

  const handleTabKeyDown = (e, idx) => {
    let nextIdx = null;
    if (e.key === "ArrowRight") {
      nextIdx = (idx + 1) % TABS.length;
    } else if (e.key === "ArrowLeft") {
      nextIdx = (idx - 1 + TABS.length) % TABS.length;
    } else if (e.key === "Home") {
      nextIdx = 0;
    } else if (e.key === "End") {
      nextIdx = TABS.length - 1;
    }
    if (nextIdx !== null) {
      e.preventDefault();
      selectTab(TABS[nextIdx].value);
      tabRefs.current[nextIdx]?.focus();
    }
  };

  const handleSort = (col) => {
    if (sortBy === col) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir("desc");
    }
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    setDeleteLoading(true);
    try {
      await api.deleteInvestment(deleting.id);
      setDeleting(null);
      showToast("Investment deleted.");
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
      loadInvestments();
    } catch (err) {
      setError(err.message);
      setDeleting(null);
    } finally {
      setDeleteLoading(false);
    }
  };

  const handleToggleSip = async (inv) => {
    const nextStatus = inv.sip_status === "active" ? "stopped" : "active";
    try {
      await api.updateSipStatus(inv.id, { sip_status: nextStatus });
      showToast(nextStatus === "stopped" ? "SIP paused / stopped." : "SIP resumed.");
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
      loadInvestments();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleSaveQuickAmount = async (e) => {
    e.preventDefault();
    if (!quickAmountInv) return;
    if (quickAmountVal === "" || Number(quickAmountVal) < 0) return;
    setQuickAmountSaving(true);
    try {
      const payload =
        quickAmountInv.asset_type === "stock_etf"
          ? { current_price: Number(quickAmountVal) }
          : { current_value: Number(quickAmountVal) };
      await api.quickUpdateValue(quickAmountInv.id, payload);
      showToast(
        quickAmountInv.asset_type === "stock_etf"
          ? "Current price updated."
          : "Current amount updated."
      );
      setQuickAmountInv(null);
      window.dispatchEvent(new Event("investtrack:alerts-updated"));
      loadInvestments();
    } catch (err) {
      setError(err.message);
    } finally {
      setQuickAmountSaving(false);
    }
  };

  const activeTabObj = TABS.find((t) => t.value === activeTab) || TABS[0];
  const activeTabLabel = activeTabObj.label || "Investment";
  const isUnitTab = UNIT_BASED_TYPES.has(activeTab);
  const isMfTab = activeTab === "mutual_fund";
  const isFdTab = activeTab === "fd";
  const isLicTab = activeTab === "lic";

  return (
    <div className="page-enter">
      <div className="page-header">
        <div>
          <h1 className="page-title">Investments</h1>
          <p className="page-subtitle">
            Manage all your holdings across asset classes
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.6rem", flexWrap: "wrap" }}>
          <button
            className="btn btn-secondary"
            onClick={() => navigate("/smart-import")}
          >
            <Sparkles size={16} /> Smart Import
          </button>
          <button
            className="btn btn-secondary"
            onClick={() => setExportOpen(true)}
          >
            <Download size={16} /> Download all my data
          </button>
          <button
            className="btn btn-primary desktop-add-btn"
            onClick={() => {
              setEditing(null);
              setModalOpen(true);
            }}
          >
            <Plus size={16} /> Add Investment
          </button>
        </div>
      </div>

      {error && <div className="alert-banner alert-error">{error}</div>}

      {/* Horizontal Asset Type Pill Tabs */}
      <div
        className="asset-tabs"
        role="tablist"
        aria-label="Filter investments by asset type"
      >
        {TABS.map((tab, idx) => {
          const count = counts[tab.value] ?? 0;
          const isActive = activeTab === tab.value;
          const isEmpty = tab.value !== "" && count === 0;
          return (
            <button
              key={tab.value || "all"}
              ref={(el) => {
                tabRefs.current[idx] = el;
              }}
              role="tab"
              type="button"
              id={`tab-${tab.value || "all"}`}
              aria-selected={isActive}
              aria-controls="investments-tabpanel"
              tabIndex={isActive ? 0 : -1}
              style={{
                "--tab-accent": tab.color,
                "--tab-accent-soft": tab.soft,
              }}
              className={`asset-tab ${isActive ? "active" : ""} ${
                isEmpty ? "empty-tab" : ""
              }`}
              onClick={() => selectTab(tab.value)}
              onKeyDown={(e) => handleTabKeyDown(e, idx)}
            >
              {isActive && (
                <motion.span
                  layoutId="active-tab-pill"
                  className="asset-tab-indicator"
                  transition={{ type: "spring", stiffness: 420, damping: 32 }}
                />
              )}
              <span className="asset-tab-content">
                {tab.value ? (
                  <AssetIcon assetType={tab.value} size={14} rotating={isActive} />
                ) : (
                  <Wallet size={14} />
                )}
                <span>{tab.label}</span>
                <span className="asset-tab-count">{count}</span>
              </span>
            </button>
          );
        })}
      </div>

      {/* Summary Strip tinted with active tab accent */}
      {tabSummary && items.length > 0 && (
        <div
          ref={summaryStripRef}
          className="tab-summary-strip"
          style={{
            "--strip-accent": activeTabObj.color,
            background: `linear-gradient(90deg, ${activeTabObj.soft} 0%, var(--surface) 45%)`,
          }}
          aria-label="Active tab summary"
        >
          <div className="tab-summary-eye-slot">
            <PrivacyEyeButton />
          </div>
          {isLicTab ? (
            <>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Policies</span>
                <span className="tab-summary-value">{items.length}</span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Total Sum Assured</span>
                <span className="tab-summary-value">
                  <Amount
                    value={items.reduce((acc, it) => acc + (Number(it.sum_assured) || 0), 0)}
                  />
                </span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Premiums Paid So Far</span>
                <span className="tab-summary-value">
                  <Amount
                    value={items.reduce((acc, it) => acc + (Number(it.metrics?.total_invested) || 0), 0)}
                  />
                </span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Yearly Premium</span>
                <span className="tab-summary-value">
                  <Amount value={tabSummary.insurance_yearly_premium ?? 0} />
                </span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Next Premium Due</span>
                <span className="tab-summary-value">
                  {(() => {
                    const dues = items
                      .map((it) => it.metrics?.next_premium_due)
                      .filter(Boolean)
                      .sort();
                    return dues.length > 0 ? formatDate(dues[0]) : "—";
                  })()}
                </span>
              </div>
            </>
          ) : (
            <>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Invested</span>
                <span className="tab-summary-value">
                  <Amount value={tabSummary.total_invested} />
                </span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Current Value</span>
                <span className="tab-summary-value">
                  <Amount value={tabSummary.current_value} />
                </span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label">Total P&amp;L</span>
                <span className={`tab-summary-value ${pnlClass(tabSummary.total_pnl)}`}>
                  <Amount value={tabSummary.total_pnl} signed />{" "}
                  <span
                    className={`badge ${
                      tabSummary.return_pct >= 0 ? "badge-gain" : "badge-loss"
                    }`}
                  >
                    <PercentValue value={tabSummary.return_pct} trend />
                  </span>
                </span>
              </div>
              <div className="tab-summary-item">
                <span className="tab-summary-label" title="Your yearly return, adjusted for when you invested">XIRR</span>
                <span
                  className={`tab-summary-value ${
                    tabSummary.xirr !== null ? pnlClass(tabSummary.xirr) : "text-muted"
                  }`}
                >
                  {tabSummary.xirr !== null ? <PercentValue value={tabSummary.xirr} signed /> : "—"}
                </span>
              </div>
            </>
          )}
        </div>
      )}
      <FloatingPrivacyEyeButton targetRef={summaryStripRef} />

      <div
        id="investments-tabpanel"
        role="tabpanel"
        aria-labelledby={`tab-${activeTab || "all"}`}
      >
        <div className="toolbar">
          <div style={{ position: "relative", flex: "1 1 220px", maxWidth: 340 }}>
            <Search
              size={15}
              style={{
                position: "absolute",
                left: 12,
                top: "50%",
                transform: "translateY(-50%)",
                color: "var(--text-muted)",
              }}
            />
            <input
              className="input"
              style={{ width: "100%", paddingLeft: 36 }}
              placeholder="Search name, symbol, platform..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>

          <select
            className="select"
            value={`${sortBy}:${sortDir}`}
            onChange={(e) => {
              const [col, dir] = e.target.value.split(":");
              setSortBy(col);
              setSortDir(dir);
            }}
          >
            <option value="current_value:desc">Value (High → Low)</option>
            <option value="current_value:asc">Value (Low → High)</option>
            <option value="total_pnl:desc">P&amp;L (High → Low)</option>
            <option value="return_pct:desc">Return % (High → Low)</option>
            <option value="total_invested:desc">Invested (High → Low)</option>
            <option value="name:asc">Name (A → Z)</option>
          </select>
        </div>

        {loading ? (
          <TableSkeleton rows={5} />
        ) : items.length === 0 ? (
          <div className="empty-state">
            <div
              className="empty-state-icon"
              style={{ background: activeTabObj.soft, color: activeTabObj.color }}
            >
              {activeTab ? <AssetIcon assetType={activeTab} size={24} /> : <Wallet size={24} />}
            </div>
            <h3>
              {search
                ? "No matching investments"
                : activeTab
                ? `No ${activeTabLabel} investments yet`
                : "No investments yet"}
            </h3>
            <p>
              {search
                ? "Try clearing your search query or switching tabs."
                : activeTab
                ? `Track your ${activeTabLabel} holdings in one place.`
                : "Add your first investment to begin tracking."}
            </p>
            <button
              className="btn btn-primary"
              onClick={() => {
                setEditing(null);
                setModalOpen(true);
              }}
            >
              <Plus size={16} />{" "}
              {activeTab
                ? `Add your first ${activeTabLabel}`
                : "Add Investment"}
            </button>
          </div>
        ) : (
          <div className="card" style={{ padding: 0, overflow: "hidden" }}>
            <div className="table-wrap">
              <table className="table-row-hover responsive-table">
                <thead>
                  <tr>
                    <th onClick={() => handleSort("name")} style={{ cursor: "pointer" }}>
                      Investment
                    </th>

                    {isUnitTab && (
                      <>
                        <th className="text-right">Quantity</th>
                        <th className="text-right">Avg Buy Price</th>
                        <th className="text-right">Current Price</th>
                      </>
                    )}

                    {isMfTab && (
                      <>
                        <th>SIP Status</th>
                        <th className="text-right">SIP Amount</th>
                        <th>Next SIP Date</th>
                      </>
                    )}

                    {isFdTab && (
                      <>
                        <th className="text-right">Principal</th>
                        <th className="text-right">Rate</th>
                        <th>Period</th>
                        <th>Maturity Date</th>
                        <th className="text-right">Maturity Amount</th>
                        <th className="text-right">Days Left</th>
                      </>
                    )}

                    {isLicTab && (
                      <>
                        <th>Policy No.</th>
                        <th>Frequency</th>
                        <th>Next Premium Due</th>
                        <th className="text-right">Sum Assured</th>
                      </>
                    )}

                    {!isUnitTab && !isMfTab && !isFdTab && !isLicTab && (
                      <th
                        onClick={() => handleSort("asset_type")}
                        style={{ cursor: "pointer" }}
                      >
                        Type
                      </th>
                    )}

                    {!isFdTab && (
                      <>
                        <th
                          className="text-right"
                          onClick={() => handleSort("total_invested")}
                          style={{ cursor: "pointer" }}
                        >
                          {isLicTab ? "Premiums Paid (Invested)" : "Invested"}
                        </th>
                        <th
                          className="text-right"
                          onClick={() => handleSort("current_value")}
                          style={{ cursor: "pointer" }}
                        >
                          {isLicTab ? "Policy Value Now" : "Current Value"}
                        </th>
                        {!isLicTab && (
                          <th
                            className="text-right"
                            onClick={() => handleSort("total_pnl")}
                            style={{ cursor: "pointer" }}
                          >
                            Total P&amp;L
                          </th>
                        )}
                      </>
                    )}

                    {!isUnitTab && !isMfTab && !isFdTab && !isLicTab && (
                      <th
                        className="text-right"
                        onClick={() => handleSort("return_pct")}
                        style={{ cursor: "pointer" }}
                      >
                        Return %
                      </th>
                    )}

                    {!isFdTab && !isLicTab && <th className="text-right" title="Your yearly return, adjusted for when you invested">XIRR</th>}

                    <th>Status</th>
                    <th className="text-right">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((inv) => {
                    const m = inv.metrics;
                    return (
                      <tr
                        key={inv.id}
                        onClick={() => navigate(`/investments/${inv.id}`)}
                      >
                        <td>
                          <div className="inv-cell">
                            <AssetAvatar assetType={inv.asset_type} size={17} />
                            <div>
                              <div style={{ fontWeight: 600 }}>{inv.name}</div>
                              <div className="text-muted" style={{ fontSize: "0.78rem" }}>
                                {[inv.symbol, inv.platform].filter(Boolean).join(" • ") ||
                                  "—"}
                              </div>
                            </div>
                          </div>
                        </td>

                        {isUnitTab && (
                          <>
                            <td className="text-right" data-label="Quantity">
                              {m.units_held}
                            </td>
                            <td className="text-right" data-label="Avg Buy Price">
                              <Amount value={m.average_buy_price} />
                            </td>
                            <td className="text-right" data-label="Current Price">
                              <Amount value={inv.current_price} />
                            </td>
                          </>
                        )}

                        {isMfTab && (
                          <>
                            <td data-label="SIP Status">
                              {inv.sip_status === "active" ? (
                                <span className="badge badge-gain">SIP Active</span>
                              ) : inv.sip_status === "stopped" ? (
                                <span className="badge badge-neutral">SIP Stopped</span>
                              ) : (
                                <span className="text-muted">—</span>
                              )}
                            </td>
                            <td className="text-right" data-label="SIP Amount">
                              {inv.sip_amount ? <Amount value={inv.sip_amount} /> : "—"}
                            </td>
                            <td data-label="Next SIP Date">
                              {inv.sip_status === "active"
                                ? formatDate(m.next_sip_date)
                                : "—"}
                            </td>
                          </>
                        )}

                        {isFdTab && (
                          <>
                            <td className="text-right" data-label="Principal">
                              <Amount value={inv.principal_amount ?? m.total_invested} />
                            </td>
                            <td className="text-right" data-label="Rate">
                              {inv.interest_rate !== null
                                ? `${inv.interest_rate}%`
                                : "—"}
                            </td>
                            <td data-label="Tenure">
                              {(() => {
                                const tp = getInvestmentTenureParts(inv);
                                return formatTenureShort(tp.years, tp.months, tp.days);
                              })()}
                            </td>
                            <td data-label="Maturity Date">
                              {formatDate(inv.maturity_date)}
                            </td>
                            <td className="text-right" data-label="Maturity Amount" style={{ fontWeight: 700 }}>
                              <div><Amount value={m.fd_maturity_amount ?? inv.maturity_amount} /></div>
                              {inv.maturity_amount_is_manual && (
                                <span className="badge badge-neutral" style={{ fontSize: "0.68rem" }}>
                                  Manually set
                                </span>
                              )}
                            </td>
                            <td className="text-right" data-label="Days Left">
                              <span className="badge badge-neutral">
                                {getDaysLeftLabel(inv.maturity_date)}
                              </span>
                            </td>
                          </>
                        )}

                        {isLicTab && (
                          <>
                            <td data-label="Policy No.">
                              {inv.policy_number || "—"}
                            </td>
                            <td data-label="Frequency" style={{ textTransform: "capitalize" }}>
                              {inv.premium_frequency || "—"}
                            </td>
                            <td data-label="Next Premium Due">
                              {formatDate(m.next_premium_due)}
                            </td>
                            <td className="text-right" data-label="Sum Assured">
                              <Amount value={inv.sum_assured} />
                            </td>
                          </>
                        )}

                        {!isUnitTab && !isMfTab && !isFdTab && !isLicTab && (
                          <td data-label="Type">
                            <AssetTypeBadge assetType={inv.asset_type} />
                          </td>
                        )}

                        {!isFdTab && (
                          <>
                            <td className="text-right" data-label={isLicTab ? "Premiums Paid" : "Invested"}>
                              <Amount value={m.total_invested} />
                              {m.premium_is_manual && (
                                <div className="text-muted" style={{ fontSize: "0.7rem" }}>
                                  Manually set
                                </div>
                              )}
                            </td>
                            <td
                              className="text-right"
                              data-label={isLicTab ? "Policy Value Now" : "Current Value"}
                              style={{ fontWeight: 700 }}
                            >
                              {m.current_value === null || m.current_value === undefined ? (
                                <span className="text-muted">—</span>
                              ) : (
                                <Amount value={m.current_value} />
                              )}
                            </td>
                            {!isLicTab && (
                              <td
                                className={`text-right ${m.total_pnl !== null && m.total_pnl !== undefined ? pnlClass(m.total_pnl) : "text-muted"}`}
                                data-label="Total P&L"
                                style={{ fontWeight: 600 }}
                              >
                                {m.total_pnl === null || m.total_pnl === undefined ? (
                                  <span>—</span>
                                ) : (
                                  <>
                                    <div><Amount value={m.total_pnl} signed /></div>
                                    {(isUnitTab || isMfTab) && (
                                      <div style={{ fontSize: "0.75rem" }}>
                                        <PercentValue value={m.return_pct} trend />
                                      </div>
                                    )}
                                  </>
                                )}
                              </td>
                            )}
                          </>
                        )}

                        {!isUnitTab && !isMfTab && !isFdTab && !isLicTab && (
                          <td className="text-right" data-label="Return %">
                            {m.return_pct === null || m.return_pct === undefined ? (
                              <span className="text-muted">—</span>
                            ) : (
                              <span
                                className={`badge ${
                                  m.return_pct > 0
                                    ? "badge-gain"
                                    : m.return_pct < 0
                                    ? "badge-loss"
                                    : "badge-neutral"
                                }`}
                              >
                                <PercentValue value={m.return_pct} trend />
                              </span>
                            )}
                          </td>
                        )}

                        {!isFdTab && !isLicTab && (
                          <td
                            className={`text-right ${
                              m.xirr !== null ? pnlClass(m.xirr) : "text-muted"
                            }`}
                            data-label="XIRR"
                            title={
                              inv.asset_type === "fd" && !inv.start_date && m.xirr === null
                                ? "Add a start date to calculate XIRR"
                                : m.xirr_is_approximate
                                ? "Approximate XIRR (no transaction history)"
                                : undefined
                            }
                          >
                            {m.xirr !== null ? (
                              <>
                                {m.xirr_is_approximate ? "~" : ""}
                                <PercentValue value={m.xirr} signed />
                              </>
                            ) : (
                              "—"
                            )}
                          </td>
                        )}

                        <td data-label="Status">
                          {inv.asset_type === "stock_etf" ? (
                            <span
                              className={`badge ${
                                inv.status === "closed" || (m.units_held ?? 0) <= 0
                                  ? "badge-neutral"
                                  : "badge-gain"
                              }`}
                            >
                              {inv.status === "closed" || (m.units_held ?? 0) <= 0 ? "Sold" : "Holding"}
                            </span>
                          ) : (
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
                          )}
                        </td>

                        <td
                          className="text-right"
                          data-label="Actions"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {inv.asset_type === "stock_etf" && (
                            <>
                              <button
                                className="btn btn-ghost btn-sm text-gain"
                                title="Buy more"
                                onClick={() => setStockTxState({ investment: inv, type: "buy" })}
                              >
                                <TrendingUp size={14} />
                              </button>
                              <button
                                className="btn btn-ghost btn-sm text-loss"
                                title="Sell"
                                disabled={(m.units_held ?? 0) <= 0}
                                onClick={() => setStockTxState({ investment: inv, type: "sell" })}
                              >
                                <TrendingDown size={14} />
                              </button>
                              <button
                                className="btn btn-ghost btn-sm"
                                title="Update price"
                                onClick={() => {
                                  setQuickAmountInv(inv);
                                  setQuickAmountVal(String(inv.current_price ?? ""));
                                }}
                              >
                                <Tag size={14} />
                              </button>
                            </>
                          )}
                          {inv.asset_type === "mutual_fund" && (
                            <>
                              <button
                                className="btn btn-ghost btn-sm"
                                title="Update current amount"
                                onClick={() => {
                                  setQuickAmountInv(inv);
                                  setQuickAmountVal(String(m.current_value ?? ""));
                                }}
                              >
                                <IndianRupee size={14} />
                              </button>
                              {(inv.sip_status === "active" || inv.sip_status === "stopped") && (
                                <button
                                  className="btn btn-ghost btn-sm"
                                  title={inv.sip_status === "active" ? "Pause / Stop SIP" : "Resume SIP"}
                                  onClick={() => handleToggleSip(inv)}
                                >
                                  {inv.sip_status === "active" ? <Pause size={14} /> : <Play size={14} />}
                                </button>
                              )}
                            </>
                          )}
                          <button
                            className="btn btn-ghost btn-sm"
                            title="Edit"
                            onClick={() => {
                              setEditing(inv);
                              setModalOpen(true);
                            }}
                          >
                            <Edit2 size={15} />
                          </button>
                          <button
                            className="btn btn-ghost btn-sm text-loss"
                            title="Delete"
                            onClick={() => setDeleting(inv)}
                          >
                            <Trash2 size={15} />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      <InvestmentModal
        open={modalOpen}
        initial={editing}
        defaultAssetType={activeTab || "stock_etf"}
        onClose={() => setModalOpen(false)}
        onSaved={() => {
          setModalOpen(false);
          window.dispatchEvent(new Event("investtrack:alerts-updated"));
          loadInvestments();
        }}
      />

      <ConfirmModal
        open={Boolean(deleting)}
        title="Delete Investment"
        message={
          deleting
            ? `Are you sure you want to delete "${deleting.name}" and all of its transactions? This cannot be undone.`
            : ""
        }
        loading={deleteLoading}
        onConfirm={confirmDelete}
        onCancel={() => setDeleting(null)}
      />

      {quickAmountInv && (
        <div className="modal-backdrop" onClick={() => setQuickAmountInv(null)}>
          <div className="modal" style={{ maxWidth: 420 }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3 className="modal-title">
                {quickAmountInv.asset_type === "stock_etf"
                  ? "Update Price"
                  : "Update Current Amount"}
              </h3>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setQuickAmountInv(null)}
                aria-label="Close"
              >
                <X size={18} />
              </button>
            </div>
            <form onSubmit={handleSaveQuickAmount} className="modal-form">
              <div className="modal-body">
                <p className="text-muted" style={{ fontSize: "0.88rem", marginBottom: "0.75rem" }}>
                  {quickAmountInv.name}
                </p>
                <div className="form-group">
                  <label className="form-label">
                    {quickAmountInv.asset_type === "stock_etf"
                      ? "Current Price (₹) *"
                      : "Current Value (₹) *"}
                  </label>
                  <input
                    className="input"
                    type="number"
                    inputMode="decimal"
                    step="any"
                    min="0"
                    required
                    value={quickAmountVal}
                    onChange={(e) => setQuickAmountVal(e.target.value)}
                    autoFocus
                  />
                </div>
              </div>
              <div className="modal-footer">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setQuickAmountInv(null)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={quickAmountSaving}
                >
                  {quickAmountSaving ? "Saving..." : "Save"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <TransactionModal
        open={Boolean(stockTxState)}
        investmentId={stockTxState?.investment?.id}
        assetType="stock_etf"
        defaultType={stockTxState?.type || "buy"}
        maxSellQty={stockTxState?.investment?.metrics?.units_held}
        onClose={() => setStockTxState(null)}
        onSaved={() => {
          setStockTxState(null);
          window.dispatchEvent(new Event("investtrack:alerts-updated"));
          loadInvestments();
        }}
      />

      <ExportAllModal open={exportOpen} onClose={() => setExportOpen(false)} />

      <button
        type="button"
        className="mobile-fab"
        aria-label="Add Investment"
        onClick={() => {
          setEditing(null);
          setModalOpen(true);
        }}
      >
        <Plus size={22} />
      </button>
    </div>
  );
}
