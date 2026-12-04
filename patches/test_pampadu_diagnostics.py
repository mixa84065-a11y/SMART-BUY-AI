"""Exercise generated startup-import wrapper with synthetic secrets and no network."""
import asyncio
import contextlib
import io
import logging
import os
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

PATCH=Path(__file__).resolve().with_name("apply_v060.py")
class App:
    def get(self,*a,**kw): return lambda f:f
    def on_event(self,*a,**kw): return lambda f:f

def main():
    fake="https://example.invalid/feed?token=FAKE_TEST_SECRET"
    with tempfile.TemporaryDirectory() as tmp:
        old=os.getcwd()
        try:
            os.chdir(tmp)
            path=Path("backend/app/main.py")
            path.parent.mkdir(parents=True)
            path.write_text("",encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                runpy.run_path(str(PATCH))
            ns={"app":App(),"settings":SimpleNamespace(public_feed_urls=""),"get_db":lambda:iter([object()])}
            logs=io.StringIO()
            handler=logging.StreamHandler(logs)
            logger=logging.getLogger("smartbuy.feed_import")
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            try:
                with patch.dict(os.environ,{"PAMPADU_AUTO_IMPORT_ON_STARTUP":"true"},clear=True):
                    exec(compile(path.read_text(encoding="utf-8"),str(path),"exec"),ns)
                    ns["_refresh_configured_feeds"]=lambda db:{"url":fake,"configured":1,"imported":3}
                    asyncio.run(ns["_smartbuy_pampadu_import_worker"]())
                    result=asyncio.run(ns["smartbuy_feed_import_status"]())
                    assert result["status"]=="completed"
                    assert set(result)=={"status","started_at","finished_at","configured","imported"}
                    assert result["configured"]==1 and result["imported"]==3
                    def broken(db):raise RuntimeError(fake)
                    ns["_refresh_configured_feeds"]=broken
                    asyncio.run(ns["_smartbuy_pampadu_import_worker"]())
                    result=asyncio.run(ns["smartbuy_feed_import_status"]())
                    assert result["status"]=="error"
                    assert result["imported"] is None
                    assert "FAKE_TEST_SECRET" not in repr(result)+logs.getvalue()+repr(ns["_SMARTBUY_FEED_IMPORT_STATE"])
            finally:
                logger.removeHandler(handler)
        finally:
            os.chdir(old)
    print("PASS: synthetic secret absent from wrapper diagnostics and public status")

if __name__=="__main__":main()
