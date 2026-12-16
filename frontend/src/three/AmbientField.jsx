import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";

export default function AmbientField({ qualityTier = "high", theme = "dark" }) {
  const meshRef = useRef();

  const count = qualityTier === "high" ? 90 : qualityTier === "medium" ? 55 : 25;

  const particles = useMemo(() => {
    const arr = [];
    for (let i = 0; i < count; i++) {
      arr.push({
        x: (Math.random() - 0.5) * 26,
        y: (Math.random() - 0.5) * 16,
        z: (Math.random() - 0.5) * 14 - 3,
        speed: 0.12 + Math.random() * 0.25,
        scale: 0.02 + Math.random() * 0.035,
        phase: Math.random() * Math.PI * 2,
      });
    }
    return arr;
  }, [count]);

  const dummy = useMemo(() => new THREE.Object3D(), []);

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime();
    if (meshRef.current) {
      for (let i = 0; i < count; i++) {
        const p = particles[i];
        const y = p.y + Math.sin(t * p.speed + p.phase) * 0.45;
        const x = p.x + Math.cos(t * p.speed * 0.7 + p.phase) * 0.25;
        dummy.position.set(x, y, p.z);
        dummy.scale.setScalar(p.scale);
        dummy.rotation.set(t * 0.3, t * 0.2, 0);
        dummy.updateMatrix();
        meshRef.current.setMatrixAt(i, dummy.matrix);
      }
      meshRef.current.instanceMatrix.needsUpdate = true;
    }
  });

  const particleColor = theme === "dark" ? "#34d399" : "#10b981";

  return (
    <group>
      <instancedMesh ref={meshRef} args={[null, null, count]}>
        <icosahedronGeometry args={[1, 0]} />
        <meshStandardMaterial
          color={particleColor}
          emissive={particleColor}
          emissiveIntensity={theme === "dark" ? 0.3 : 0.2}
          transparent
          opacity={theme === "dark" ? 0.3 : 0.35}
          roughness={0.4}
        />
      </instancedMesh>
    </group>
  );
}
