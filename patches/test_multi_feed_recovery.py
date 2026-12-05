"""Exercise fully patched importer with 12 synthetic stores and no external network."""
import os
os.environ["DATABASE_URL"]="sqlite:///:memory:"
os.environ["PUBLIC_FEED_URLS"]=""
os.environ["FEED_REGISTRY_URL"]=""
os.environ["PAMPADU_AUTO_IMPORT_ON_STARTUP"]="false"
import asyncio
from unittest.mock import patch
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app import main
from app.models import Offer
from app.db import Base
from app.discovery import parse_yml_or_rss

def run():
    xml='<!DOCTYPE yml_catalog><yml_catalog><shop><offers><offer id="ok" available="true"><name>Example item</name><price>100</price><currencyId>RUR</currencyId><url>https://shop.example/item</url></offer></offers></shop></yml_catalog>'
    assert parse_yml_or_rss(xml,"shop")[0]["external_id"]=="ok"
    for bad in ('<!DOCTYPE yml_catalog SYSTEM "https://evil.invalid/dtd"><yml_catalog/>','<!DOCTYPE yml_catalog [<!ENTITY x "x">]><yml_catalog/>'):
        try:parse_yml_or_rss(bad,"shop")
        except ValueError:pass
        else:raise AssertionError("Unsafe DTD accepted")
    sources=("rivegauche","hoff","cozy_home","adamas","dogeat","ekonika","koleso","citilink","thomas_munz","goldapple","shopping_live","bethowen")
    main.settings.public_feed_urls=";".join(f"{s}=https://example.invalid/{s}" for s in sources)
    async def fetch(source,url,*,row_filter=None):
        if source=="cozy_home":raise TimeoutError("SYNTHETIC_PRIVATE_URL")
        rows=[{"external_id":str(i),"title":f"Synthetic {source} {i}","price":100+i,"currency":"RUR","in_stock":True,"url":f"https://shop.example/{source}/{i}"} for i in range(101 if source=="hoff" else 2)]
        return [{"external_id":"invalid","title":"x","price":-1}]+rows+[rows[0]]
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    main._feed_refresh_state.clear()
    with Session(engine) as db,patch.object(main,"fetch_feed",fetch):
        result=asyncio.run(main._refresh_configured_feeds(db,force=True))
        assert result["configured"]==12
        by={x["source"]:x for x in result["results"]}
        assert by["hoff"]["status"]=="partial" and by["hoff"]["imported"]==100, by["hoff"]
        assert by["cozy_home"]["code"]=="fetch_timeout" and by["cozy_home"]["imported"]==0
        assert all(by[s]["imported"]==2 for s in sources if s not in ("hoff","cozy_home"))
        assert "SYNTHETIC_PRIVATE_URL" not in repr(result)
        assert db.scalar(select(func.count(Offer.id)))==120
        repeat=asyncio.run(main._refresh_configured_feeds(db,force=True))
        assert repeat["imported"]==120 and db.scalar(select(func.count(Offer.id)))==120
        home=asyncio.run(main.smartbuy_live_home(20,None,db))
        assert home["items"] and home["data_status"]=="live_imported"
    print("PASS: 12 source first wave, DTD safety, independent failure, row validation, stable deduplication and live homepage")
if __name__=="__main__":run()
