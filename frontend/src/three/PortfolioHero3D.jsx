import { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { Html, OrbitControls } from "@react-three/drei";
import { useNavigate } from "react-router-dom";
import * as THREE from "three";
import { useScene } from "../context/SceneContext";
import {
  ASSET_TYPES,
  formatINR,
  formatTrendPct,
} from "../utils/format";

function Planet({
  asset,
  index,
  allocationMap,
  gainLossMap,
  onHover,
  onLeave,
  onSelect,
}) {
  const groupRef = useRef();
  const meshRef = useRef();
  const [hovered, setHovered] = useState(false);

  const alloc = allocationMap[asset.value] || { current_value: 0, percentage: 0 };
  const pnl = gainLossMap[asset.value] || 0;
  const radius = 0.22 + Math.min(0.45, (alloc.percentage / 100) * 0.75);
  const orbitR = 2.15 + (index % 3) * 0.52;
  const speed = 0.22 + (index % 4) * 0.05;
  const baseAngle = (index / ASSET_TYPES.length) * Math.PI * 2;
  const tiltY = ((index % 3) - 1) * 0.35;

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    const angle = baseAngle + t * speed * 0.35;
    if (groupRef.current) {
      groupRef.current.position.set(
        Math.cos(angle) * orbitR,
        Math.sin(angle * 1.2) * 0.32 + tiltY,
        Math.sin(angle) * orbitR
      );
    }
    if (meshRef.current) {
      meshRef.current.rotation.y += 0.01;
      const targetScale = hovered ? 1.28 : pnl < 0 ? 1 + Math.sin(t * 4) * 0.06 : 1;
      meshRef.current.scale.lerp(
        new THREE.Vector3(targetScale, targetScale, targetScale),
        0.15
      );
    }
  });

  return (
    <group ref={groupRef}>
      <mesh
        ref={meshRef}
        onPointerOver={(e) => {
          e.stopPropagation();
          setHovered(true);
          document.body.style.cursor = "pointer";
          onHover(asset, alloc);
        }}
        onPointerOut={() => {
          setHovered(false);
          document.body.style.cursor = "auto";
          onLeave();
        }}
        onClick={(e) => {
          e.stopPropagation();
          onSelect(asset.value);
        }}
      >
        <sphereGeometry args={[radius, 24, 24]} />
        <meshStandardMaterial
          color={asset.color}
          emissive={pnl < 0 ? "#fb7185" : pnl > 0 ? "#34d399" : asset.color}
          emissiveIntensity={hovered ? 0.75 : pnl !== 0 ? 0.35 : 0.2}
          roughness={0.25}
          metalness={0.35}
        />
      </mesh>

      {/* Subtle emerald sparkle ring for gaining asset classes */}
      {pnl > 0 && (
        <mesh rotation={[Math.PI / 2.2, 0.2, 0]}>
          <torusGeometry args={[radius * 1.45, 0.014, 8, 32]} />
          <meshStandardMaterial
            color="#34d399"
            emissive="#34d399"
            emissiveIntensity={0.85}
            transparent
            opacity={0.75}
          />
        </mesh>
      )}
    </group>
  );
}

function CentralCore({ totalValue, returnPct, theme }) {
  const coreRef = useRef();

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (coreRef.current) {
      coreRef.current.rotation.y = t * 0.2;
      coreRef.current.rotation.z = Math.sin(t * 0.4) * 0.08;
    }
  });

  return (
    <group>
      <mesh ref={coreRef}>
        <icosahedronGeometry args={[1.05, 2]} />
        <meshPhysicalMaterial
          color={theme === "dark" ? "#6366f1" : "#818cf8"}
          emissive="#4f46e5"
          emissiveIntensity={0.35}
          roughness={0.12}
          metalness={0.2}
          transmission={0.55}
          transparent
          opacity={0.85}
        />
      </mesh>
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[2.55, 0.012, 8, 96]} />
        <meshBasicMaterial color="#6366f1" transparent opacity={0.22} />
      </mesh>
      <mesh rotation={[Math.PI / 2.4, 0.25, 0]}>
        <torusGeometry args={[3.15, 0.012, 8, 96]} />
        <meshBasicMaterial color="#22d3ee" transparent opacity={0.18} />
      </mesh>
      <Html center style={{ pointerEvents: "none" }}>
        <div className="hero-core-label">
          <span className="hero-core-kicker">Net Worth</span>
          <span className="hero-core-value tabular-nums">
            {formatINR(totalValue, { compact: true })}
          </span>
          <span
            className={`badge ${returnPct >= 0 ? "badge-gain" : "badge-loss"}`}
            style={{ fontSize: "0.7rem" }}
          >
            {formatTrendPct(returnPct)}
          </span>
        </div>
      </Html>
    </group>
  );
}

