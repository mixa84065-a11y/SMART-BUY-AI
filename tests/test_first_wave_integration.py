"""Synthetic integration test only: no partner URLs, production data or network."""
import asyncio
import io
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from app import main, discovery
from app.low_memory_feed import parse_spooled_feed

SOURCES = ("hoff", "cozy_home", "adamas", "dogeat", "ekonika", "koleso",
           "citilink", "thomas_munz", "goldapple", "shopping_live", "bethowen", "rivegauche")

def synthetic_xml(source, count):
    offers = "".join(
        f'<offer id="{source}-{i}" available="true"><name>Fixture {source} {i}</name>'
        f'<price>{100+i}</price><currencyId>RUB</currencyId>'
        f'<url>https://shop.example/{source}/{i}</url></offer>'
        for i in range(count))
    return ("<yml_catalog><shop><offers>"+offers+"</offers></shop></yml_catalog>").encode()

def test_full_first_wave_and_idempotency(monkeypatch, tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "synthetic.sqlite3"))
    main.Offer.__table__.metadata.create_all(engine)
    failed = set()
    async def configured():
        return [(s, f"https://feed.example/{s}") for s in SOURCES], "fixture"
    async def fetch(source, url, *, row_filter=None):
        assert url == f"https://feed.example/{source}"
        if source in failed:
            raise TimeoutError("synthetic failure")
        count = 103 if source == "hoff" else 2
        return parse_spooled_feed(io.BytesIO(synthetic_xml(source, count)), source, "text/xml", "/feed",
                                  discovery.parse_yml_or_rss, discovery.parse_csv_feed, row_filter)
    # Mirror the environment-backed allowlist used by the real startup hook.
    # The mock fetch registry alone does not grant write permission.
    monkeypatch.setattr(main.settings, "public_feed_urls", ";".join(f"{s}=https://feed.example/{s}" for s in SOURCES))
    monkeypatch.setattr(main, "_configured_feeds", configured)
    monkeypatch.setattr(main, "fetch_feed", fetch)
    monkeypatch.setattr(main, "_feed_refresh_state", {})
    try:
        with Session(engine) as db:
            failed.add("adamas")
            result = asyncio.run(main._refresh_configured_feeds(db, force=True))
            assert result["configured"] == 12
            by_source = {r["source"]: r for r in result["results"]}
            assert len(by_source) == 12
            assert by_source["adamas"]["status"] == "error"
            assert by_source["hoff"]["status"] == "partial"
            assert by_source["hoff"]["imported"] == 100
            assert by_source["rivegauche"]["imported"] == 2
            assert len(db.scalars(select(main.Offer)).all()) == 120, [(r["source"],r["status"],r["code"],r["imported"]) for r in result["results"]]
            failed.clear()
            result = asyncio.run(main._refresh_configured_feeds(db, force=True))
            assert result["configured"] == 12
            assert all(r["status"] in {"ok","partial"} for r in result["results"])
            assert len(db.scalars(select(main.Offer)).all()) == 122
            assert len({o.source for o in db.scalars(select(main.Offer)).all()}) == 12
            home = asyncio.run(main.smartbuy_live_home(limit=20, category=None, db=db))
            assert home["data_status"] == "live_imported"
            assert len(home["items"]) == 20
    finally:
        engine.dispose()
