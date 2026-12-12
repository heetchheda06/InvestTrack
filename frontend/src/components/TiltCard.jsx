import { useRef, useState } from "react";
import { useScene } from "../context/SceneContext";

export default function TiltCard({ children, className = "", style = {} }) {
  const { effectsDisabled, isMobile } = useScene();
  const ref = useRef(null);
  const [transform, setTransform] = useState("");

  const disabled = effectsDisabled || isMobile;

  const handleMove = (e) => {
    if (disabled || !ref.current) return;
    const rect = ref.current.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width - 0.5;
    const y = (e.clientY - rect.top) / rect.height - 0.5;
    setTransform(
      `perspective(800px) rotateX(${(-y * 7).toFixed(2)}deg) rotateY(${(x * 7).toFixed(2)}deg) translateY(-2px)`
    );
  };

  const handleLeave = () => {
    setTransform("");
  };

  return (
    <div
      ref={ref}
      className={`card card-interactive ${className}`}
      style={{
        ...style,
        transform: transform || undefined,
        transition: transform
          ? "transform 0.08s ease-out, box-shadow 0.2s ease"
          : "transform 0.25s ease, box-shadow 0.2s ease",
      }}
      onMouseMove={handleMove}
      onMouseLeave={handleLeave}
    >
      {children}
    </div>
  );
}
