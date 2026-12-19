import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeftRight, Download, Edit2, Plus, Search, Trash2, Upload } from "lucide-react";
import { api } from "../api/client";
import { Amount, PrivacyEyeButton } from "../components/Amount";
import { AssetAvatar } from "../components/AssetBadge";
import ConfirmModal from "../components/ConfirmModal";
import { TableSkeleton } from "../components/Skeleton";
import { useToast } from "../components/ToastContext";
import TransactionModal from "../components/TransactionModal";
import {
  ASSET_TYPE_MAP,
  TRANSACTION_TYPES,
  TRANSACTION_TYPE_MAP,
  formatDate,
} from "../utils/format";

export default function Transactions() {
  const [transactions, setTransactions] = useState([]);
  const [investments, setInvestments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [successMsg, setSuccessMsg] = useState("");

  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [txType, setTxType] = useState("");
  const [investmentId, setInvestmentId] = useState("");
  const [search, setSearch] = useState("");

  const [modalOpen, setModalOpen] = useState(false);
  const [editingTx, setEditingTx] = useState(null);
  const [deletingTx, setDeletingTx] = useState(null);
  const [deleteLoading, setDeleteLoading] = useState(false);
  const csvInputRef = useRef(null);

  const loadData = async () => {
    setLoading(true);
    setError("");
    try {
      const [txList, invList] = await Promise.all([
        api.listTransactions({
          start_date: startDate,
          end_date: endDate,
          type: txType,
          investment_id: investmentId,
          search,
        }),
        api.listInvestments(),
      ]);
      setTransactions(txList);
      setInvestments(invList);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [startDate, endDate, txType, investmentId, search]);

  const handleExportCsv = async () => {
    try {
      await api.downloadTransactionsCsv();
    } catch (err) {
      setError(err.message);
    }
  };

  const handleImportCsv = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError("");
    setSuccessMsg("");
    try {
      const res = await api.importTransactionsCsv(file);
      setSuccessMsg(
        `Imported ${res.imported_transactions} transaction(s) and created ${res.created_investments} new investment(s).`
      );
      loadData();
    } catch (err) {
      setError(err.message);
    }
  };

  const confirmDelete = async () => {
    if (!deletingTx) return;
    setDeleteLoading(true);
    try {
      await api.deleteTransaction(deletingTx.id);
      setDeletingTx(null);
      loadData();
    } catch (err) {
      setError(err.message);
      setDeletingTx(null);
    } finally {
      setDeleteLoading(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Transactions</h1>
          <p className="page-subtitle">
            Complete ledger across all investments ({transactions.length})
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
          <PrivacyEyeButton />
          <button className="btn btn-secondary" onClick={handleExportCsv}>
            <Download size={15} /> Export CSV
          </button>
          <button
            className="btn btn-secondary"
            onClick={() => csvInputRef.current?.click()}
          >
            <Upload size={15} /> Import CSV
          </button>
          <input
            ref={csvInputRef}
            type="file"
            accept=".csv,text/csv"
            style={{ display: "none" }}
            onChange={handleImportCsv}
          />
          <button
            className="btn btn-primary"
            disabled={investments.length === 0}
            onClick={() => {
              setEditingTx(null);
              setModalOpen(true);
            }}
          >
            <Plus size={16} /> Add Transaction
          </button>
        </div>
      </div>

      {error && <div className="alert-banner alert-error">{error}</div>}
      {successMsg && <div className="alert-banner alert-success">{successMsg}</div>}

      <div className="toolbar">
        <div style={{ position: "relative", flex: "1 1 200px", maxWidth: 260 }}>
          <Search
            size={15}
            style={{
              position: "absolute",
              left: 10,
              top: "50%",
              transform: "translateY(-50%)",
              color: "var(--text-muted)",
            }}
          />
          <input
            className="input"
            style={{ width: "100%", paddingLeft: 32 }}
            placeholder="Search asset or notes..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>

        <select
          className="select"
          value={investmentId}
          onChange={(e) => setInvestmentId(e.target.value)}
        >
          <option value="">All Investments</option>
          {investments.map((inv) => (
            <option key={inv.id} value={inv.id}>
              {inv.name}
            </option>
          ))}
        </select>

        <select
          className="select"
          value={txType}
          onChange={(e) => setTxType(e.target.value)}
        >
          <option value="">All Types</option>
          {TRANSACTION_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>

        <input
          className="input"
          type="date"
          title="Start Date"
          value={startDate}
          onChange={(e) => setStartDate(e.target.value)}
        />
        <input
          className="input"
          type="date"
          title="End Date"
          value={endDate}
          onChange={(e) => setEndDate(e.target.value)}
        />
      </div>

      {loading ? (
        <TableSkeleton rows={6} />
      ) : transactions.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state-icon">
            <ArrowLeftRight size={24} />
          </div>
          <h3>No transactions found</h3>
          <p>
            {investments.length === 0
              ? "Create an investment first, or import a CSV of transactions."
              : "Add a transaction or adjust your filters."}
          </p>
        </div>
      ) : (
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <div className="table-wrap">
            <table className="responsive-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Investment</th>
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
                {transactions.map((tx) => {
                  const meta = TRANSACTION_TYPE_MAP[tx.type];
                  const isInflow = meta?.direction === "inflow";
                  return (
                    <tr key={tx.id}>
                      <td data-label="Date">{formatDate(tx.date)}</td>
                      <td data-label="Investment">
                        <div className="inv-cell">
                          <AssetAvatar assetType={tx.asset_type} size={15} />
                          <div>
                            <Link
                              to={`/investments/${tx.investment_id}`}
                              style={{ fontWeight: 600, color: "var(--primary)" }}
                            >
                              {tx.investment_name}
                            </Link>
                            <div className="text-muted" style={{ fontSize: "0.75rem" }}>
                              {ASSET_TYPE_MAP[tx.asset_type]?.label || tx.asset_type}
                            </div>
                          </div>
                        </div>
                      </td>
                      <td data-label="Type">
                        <span
                          className={`badge ${
                            isInflow ? "badge-gain" : "badge-neutral"
                          }`}
                        >
                          {meta?.label || tx.type}
                        </span>
                      </td>
                      <td className="text-right" data-label="Qty">
                        {tx.quantity !== null ? tx.quantity : "—"}
                      </td>
                      <td className="text-right" data-label="Price">
                        <Amount value={tx.price} />
                      </td>
                      <td className="text-right" data-label="Amount" style={{ fontWeight: 700 }}>
                        <Amount value={tx.amount} />
                      </td>
                      <td className="text-right"><Amount value={tx.fees} /></td>
                      <td className="text-muted">{tx.notes || "—"}</td>
                      <td className="text-right">
                        <button
                          className="btn btn-ghost btn-sm"
                          onClick={() => {
                            setEditingTx(tx);
                            setModalOpen(true);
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
        </div>
      )}

      <TransactionModal
        open={modalOpen}
        initial={editingTx}
        investments={investments}
        onClose={() => setModalOpen(false)}
        onSaved={() => {
          setModalOpen(false);
          loadData();
        }}
      />

      <ConfirmModal
        open={Boolean(deletingTx)}
        title="Delete Transaction"
        message="Are you sure you want to delete this transaction?"
        loading={deleteLoading}
        onConfirm={confirmDelete}
        onCancel={() => setDeletingTx(null)}
      />
    </div>
  );
}