export default function PortfolioHero3D({
  summary,
  allocation = [],
  gainers = [],
  losers = [],
}) {
  const navigate = useNavigate();
  const {
    theme,
    effectsDisabled,
    webglSupported,
    qualityTier,
    tabHidden,
    playPlanetHover,
  } = useScene();

  const containerRef = useRef(null);
  const [inView, setInView] = useState(true);
  const [hoveredInfo, setHoveredInfo] = useState(null);

  useEffect(() => {
    if (!containerRef.current || typeof IntersectionObserver === "undefined") return;
    const obs = new IntersectionObserver(
      ([entry]) => setInView(entry.isIntersecting),
      { threshold: 0.05 }
    );
    obs.observe(containerRef.current);
    return () => obs.disconnect();
  }, []);

  const allocationMap = useMemo(() => {
    const m = {};
    for (const a of allocation) m[a.asset_type] = a;
    return m;
  }, [allocation]);

  const gainLossMap = useMemo(() => {
    const m = {};
    for (const g of gainers) {
      m[g.asset_type] = (m[g.asset_type] || 0) + g.total_pnl;
    }
    for (const l of losers) {
      m[l.asset_type] = (m[l.asset_type] || 0) + l.total_pnl;
    }
    return m;
  }, [gainers, losers]);

  if (!webglSupported || effectsDisabled) {
    return (
      <div className="card hero-3d-fallback" style={{ marginBottom: "1.5rem" }}>
        <div className="hero-fallback-head">
          <div>
            <div className="kpi-label">3D Portfolio Universe</div>
            <div className="kpi-value tabular-nums">
              {formatINR(summary.current_value)}
            </div>
          </div>
          <span
            className={`badge ${
              summary.return_pct >= 0 ? "badge-gain" : "badge-loss"
            }`}
          >
            {formatTrendPct(summary.return_pct)}
          </span>
        </div>
        <div className="hero-fallback-pills">
          {ASSET_TYPES.map((a) => {
            const alloc = allocationMap[a.value];
            return (
              <button
                key={a.value}
                type="button"
                className="asset-tab"
                style={{
                  borderColor: a.color,
                  background: a.soft,
                  color: a.color,
                }}
                onClick={() => navigate(`/investments?type=${a.value}`)}
              >
                <span>{a.label}</span>
                <span className="asset-tab-count">
                  {alloc ? `${alloc.percentage}%` : "0%"}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className="card hero-3d-card"
      style={{ marginBottom: "1.5rem", padding: 0, overflow: "hidden" }}
    >
      <div className="hero-3d-header">
        <div>
          <span className="kpi-label">Interactive 3D Portfolio</span>
          <p className="text-muted" style={{ fontSize: "0.8rem" }}>
            Drag to orbit • Hover a planet for details • Click to filter
          </p>
        </div>
        {hoveredInfo && (
          <div className="hero-hover-pill">
            <span
              className="hero-hover-dot"
              style={{ background: hoveredInfo.asset.color }}
            />
            <strong>{hoveredInfo.asset.label}</strong>
            <span className="tabular-nums">
              {formatINR(hoveredInfo.alloc.current_value, { compact: true })} (
              {hoveredInfo.alloc.percentage}%)
            </span>
          </div>
        )}
      </div>

      <div className="hero-3d-stage">
        <Canvas
          dpr={[1, 2]}
          camera={{ position: [0, 2.2, 6.2], fov: 44 }}
          frameloop={tabHidden || !inView ? "never" : "always"}
          gl={{ antialias: qualityTier !== "low", alpha: true }}
        >
          <ambientLight intensity={theme === "dark" ? 0.55 : 0.9} />
          <directionalLight position={[5, 6, 4]} intensity={1.25} />
          <pointLight position={[-4, 2, 3]} intensity={1.1} color="#22d3ee" />

          <CentralCore
            totalValue={summary.current_value}
            returnPct={summary.return_pct}
            theme={theme}
          />

          {ASSET_TYPES.map((asset, idx) => (
            <Planet
              key={asset.value}
              asset={asset}
              index={idx}
              allocationMap={allocationMap}
              gainLossMap={gainLossMap}
              onHover={(a, al) => {
                playPlanetHover();
                setHoveredInfo({ asset: a, alloc: al });
              }}
              onLeave={() => setHoveredInfo(null)}
              onSelect={(val) => navigate(`/investments?type=${val}`)}
            />
          ))}

          <OrbitControls
            enableZoom={false}
            enablePan={false}
            enableDamping
            dampingFactor={0.07}
            rotateSpeed={0.65}
          />
        </Canvas>
      </div>
    </div>
  );
}
