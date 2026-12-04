"""Server-only bounded first-wave feed recovery. No provider URLs in source."""
from pathlib import Path

def replace(s,old,new):
    if s.count(old)!=1:raise SystemExit("Required patch anchor: "+old[:100])
    return s.replace(old,new,1)

discovery=Path("backend/app/discovery.py")
s=discovery.read_text(encoding="utf-8")
s=replace(s,"MAX_FEED_BYTES = 8 * 1024 * 1024","MAX_FEED_BYTES = 64 * 1024 * 1024")
s=replace(s,"    upper = xml_text[:200_000].upper()",'''    # Strip only the inert standard declaration. External/internal DTDs stay prohibited.
    xml_text = re.sub(r"<!DOCTYPE\s+yml_catalog\s*>", "", xml_text, count=1)
    upper = xml_text.upper()''')
s=s.replace("Feed is larger than 8 MB","Feed is larger than 64 MB")
s=replace(s,"async with httpx.AsyncClient(timeout=timeout, follow_redirects=False,","async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False,")
discovery.write_text(s,encoding="utf-8")

main=Path("backend/app/main.py")
s=main.read_text(encoding="utf-8")
start=s.index("async def _refresh_configured_feeds(db: Session, force: bool = False):")
end=s.index('\n@app.middleware("http")',start)
s=s[:start]+r'''# SMARTBUY_BOUNDED_MULTI_FEED_V062
import asyncio as _feed_asyncio
import logging as _feed_logging
import threading as _feed_threading
import re as _feed_re
import math as _feed_math
from datetime import datetime as _feed_datetime, timezone as _feed_timezone
from urllib.parse import urlsplit as _feed_urlsplit
from .schemas import FeedOfferIn
from pydantic import ValidationError as _FeedValidationError
from sqlalchemy.exc import SQLAlchemyError as _FeedDatabaseError

_feed_mutex=_feed_threading.Lock()
_feed_log=_feed_logging.getLogger("uvicorn.error")
# Prevent HTTP client info logging from disclosing private feed export URLs.
_feed_logging.getLogger("httpx").setLevel(_feed_logging.WARNING)
_feed_logging.getLogger("httpcore").setLevel(_feed_logging.WARNING)
FIRST_WAVE_LIMIT=100
FEED_BATCH_SIZE=20

def _public_product_url(value):
    try:
        p=_feed_urlsplit(value or "")
        return p.scheme=="https" and bool(p.hostname) and not p.username and not p.password and not p.path.startswith("/feeds/api/user-feeds/")
    except (ValueError,TypeError):
        return False

def _first_wave(rows):
    selected=[];seen=set();eligible=0
    for raw in rows:
        try:
            if not isinstance(raw,dict):continue
            row=dict(raw)
            if str(row.get("currency","")).upper()=="RUR":row["currency"]="RUB"
            offer=FeedOfferIn.model_validate(row)
            if offer.external_id in seen:continue
            if (offer.currency.upper()!="RUB" or offer.in_stock is not True or offer.is_wholesale
                or not _feed_math.isfinite(offer.price) or offer.price<=0
                or not _public_product_url(offer.url)):continue
            if offer.shipping is not None and not _feed_math.isfinite(offer.shipping):continue
            if offer.image_url and not _public_product_url(offer.image_url):offer.image_url=None
            seen.add(offer.external_id);eligible+=1
            if len(selected)<FIRST_WAVE_LIMIT:selected.append(offer)
        except (_FeedValidationError,ValueError,TypeError,OverflowError):
            continue
    return selected,eligible

async def _refresh_configured_feeds(db: Session, force: bool = False):
    # This first recovery wave is deliberately bounded per store. A partial result
    # never claims the entire catalogue has been imported.
    if not _feed_mutex.acquire(blocking=False):
        return {"configured":0,"imported":0,"results":[],"note":"Обновление уже выполняется"}
    try:
        feeds,registry_status=await _configured_feeds()
        feeds=list(dict(feeds).items())
        _feed_log.info("SMARTBUY_FEED_BATCH configured=%d first_wave_limit=%d",len(feeds),FIRST_WAVE_LIMIT)
        total=0;results=[];seen_urls=set()
        for source,url in feeds:
            if not _feed_re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,79}",source):
                continue
            if url in seen_urls:
                results.append({"source":source,"status":"duplicate_url","imported":0})
                continue
            seen_urls.add(url)
            cached=_feed_cache_state(source,time.monotonic(),force)
            if cached is not None:
                results.append(cached);continue
            imported=eligible=received=0;status="error";code="unknown"
            try:
                rows=await _feed_asyncio.wait_for(fetch_feed(source,url),timeout=90)
                received=len(rows)
                selected,eligible=_first_wave(rows)
                del rows
                if not selected:
                    status="empty";code="no_eligible_rows"
                else:
                    for offset in range(0,len(selected),FEED_BATCH_SIZE):
                        batch=selected[offset:offset+FEED_BATCH_SIZE]
                        result=import_partner_feed(FeedImportIn(source=source,offers=batch),db)
                        imported+=result["created_offers"]+result["updated_offers"]
                    status="partial" if eligible>len(selected) else "ok"
                    code="first_wave" if status=="partial" else "all_eligible"
            except TimeoutError:
                db.rollback();code="fetch_timeout"
            except _FeedDatabaseError:
                db.rollback();code="database_error"
            except _FeedValidationError:
                db.rollback();code="validation_error"
            except Exception:
                db.rollback();code="feed_or_import_error"
            total+=imported
            _feed_refresh_state[source]=(time.monotonic(),status,code)
            result={"source":source,"status":status,"received":received,"eligible":eligible,
                    "imported":imported,"code":code}
            results.append(result)
            _feed_log.info("SMARTBUY_FEED_RESULT source=%s status=%s received=%d eligible=%d imported=%d code=%s",
                           source,status,received,eligible,imported,code)
        return {"configured":len(feeds),"imported":total,"results":results,"registry":registry_status}
    finally:
        _feed_mutex.release()

'''+s[end:]
# Search requests read persisted rows rather than starting duplicate full imports.
s=replace(s,"    refresh = await _refresh_configured_feeds(db)\n",'''    configured,registry=await _configured_feeds()
    refresh={"configured":len(configured),"imported":0,"results":[],"registry":registry,
             "note":"Поиск по сохранённому каталогу; обновление выполняется отдельно."}
''')
# Record successful re-observation, not a fictional merchant publication timestamp.
s=replace(s,'            updated_offers += 1\n','            offer.observed_at = _feed_datetime.now(_feed_timezone.utc)\n            updated_offers += 1\n')
s=replace(s,'        ("dogeat", "PAMPADU_DOGEAT_FEED_URL"),','        ("dogeat", "PAMPADU_DOGEAT_FEED_URL"),\n        ("staraya_ferma", "PAMPADU_STARAYA_FERMA_FEED_URL"),')
# Do not cancel a full multi-merchant run at 55 seconds. Each download has its own deadline.
s=replace(s,"result = await _smartbuy_asyncio.wait_for(result, timeout=55)","result = await result")
# Run startup refresh in a dedicated thread with its own DB session/event loop.
s=replace(s,"_SMARTBUY_IMPORT_TASK = _smartbuy_asyncio.create_task(_smartbuy_pampadu_import_worker())",
          "_SMARTBUY_IMPORT_TASK = _smartbuy_asyncio.create_task(_smartbuy_asyncio.to_thread(lambda: _smartbuy_asyncio.run(_smartbuy_pampadu_import_worker())))")
main.write_text(s,encoding="utf-8")
print("Prepared bounded multi-source first wave; no APK changes.")
