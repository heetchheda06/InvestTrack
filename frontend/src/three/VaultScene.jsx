import { useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";

export default function VaultScene({ vaultStep = 1, pinLength = 0, theme = "dark" }) {
  const groupRef = useRef();
  const dialRef = useRef();
  const outerRingRef = useRef();
  const doorRef = useRef();

  useFrame(({ clock }, delta) => {
    const t = clock.getElapsedTime();

    if (groupRef.current) {
      groupRef.current.position.y = Math.sin(t * 0.8) * 0.12;
    }

    if (dialRef.current) {
      const targetRot =
        vaultStep === 2
          ? -pinLength * (Math.PI / 3)
          : vaultStep === 3 || vaultStep === "unlocked"
          ? -Math.PI * 2
          : t * 0.18;
      dialRef.current.rotation.z = THREE.MathUtils.lerp(
        dialRef.current.rotation.z,
        targetRot,
        Math.min(1, delta * 6)
      );
    }

    if (outerRingRef.current) {
      outerRingRef.current.rotation.z += delta * 0.12;
      const targetScale = vaultStep === "unlocked" ? 1.55 : vaultStep === 3 ? 1.12 : 1.0;
      outerRingRef.current.scale.lerp(
        new THREE.Vector3(targetScale, targetScale, targetScale),
        Math.min(1, delta * 3.5)
      );
    }

    if (doorRef.current) {
      const targetZ = vaultStep === "unlocked" ? -4.5 : vaultStep === 3 ? -0.6 : 0;
      doorRef.current.position.z = THREE.MathUtils.lerp(
        doorRef.current.position.z,
        targetZ,
        Math.min(1, delta * 3)
      );
    }
  });

  const primary = theme === "dark" ? "#6366f1" : "#818cf8";
  const accent = vaultStep === 3 || vaultStep === "unlocked" ? "#34d399" : "#22d3ee";

  return (
    <group ref={groupRef} position={[-2.2, 0.2, -1.5]}>
      {/* Outer Vault Ring */}
      <mesh ref={outerRingRef}>
        <torusGeometry args={[2.55, 0.08, 20, 80]} />
        <meshStandardMaterial
          color={primary}
          emissive={primary}
          emissiveIntensity={0.65}
          metalness={0.6}
          roughness={0.2}
        />
      </mesh>

      {/* Vault Door Disc */}
      <group ref={doorRef}>
        <mesh rotation={[Math.PI / 2, 0, 0]}>
          <cylinderGeometry args={[2.2, 2.2, 0.18, 48]} />
          <meshPhysicalMaterial
            color={theme === "dark" ? "#11182c" : "#e0e7ff"}
            metalness={0.45}
            roughness={0.25}
            transmission={0.25}
            transparent
            opacity={0.78}
          />
        </mesh>

        {/* Rotating Lock Dial */}
        <group ref={dialRef} position={[0, 0, 0.16]}>
          <mesh>
            <torusGeometry args={[1.05, 0.06, 16, 48]} />
            <meshStandardMaterial
              color={accent}
              emissive={accent}
              emissiveIntensity={0.8}
              metalness={0.7}
              roughness={0.15}
            />
          </mesh>

          {[0, 1, 2, 3, 4, 5].map((i) => {
            const angle = (i / 6) * Math.PI * 2;
            return (
              <mesh
                key={i}
                position={[Math.cos(angle) * 0.72, Math.sin(angle) * 0.72, 0]}
                rotation={[0, 0, angle]}
              >
                <boxGeometry args={[0.42, 0.055, 0.06]} />
                <meshStandardMaterial
                  color={accent}
                  emissive={accent}
                  emissiveIntensity={0.6}
                />
              </mesh>
            );
          })}

          <mesh rotation={[Math.PI / 2, 0, 0]}>
            <cylinderGeometry args={[0.35, 0.35, 0.12, 24]} />
            <meshStandardMaterial
              color={primary}
              emissive={primary}
              emissiveIntensity={0.5}
              metalness={0.8}
              roughness={0.2}
            />
          </mesh>
        </group>
      </group>
    </group>
  );
}
