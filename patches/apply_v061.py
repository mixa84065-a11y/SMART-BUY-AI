"""Live-only catalog and safe importer fixes, applied last to the generated source."""
from pathlib import Path
import argparse
import re

def replace(s,old,new):
    if s.count(old)!=1:
        raise SystemExit("Required patch anchor missing or ambiguous: "+old[:80])
    return s.replace(old,new,1)

def backend():
    path=Path("backend/app/main.py")
    s=path.read_text(encoding="utf-8")
    # Provider exceptions may contain a private export URL. Never return it to users.
    s=replace(s,'            note = str(exc)[:240]\n','            db.rollback()\n            note = "Не удалось обновить источник; проверьте доступность и формат фида."\n')
    s=replace(s,'"note": str(exc)[:200]','"note": "Не удалось получить реестр фидов"')
    # Preserve the existing importer, middleware, source registrations and schema.
    s+=r'''

# SMARTBUY_LIVE_HOME_V061
from datetime import datetime as _home_datetime, timedelta as _home_timedelta, timezone as _home_timezone
import os as _home_os
import json as _home_json
import math as _home_math
from urllib.parse import urlsplit as _home_urlsplit

def _home_https(value):
    try:
        p=_home_urlsplit(value or "")
        return p.scheme=="https" and bool(p.hostname) and not p.username and not p.password
    except (ValueError,TypeError):
        return False

def _home_reward_priorities():
    # Reviewed product-level commercial scores only; no inferred commissions.
    # Default off until actual rates and promotion permissions have been reviewed.
    if _home_os.getenv("SMARTBUY_MERCHANDISER_PROMOTION_APPROVED","").lower()!="true":
        return {}
    try:
        raw=_home_os.getenv("SMARTBUY_MERCHANDISER_PRODUCT_REWARDS","{}")
        if len(raw)>100000:return {}
        values=_home_json.loads(raw)
        if not isinstance(values,dict):return {}
        return {int(k):float(v) for k,v in values.items()
                if k.isdecimal() and len(k)<=12 and type(v) in (int,float)
                and 0<v<=1000000 and _home_math.isfinite(v)}
    except (ValueError,TypeError,OverflowError):
        return {}

@app.get("/v1/catalog/home")
async def smartbuy_live_home(limit: int=Query(default=20,ge=1,le=50),
                             category: str|None=Query(default=None,max_length=100),
                             db: Session=Depends(get_db)):
    """Read-only homepage from actual imported retail offers, never seed/demo data."""
    feeds,_=await _configured_feeds()
    approved={source for source,_ in feeds if source and source.casefold() not in {"demo","test","sample","mock"}}
    if not approved:return {"items":[],"data_status":"awaiting_sources","commercial_ranking":False}
    cutoff=_home_datetime.now(_home_timezone.utc)-_home_timedelta(hours=24)
    now=_home_datetime.now(_home_timezone.utc)
    eligible=(Offer.source.in_(approved),Offer.in_stock==True,Offer.is_wholesale==False,
              Offer.currency=="RUB",Offer.price>0,Offer.observed_at>=cutoff,Offer.observed_at<=now,
              Offer.url.is_not(None))
    priorities=_home_reward_priorities()
    stmt=select(Product).join(Offer).where(*eligible).distinct()
    if category and category!="Все":
        stmt=stmt.where(Product.category.ilike(category))
    # Consider recently imported product IDs plus any explicitly prioritized IDs.
    candidates=list(db.scalars(stmt.order_by(Product.id.desc()).limit(150)))
    if priorities:
        extra=list(db.scalars(stmt.where(Product.id.in_(list(priorities)[:500])).order_by(Product.id.desc()).limit(150)))
        candidates=list({p.id:p for p in candidates+extra}.values())
    cards=[]
    for product in candidates:
        rows=list(db.scalars(select(Offer).where(Offer.product_id==product.id,*eligible)))
        by_store={}
        for offer in rows:
            if not _home_https(offer.url) or not _home_math.isfinite(offer.price) or (offer.shipping is not None and (not _home_math.isfinite(offer.shipping) or offer.shipping<0)):continue
            total=offer.price+(offer.shipping or 0)
            previous=by_store.get(offer.source)
            if previous is None or (total,offer.id)<(previous.price+(previous.shipping or 0),previous.id):
                by_store[offer.source]=offer
        ordered=sorted(by_store.values(),key=lambda o:(o.price+(o.shipping or 0),o.id))
        if not ordered:continue
        offers=[]
        for offer in ordered:
            item=OfferOut.model_validate(offer).model_dump(mode="json")
            item["total_price"]=offer.price+(offer.shipping or 0)
            item["age_seconds"]=max(0,int(now.timestamp()-offer.observed_at.timestamp()))
            offers.append(item)
        score=priorities.get(product.id,0)
        cards.append((score,product.id,{"product":ProductOut.model_validate(product).model_dump(mode="json"),
                       "offers":offers,"commercial_priority":score>0,
                       "placement_disclosure":"Партнёрское продвижение" if score>0 else None}))
    cards.sort(key=lambda c:(-c[0],-c[1]))
    items=[x[2] for x in cards[:limit]]
    return {"items":items,"data_status":"live_imported" if items else "awaiting_products",
            "commercial_ranking":any(x["commercial_priority"] for x in items),
            "notice":"Цены из импортированных источников, время получения не гарантирует наличие в магазине. Проверьте стоимость и доставку у продавца."}
'''
    path.write_text(s,encoding="utf-8")

