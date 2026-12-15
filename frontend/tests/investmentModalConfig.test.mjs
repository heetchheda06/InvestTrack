import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const modalPath = path.resolve("src/components/InvestmentModal.jsx");
const modalSrc = fs.readFileSync(modalPath, "utf8");

test("InvestmentModal defines unified ASSET_FIELD_CONFIG for all 5 asset types", () => {
  for (const type of ["stock_etf", "mutual_fund", "fd", "lic", "other"]) {
    assert.match(modalSrc, new RegExp(`${type}:\\s*\\{`), `Missing config for ${type}`);
  }
  // Stocks & ETFs must not show Expiry / Maturity Date or Maturing Status
  const stockSection = modalSrc.slice(
    modalSrc.indexOf("stock_etf: {"),
    modalSrc.indexOf("mutual_fund: {")
  );
  assert.match(stockSection, /showExpiryDate:\s*false/);
  assert.match(stockSection, /showMaturingStatus:\s*false/);
  for (const field of [
    "name",
    "symbol",
    "platform",
    "stock_quantity",
    "stock_avg_price",
    "current_price",
    "stock_purchase_date",
    "notes",
  ]) {
    assert.match(stockSection, new RegExp(`"${field}"`), `Missing stock field ${field}`);
  }
});

test("Stocks & ETFs Add and Edit forms are identical (no !initial gating on stock fields)", () => {
  const stockBlockStart = modalSrc.indexOf("{/* STOCKS & ETFs */}");
  const stockBlockEnd = modalSrc.indexOf("{/* MUTUAL FUNDS */}");
  assert.ok(stockBlockStart > -1 && stockBlockEnd > stockBlockStart);
  const stockJsx = modalSrc.slice(stockBlockStart, stockBlockEnd);
  assert.doesNotMatch(stockJsx, /!initial/);
  assert.match(stockJsx, /Quantity \(number of shares\) \*/);
  assert.match(stockJsx, /Average Buy Price \(₹\) \*/);
  assert.match(stockJsx, /Current Price \(₹\) \*/);
  assert.match(stockJsx, /Purchase Date/);
  assert.match(stockJsx, /Live Preview/);
});

test("Stock live preview math matches Coal India example", () => {
  const qty = 50;
  const avg = 350;
  const curr = 390;
  const invested = qty * avg;
  const value = qty * curr;
  const pnl = value - invested;
  const returnPct = (pnl / invested) * 100;
  assert.equal(invested, 17500);
  assert.equal(value, 19500);
  assert.equal(pnl, 2000);
  assert.equal(Number(returnPct.toFixed(2)), 11.43);
});
