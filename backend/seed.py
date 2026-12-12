"""Seed script to populate InvestTrack with realistic Indian portfolio sample data."""

from datetime import date, timedelta

from app.database import Base, SessionLocal, engine
from app.models import Investment, Transaction


def seed_database(force: bool = False) -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        existing = db.query(Investment).count()
        if existing > 0 and not force:
            print(f"Database already has {existing} investments. Skipping seed (use --force to reset).")
            return

        if force:
            db.query(Transaction).delete()
            db.query(Investment).delete()
            db.commit()

        today = date.today()

        # 1. Stocks & ETFs
        tcs = Investment(
            name="Tata Consultancy Services",
            asset_type="stock_etf",
            symbol="TCS.NS",
            platform="Zerodha Kite",
            current_price=4180.0,
            notes="Long-term IT bluechip holding",
        )
        hdfc_bank = Investment(
            name="HDFC Bank",
            asset_type="stock_etf",
            symbol="HDFCBANK.NS",
            platform="Zerodha Kite",
            current_price=1695.0,
            notes="Core banking stock",
        )
        nifty_bees = Investment(
            name="Nippon India Nifty 50 BeES",
            asset_type="stock_etf",
            symbol="NIFTYBEES.NS",
            platform="Zerodha Kite",
            current_price=272.5,
            notes="Index ETF core",
        )

        # 2. Mutual Fund with monthly SIPs
        ppfas = Investment(
            name="Parag Parikh Flexi Cap Fund (Direct Growth)",
            asset_type="mutual_fund",
            symbol="PPFCF-DG",
            platform="Groww",
            current_price=88.45,
            notes="Monthly SIP on 5th of every month",
        )

        # 3. Crypto (currently slightly down for realistic gainer/loser mix)
        btc = Investment(
            name="Bitcoin",
            asset_type="crypto",
            symbol="BTC",
            platform="CoinDCX",
            current_price=7450000.0,
            notes="Long-term digital gold allocation",
        )

        # 4. Gold
        sgb = Investment(
            name="Sovereign Gold Bond 2023-24",
            asset_type="gold",
            symbol="SGBFEB32",
            platform="HDFC Securities",
            current_price=7850.0,
            notes="2.5% annual interest + gold price appreciation",
        )

        # 5. Fixed Deposit (matures in 38 days so it triggers the 90-day alert)
        fd_start = today - timedelta(days=327)
        fd_maturity = today + timedelta(days=38)
        hdfc_fd = Investment(
            name="HDFC Bank 1-Year FD",
            asset_type="fd",
            platform="HDFC Bank",
            interest_rate=7.25,
            start_date=fd_start,
            maturity_date=fd_maturity,
            notes="Auto-renewal disabled; review before maturity",
        )

        # 6. LIC Policy (last premium 11 months ago, yearly -> due in ~1 month!)
        lic_last_prem = today - timedelta(days=335)
        lic = Investment(
            name="LIC Jeevan Labh",
            asset_type="lic",
            platform="LIC of India",
            policy_number="847291045",
            sum_assured=1000000.0,
            premium_frequency="yearly",
            start_date=lic_last_prem - timedelta(days=365 * 2),
            maturity_date=today + timedelta(days=365 * 14),
            current_value=148000.0,
            notes="20-year endowment policy",
        )

        # 7. Other (PPF)
        ppf = Investment(
            name="Public Provident Fund (PPF)",
            asset_type="other",
            platform="SBI",
            interest_rate=7.1,
            start_date=today - timedelta(days=730),
            maturity_date=today + timedelta(days=365 * 13),
            current_value=224500.0,
            notes="EEE tax-free retirement corpus",
        )

        db.add_all([tcs, hdfc_bank, nifty_bees, ppfas, btc, sgb, hdfc_fd, lic, ppf])
        db.flush()

        txs = [
            # TCS buys + partial sell + dividend
            Transaction(
                investment_id=tcs.id,
                type="buy",
                date=today - timedelta(days=420),
                quantity=15,
                price=3620.0,
                amount=54300.0,
                fees=65.0,
                notes="Initial tranche",
            ),
            Transaction(
                investment_id=tcs.id,
                type="buy",
                date=today - timedelta(days=260),
                quantity=10,
                price=3850.0,
                amount=38500.0,
                fees=48.0,
                notes="Added on dip",
            ),
            Transaction(
                investment_id=tcs.id,
                type="sell",
                date=today - timedelta(days=95),
                quantity=5,
                price=4100.0,
                amount=20500.0,
                fees=35.0,
                notes="Booked partial profit",
            ),
            Transaction(
                investment_id=tcs.id,
                type="dividend",
                date=today - timedelta(days=60),
                amount=1400.0,
                fees=0.0,
                notes="Interim dividend",
            ),
            # HDFC Bank
            Transaction(
                investment_id=hdfc_bank.id,
                type="buy",
                date=today - timedelta(days=300),
                quantity=40,
                price=1540.0,
                amount=61600.0,
                fees=72.0,
            ),
            # Nifty BeES
            Transaction(
                investment_id=nifty_bees.id,
                type="buy",
                date=today - timedelta(days=360),
                quantity=200,
                price=242.0,
                amount=48400.0,
                fees=55.0,
            ),
            Transaction(
                investment_id=nifty_bees.id,
                type="buy",
                date=today - timedelta(days=180),
                quantity=100,
                price=258.0,
                amount=25800.0,
                fees=30.0,
            ),
            # Parag Parikh SIPs (6 monthly SIPs)
            *[
                Transaction(
                    investment_id=ppfas.id,
                    type="sip",
                    date=today - timedelta(days=30 * (6 - i)),
                    quantity=round(15000.0 / (76.0 + i * 2.1), 4),
                    price=round(76.0 + i * 2.1, 2),
                    amount=15000.0,
                    fees=0.0,
                    notes=f"Monthly SIP #{i + 1}",
                )
                for i in range(6)
            ],
            # Bitcoin (bought higher to show a realistic loser)
            Transaction(
                investment_id=btc.id,
                type="buy",
                date=today - timedelta(days=210),
                quantity=0.008,
                price=7950000.0,
                amount=63600.0,
                fees=318.0,
                notes="BTC lump sum",
            ),
            # SGB Gold
            Transaction(
                investment_id=sgb.id,
                type="buy",
                date=today - timedelta(days=500),
                quantity=10.0,
                price=6263.0,
                amount=62630.0,
                fees=0.0,
                notes="10 grams SGB",
            ),
            Transaction(
                investment_id=sgb.id,
                type="interest",
                date=today - timedelta(days=135),
                amount=782.88,
                fees=0.0,
                notes="Half-yearly 2.5% SGB interest",
            ),
            # HDFC FD
            Transaction(
                investment_id=hdfc_fd.id,
                type="deposit",
                date=fd_start,
                amount=200000.0,
                fees=0.0,
                notes="1-year FD @ 7.25%",
            ),
            # LIC Premiums
            Transaction(
                investment_id=lic.id,
                type="premium",
                date=lic_last_prem - timedelta(days=365 * 2),
                amount=45000.0,
                fees=0.0,
                notes="Year 1 premium",
            ),
            Transaction(
                investment_id=lic.id,
                type="premium",
                date=lic_last_prem - timedelta(days=365),
                amount=45000.0,
                fees=0.0,
                notes="Year 2 premium",
            ),
            Transaction(
                investment_id=lic.id,
                type="premium",
                date=lic_last_prem,
                amount=45000.0,
                fees=0.0,
                notes="Year 3 premium",
            ),
            # PPF Deposits
            Transaction(
                investment_id=ppf.id,
                type="deposit",
                date=today - timedelta(days=600),
                amount=100000.0,
                fees=0.0,
                notes="FY 2024-25 contribution",
            ),
            Transaction(
                investment_id=ppf.id,
                type="deposit",
                date=today - timedelta(days=240),
                amount=100000.0,
                fees=0.0,
                notes="FY 2025-26 contribution",
            ),
        ]

        db.add_all(txs)
        db.commit()
        print(f"Seeded {db.query(Investment).count()} investments and {db.query(Transaction).count()} transactions.")
    finally:
        db.close()


if __name__ == "__main__":
    import sys

    force_flag = "--force" in sys.argv
    seed_database(force=force_flag)
