import { useEffect, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { Bloom, EffectComposer, Vignette } from "@react-three/postprocessing";
import * as THREE from "three";
import { useScene } from "../context/SceneContext";
import AmbientField from "./AmbientField";
import VaultScene from "./VaultScene";

function CameraRig({ sceneMode, vaultStep }) {
  const mouse = useRef({ x: 0, y: 0 });

  useEffect(() => {
    const onMove = (e) => {
      mouse.current.x = (e.clientX / window.innerWidth - 0.5) * 2;
      mouse.current.y = (e.clientY / window.innerHeight - 0.5) * 2;
    };
    window.addEventListener("mousemove", onMove, { passive: true });
    return () => window.removeEventListener("mousemove", onMove);
  }, []);

  useFrame(({ camera }, delta) => {
    let targetZ = 9.0;
    let targetX = 0;
    if (sceneMode === "login") {
      targetZ = vaultStep === "unlocked" ? 4.5 : vaultStep === 3 ? 7.6 : 9.4;
      targetX = -0.6;
    } else if (sceneMode === "dashboard") {
      targetZ = 8.4;
      targetX = 0.2;
    } else if (sceneMode === "investments") {
      targetZ = 10.2;
      targetX = -0.3;
    }

    const px = targetX + mouse.current.x * 0.45;
    const py = -mouse.current.y * 0.35;

    camera.position.x = THREE.MathUtils.lerp(camera.position.x, px, Math.min(1, delta * 2.5));
    camera.position.y = THREE.MathUtils.lerp(camera.position.y, py, Math.min(1, delta * 2.5));
    camera.position.z = THREE.MathUtils.lerp(camera.position.z, targetZ, Math.min(1, delta * 2.2));
    camera.lookAt(0, 0, -2);
  });

  return null;
}

export default function ThreeBackground() {
  const {
    theme,
    effectsDisabled,
    qualityTier,
    webglSupported,
    tabHidden,
    sceneMode,
    vaultStep,
    pinLength,
  } = useScene();

  if (!webglSupported || effectsDisabled) {
    return null;
  }

  return (
    <div className="three-bg-layer" aria-hidden="true">
      <Canvas
        dpr={[1, 2]}
        camera={{ position: [0, 0, 9.4], fov: 48 }}
        frameloop={tabHidden ? "never" : "always"}
        gl={{ antialias: qualityTier !== "low", alpha: true, powerPreference: "high-performance" }}
      >
        <ambientLight intensity={theme === "dark" ? 0.45 : 0.85} />
        <directionalLight position={[6, 8, 5]} intensity={1.1} color="#ffffff" />
        <pointLight position={[-4, 2, 4]} intensity={1.4} color="#6366f1" />
        <pointLight position={[5, -3, 2]} intensity={1.0} color="#22d3ee" />

        <CameraRig sceneMode={sceneMode} vaultStep={vaultStep} />
        <AmbientField qualityTier={qualityTier} theme={theme} />

        {sceneMode === "login" && (
          <VaultScene vaultStep={vaultStep} pinLength={pinLength} theme={theme} />
        )}

        {qualityTier === "high" && (
          <EffectComposer multisampling={0}>
            <Bloom
              intensity={theme === "dark" ? 0.55 : 0.25}
              luminanceThreshold={0.55}
              luminanceSmoothing={0.4}
              mipmapBlur
            />
            <Vignette eskil={false} offset={0.22} darkness={theme === "dark" ? 0.5 : 0.18} />
          </EffectComposer>
        )}
      </Canvas>
    </div>
  );
}
