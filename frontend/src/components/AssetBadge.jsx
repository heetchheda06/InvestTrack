import {
  Briefcase,
  Coins,
  Gem,
  Landmark,
  Layers,
  Shield,
  TrendingUp,
  Wallet,
} from "lucide-react";
import { ASSET_TYPE_MAP } from "../utils/format";

const ICON_MAP = {
  stock_etf: TrendingUp,
  mutual_fund: Layers,
  crypto: Coins,
  gold: Gem,
  fd: Landmark,
  lic: Shield,
  other: Briefcase,
};

export function AssetIcon({ assetType, size = 16, rotating = false }) {
  const Icon = ICON_MAP[assetType] || Wallet;
  if (!rotating) return <Icon size={size} />;
  return (
    <span className="icon-3d-spin">
      <Icon size={size} />
    </span>
  );
}

export function AssetAvatar({ assetType, size = 18 }) {
  const meta = ASSET_TYPE_MAP[assetType] || {
    color: "#64748B",
    soft: "rgba(100, 116, 139, 0.12)",
  };
  return (
    <span
      className="asset-avatar"
      style={{ background: meta.soft, color: meta.color }}
    >
      <AssetIcon assetType={assetType} size={size} />
    </span>
  );
}

export function AssetTypeBadge({ assetType }) {
  const meta = ASSET_TYPE_MAP[assetType] || {
    label: assetType,
    color: "#64748B",
    soft: "rgba(100, 116, 139, 0.12)",
  };
  return (
    <span
      className="badge"
      style={{ background: meta.soft, color: meta.color }}
    >
      <AssetIcon assetType={assetType} size={12} />
      {meta.label}
    </span>
  );
}
