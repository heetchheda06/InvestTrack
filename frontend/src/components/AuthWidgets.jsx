import { useState } from "react";
import { Delete, Eye, EyeOff } from "lucide-react";

export function evaluatePasswordStrength(pw) {
  let score = 0;
  if (pw.length >= 10) score += 1;
  if (/[A-Z]/.test(pw)) score += 1;
  if (/[a-z]/.test(pw)) score += 1;
  if (/\d/.test(pw)) score += 1;
  if (/[^A-Za-z0-9]/.test(pw)) score += 1;

  if (!pw) return { score: 0, label: "", color: "var(--border)" };
  if (score <= 2) return { score, label: "Weak", color: "var(--loss)" };
  if (score <= 4) return { score, label: "Fair", color: "var(--warn)" };
  return { score, label: "Strong", color: "var(--gain)" };
}

export function PasswordInput({
  value,
  onChange,
  placeholder = "Enter password",
  autoComplete = "current-password",
  id,
  showStrength = false,
}) {
  const [visible, setVisible] = useState(false);
  const strength = showStrength ? evaluatePasswordStrength(value) : null;

  return (
    <div>
      <div className="pw-input-wrap">
        <input
          id={id}
          type={visible ? "text" : "password"}
          className="input"
          style={{ width: "100%", paddingRight: 38 }}
          placeholder={placeholder}
          autoComplete={autoComplete}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        <button
          type="button"
          className="pw-toggle-btn"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
        >
          {visible ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      {showStrength && value && (
        <div className="pw-strength">
          <div className="pw-strength-bar">
            <div
              className="pw-strength-fill"
              style={{
                width: `${(strength.score / 5) * 100}%`,
                background: strength.color,
              }}
            />
          </div>
          <span style={{ fontSize: "0.75rem", color: strength.color, fontWeight: 600 }}>
            {strength.label}
          </span>
        </div>
      )}
    </div>
  );
}

export function PinKeypad({ value, onChange, maxLength = 6, label = "PIN" }) {
  const digits = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];

  const appendDigit = (d) => {
    if (value.length < maxLength) {
      onChange(value + d);
    }
  };

  const backspace = () => {
    onChange(value.slice(0, -1));
  };

  const clear = () => {
    onChange("");
  };

  const handleKeyDown = (e) => {
    if (/^\d$/.test(e.key)) {
      e.preventDefault();
      appendDigit(e.key);
    } else if (e.key === "Backspace") {
      e.preventDefault();
      backspace();
    } else if (e.key === "Escape") {
      e.preventDefault();
      clear();
    }
  };

  return (
    <div className="pin-pad-container" tabIndex={0} onKeyDown={handleKeyDown} aria-label={label}>
      <div className="pin-dots" aria-live="polite">
        {Array.from({ length: maxLength }).map((_, i) => (
          <span
            key={i}
            className={`pin-dot ${i < value.length ? "filled" : ""}`}
          />
        ))}
      </div>
      <div className="pin-keypad">
        {digits.map((d) => (
          <button
            key={d}
            type="button"
            className="pin-key"
            onClick={() => appendDigit(d)}
          >
            {d}
          </button>
        ))}
        <button type="button" className="pin-key pin-key-action" onClick={clear}>
          Clear
        </button>
        <button type="button" className="pin-key" onClick={() => appendDigit("0")}>
          0
        </button>
        <button
          type="button"
          className="pin-key pin-key-action"
          onClick={backspace}
          aria-label="Backspace"
        >
          <Delete size={16} />
        </button>
      </div>
    </div>
  );
}