def android():
    path=Path("app/src/main/java/com/smartbuy/ai/MainActivity.java")
    s=path.read_text(encoding="utf-8")
    # Replace seed altogether: no bundled demonstration products in the release.
    start=s.index("    void seed(){")
    end=s.index("    void header(){",start)
    s=s[:start]+"    void seed(){ products.clear(); }\n"+s[end:]
    old='''        content.addView(section("Выгодные предложения"));
        for(Product product:products){if(activeCategory.equals("Все")||product.category.equals(activeCategory))productCard(product);}
        content.addView(note("Важно","Демо-цены показываются только как пример интерфейса. Реальные предложения появятся после подключения и проверки товарных источников."));
'''
    s=replace(s,old,'''        content.addView(section("Рекомендуемые товары"));
        loadLiveHomepage();
''')
    # Keep the existing renderer for real search results and product details.
    # The attached marker prevents a late response from writing into another screen.
    anchor="    void renderCategory(String category){"
    method=r'''    void loadLiveHomepage(){
        TextView marker=txt("Загружаем реальные предложения…",12,MUTED,false);
        content.addView(marker);
        final String category=activeCategory;
        String configured=prefs.getString("api_base_url",DEFAULT_API_BASE).trim();
        if(configured.isEmpty())configured=DEFAULT_API_BASE;
        final String server=configured.replaceAll("/+$","");
        new Thread(()->{
            HttpURLConnection c=null;
            try{
                if(!safeOfferUrl(server))throw new Exception("Invalid server");
                String address=server+"/v1/catalog/home?limit=20";
                if(!"Все".equals(category))address+="&category="+java.net.URLEncoder.encode(category,"UTF-8");
                c=(HttpURLConnection)new URL(address).openConnection();
                c.setConnectTimeout(12000);c.setReadTimeout(60000);c.setInstanceFollowRedirects(false);
                c.setRequestProperty("Accept","application/json");
                if(c.getResponseCode()!=200)throw new Exception("HTTP error");
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                try(InputStream in=c.getInputStream()){byte[] chunk=new byte[4096];int n;while((n=in.read(chunk))!=-1){if(out.size()+n>2*1024*1024)throw new Exception("Response too large");out.write(chunk,0,n);}}
                JSONObject data=new JSONObject(out.toString("UTF-8"));
                JSONArray items=data.optJSONArray("items");
                runOnUiThread(()->{
                    if(marker.getParent()!=content||!"Главная".equals(activeNav)||!category.equals(activeCategory))return;
                    if(items==null||items.length()==0){marker.setText("Проверенных предложений пока нет. Каталог пополняется из подключённых источников.");return;}
                    content.removeView(marker);
                    for(int i=0;i<items.length();i++){
                        JSONObject item=items.optJSONObject(i);if(item==null)continue;
                        JSONObject product=item.optJSONObject("product");JSONArray offers=item.optJSONArray("offers");
                        if(product==null||offers==null||offers.length()==0)continue;
                        if(item.optBoolean("commercial_priority",false))content.addView(txt("Партнёрское продвижение",10,GOLD,true));
                        addDiscoveryProductCard(product,offers,server);
                    }
                });
            }catch(Exception ex){
                runOnUiThread(()->{if(marker.getParent()==content)marker.setText("Реальный каталог временно недоступен. Повторите позже.");});
            }finally{if(c!=null)c.disconnect();}
        }).start();
    }
'''
    s=replace(s,anchor,method+anchor)
    if "products.add(new Product(" in s:raise SystemExit("Demo products remain in Android source")
    path.write_text(s,encoding="utf-8")
    gradle=Path("app/build.gradle")
    g=gradle.read_text(encoding="utf-8")
    g=replace(g,"versionCode 24","versionCode 25")
    g=replace(g,"versionName '0.6.4'","versionName '0.6.5'")
    gradle.write_text(g,encoding="utf-8")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--backend",action="store_true")
    p.add_argument("--android",action="store_true")
    a=p.parse_args()
    if not (a.backend or a.android):p.error("Select target")
    if a.backend:backend()
    if a.android:android()
