import { useEffect, useState } from "react";
import { TrendingUp } from "lucide-react";
import { useScene } from "../context/SceneContext";

export default function IntroLogo() {
  const { effectsDisabled } = useScene();
  const [visible, setVisible] = useState(() => {
    if (typeof window === "undefined") return false;
    return !sessionStorage.getItem("investtrack_intro_done");
  });

  useEffect(() => {
    if (effectsDisabled || !visible) {
      setVisible(false);
      return;
    }
    const timer = setTimeout(() => {
      sessionStorage.setItem("investtrack_intro_done", "1");
      setVisible(false);
    }, 850);
    return () => clearTimeout(timer);
  }, [effectsDisabled, visible]);

  if (!visible || effectsDisabled) return null;

  return (
    <div className="intro-overlay" aria-hidden="true">
      <div className="intro-logo-wrap">
        <span className="intro-particle p1" />
        <span className="intro-particle p2" />
        <span className="intro-particle p3" />
        <span className="intro-particle p4" />
        <div className="intro-badge">
          <TrendingUp size={28} />
        </div>
        <span className="intro-title">InvestTrack</span>
      </div>
    </div>
  );
}
