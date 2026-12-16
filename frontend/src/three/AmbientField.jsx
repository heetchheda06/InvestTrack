import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";

export default function AmbientField({ qualityTier = "high", theme = "dark" }) {
  const meshRef = useRef();
  const ringsRef = useRef();

  const count = qualityTier === "high" ? 200 : qualityTier === "medium" ? 120 : 50;

  const particles = useMemo(() => {
    const arr = [];
    for (let i = 0; i < count; i++) {
      arr.push({
        x: (Math.random() - 0.5) * 26,
        y: (Math.random() - 0.5) * 16,
        z: (Math.random() - 0.5) * 14 - 3,
        speed: 0.12 + Math.random() * 0.25,
        scale: 0.03 + Math.random() * 0.06,
        phase: Math.random() * Math.PI * 2,
      });
    }
    return arr;
  }, [count]);

  const dummy = useMemo(() => new THREE.Object3D(), []);

  useFrame(({ clock }, delta) => {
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

    if (ringsRef.current) {
      ringsRef.current.rotation.y += delta * 0.05;
      ringsRef.current.rotation.x = Math.sin(t * 0.2) * 0.12;
    }
  });

  const particleColor = theme === "dark" ? "#34d399" : "#10b981";
  const ringColor = theme === "dark" ? "#2dd4bf" : "#14b8a6";

  return (
    <group>
      <instancedMesh ref={meshRef} args={[null, null, count]}>
        <icosahedronGeometry args={[1, 0]} />
        <meshStandardMaterial
          color={particleColor}
          emissive={particleColor}
          emissiveIntensity={theme === "dark" ? 0.55 : 0.25}
          transparent
          opacity={theme === "dark" ? 0.65 : 0.42}
          roughness={0.3}
        />
      </instancedMesh>

      <group ref={ringsRef} position={[0, 0, -5]}>
        <mesh rotation={[Math.PI / 3, 0.2, 0]}>
          <torusGeometry args={[5.5, 0.025, 12, 80]} />
          <meshStandardMaterial
            color={ringColor}
            emissive={ringColor}
            emissiveIntensity={0.4}
            transparent
            opacity={0.22}
          />
        </mesh>
        <mesh rotation={[-Math.PI / 4, -0.4, 0.3]} position={[2, -1, -2]}>
          <torusGeometry args={[3.4, 0.02, 12, 64]} />
          <meshStandardMaterial
            color="#10b981"
            emissive="#10b981"
            emissiveIntensity={0.35}
            transparent
            opacity={0.2}
          />
        </mesh>
      </group>
    </group>
  );
}
