import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const SRC_DIR = path.resolve("src");

function walk(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(full));
    else if (/\.(js|jsx)$/.test(entry.name)) out.push(full);
  }
  return out;
}

test("No component outside Amount/format/chart-formatters renders raw currency", () => {
  const allowed = new Set([
    path.join(SRC_DIR, "components", "Amount.jsx"),
    path.join(SRC_DIR, "utils", "format.js"),
    // These three only pass formatter when amountsVisible === true:
    path.join(SRC_DIR, "pages", "Dashboard.jsx"),
    path.join(SRC_DIR, "pages", "FamilyOverview.jsx"),
    path.join(SRC_DIR, "three", "PortfolioHero3D.jsx"),
  ]);
  const pattern = /\b(formatINR|formatSignedINR|formatCompactINR|formatPct|formatSignedPct|formatTrendPct)\b/;
  const offenders = [];
  for (const file of walk(SRC_DIR)) {
    if (allowed.has(file)) continue;
    const text = fs.readFileSync(file, "utf8");
    if (pattern.test(text)) {
      offenders.push(path.relative(SRC_DIR, file));
    }
  }
  assert.deepEqual(offenders, [], `Raw currency/pct formatter found in: ${offenders.join(", ")}`);
});

test("Amount component uses fixed-width mask, blocks copy, and supports aria-pressed", () => {
  const src = fs.readFileSync(path.join(SRC_DIR, "components", "Amount.jsx"), "utf8");
  assert.match(src, /MASKED_AMOUNT\s*=\s*"₹ ••••••"/);
  assert.match(src, /onCopy=\{\(e\)\s*=>\s*e\.preventDefault\(\)\}/);
  assert.match(src, /aria-pressed=\{amountsVisible\}/);
  assert.match(src, /also_hide_percentages/);
});

test("PrivacyContext defaults to hidden and resets on tab hide, lock, print, and profile switch", () => {
  const src = fs.readFileSync(path.join(SRC_DIR, "context", "PrivacyContext.jsx"), "utf8");
  assert.match(src, /useState\(false\)/);
  assert.match(src, /visibilitychange/);
  assert.match(src, /beforeprint/);
  assert.match(src, /investtrack:lock/);
  assert.match(src, /activeProfileId/);
  assert.match(src, /hide_amounts_auto_seconds/);
  assert.match(src, /verifyPinToReveal/);
});

test("Styles include fixed-width mask, reduced-motion, 44px eye target, and print hiding", () => {
  const css = fs.readFileSync(path.join(SRC_DIR, "styles", "index.css"), "utf8");
  assert.match(css, /\.amount-masked/);
  assert.match(css, /\.privacy-eye-btn[\s\S]*min-width:\s*44px/);
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/);
  assert.match(css, /@media\s+print/);
});
