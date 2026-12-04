"""Run against the fully patched backend; never reads a real merchant or production DB."""
import asyncio
import os
from datetime import datetime, timedelta, timezone

# Fail closed: this script must only create a temporary in-memory test database.
os.environ["DATABASE_URL"]="sqlite:///:memory:"
os.environ["PUBLIC_FEED_URLS"]=""
os.environ["FEED_REGISTRY_URL"]=""
os.environ["PAMPADU_AUTO_IMPORT_ON_STARTUP"]="false"
os.environ["SMARTBUY_MERCHANDISER_PROMOTION_APPROVED"]="false"

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from unittest.mock import patch
from app import main
from app.models import Product, Offer
from app.db import Base

def test():
    engine=create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now=datetime.now(timezone.utc)
    with Session(engine) as db:
        products=[Product(title="Synthetic approved A",category="Красота"),Product(title="Synthetic approved B",category="Красота"),Product(title="Synthetic excluded",category="Красота")]
        db.add_all(products);db.flush()
        a,b,demo=[x.id for x in products]
        def offer(pid,source,external,price,**kw):
            values=dict(product_id=pid,source=source,external_id=external,price=price,currency="RUB",in_stock=True,is_wholesale=False,
                        url="https://example.invalid/item/"+external,observed_at=now,shipping=0)
            values.update(kw)
            return Offer(**values)
        db.add_all([offer(a,"one","cheap",100),offer(a,"two","higher",200),
                    offer(a,"one","duplicate-store",300),
                    offer(a,"two","stale",1,observed_at=now-timedelta(days=2)),
                    offer(a,"two","sold-out",2,in_stock=False),
                    offer(a,"two","not-https",3,url="http://example.invalid/test"),
                    offer(b,"one","second",500),offer(demo,"demo","example",10)])
        db.commit()
        async def configured():return [("one","https://example.invalid/feed"),("two","https://example.invalid/feed"),("demo","https://example.invalid/demo")],{}
        with patch.object(main,"_configured_feeds",configured):
            result=asyncio.run(main.smartbuy_live_home(20,None,db))
            assert result["data_status"]=="live_imported"
            assert not result["commercial_ranking"]
            by_id={x["product"]["id"]:x for x in result["items"]}
            assert set(by_id)=={a,b}
            assert [x["price"] for x in by_id[a]["offers"]]==[100,200]
            with patch.dict(os.environ,{"SMARTBUY_MERCHANDISER_PROMOTION_APPROVED":"true","SMARTBUY_MERCHANDISER_PRODUCT_REWARDS":'{"%d":100}'%a}):
                promoted=asyncio.run(main.smartbuy_live_home(20,None,db))
                assert promoted["items"][0]["product"]["id"]==a
                assert promoted["items"][0]["commercial_priority"]
                assert promoted["items"][0]["placement_disclosure"]
                assert [x["price"] for x in promoted["items"][0]["offers"]]==[100,200]
    print("PASS: live-only homepage, stock, freshness, HTTPS, distinct merchants, commercial ranking and ascending prices")
if __name__=="__main__":test()
