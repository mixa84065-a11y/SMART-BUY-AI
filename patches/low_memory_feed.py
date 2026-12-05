"""Bounded YML first-wave parser. Network/security checks remain in discovery.py."""
from xml.parsers import expat
from xml.etree import ElementTree as ET

SMALL_LIMIT = 2 * 1024 * 1024
MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 101
MAX_CATEGORIES = 10000
MAX_OFFER_CHARS = 128 * 1024

def _local(name):
    return name.rsplit("}", 1)[-1]

def _et_name(name):
    return "{" + name if "}" in name else name

class _NotYml(Exception):
    pass

def _stream_yml(file, source, parse_xml, row_filter):
    """Retain at most 101 distinct eligible rows, no full document tree."""
    rows, seen, categories, stack = [], set(), {}, []
    builder = None
    category = None
    category_chars = 0
    offer_chars = offer_nodes = offer_depth = 0
    parser = expat.ParserCreate(namespace_separator="}")
    def doctype(name, sysid, pubid, internal):
        if name != "yml_catalog" or sysid or pubid or internal:
            raise ValueError("Unsafe XML declaration")
    def forbidden(*args):
        raise ValueError("Unsafe XML entity")
    def start(name, attrs):
        nonlocal builder, category, category_chars, offer_chars, offer_nodes, offer_depth
        tag = _local(name)
        if not stack and tag != "yml_catalog":
            raise _NotYml()
        if len(stack) >= 64 or len(attrs) > 100:
            raise ValueError("XML nesting or attribute limit")
        parent = stack[-1] if stack else ""
        stack.append(tag)
        if tag == "category" and parent == "categories":
            if category is not None or len(categories) >= MAX_CATEGORIES:
                raise ValueError("Category limit")
            ident = attrs.get("id", "")
            if len(ident) > 180:
                raise ValueError("Category ID limit")
            category = [ident, []]
            category_chars = 0
        if tag == "offer" and parent == "offers" and len(rows) < MAX_ROWS:
            if builder is not None:
                raise ValueError("Nested offer")
            builder = ET.TreeBuilder()
            offer_chars = offer_nodes = 0
            offer_depth = len(stack)
        if builder is not None:
            offer_nodes += 1
            offer_chars += len(name) + sum(len(k)+len(v) for k,v in attrs.items())
            if offer_nodes > 2000 or offer_chars > MAX_OFFER_CHARS:
                raise ValueError("Offer size limit")
            builder.start(_et_name(name), {_et_name(k):v for k,v in attrs.items()})
    def data(text):
        nonlocal offer_chars, category_chars
        if builder is not None:
            offer_chars += len(text)
            if offer_chars > MAX_OFFER_CHARS:
                raise ValueError("Offer text limit")
            builder.data(text)
        if category is not None:
            category_chars += len(text)
            if category_chars > 512:
                raise ValueError("Category text limit")
            category[1].append(text)
    def end(name):
        nonlocal builder, category
        tag = _local(name)
        if builder is not None:
            builder.end(_et_name(name))
            if len(stack) == offer_depth:
                element = builder.close()
                builder = None
                # Reuse the existing offer interpretation, including shipping,
                # stock and wholesale flags. Resolve category from bounded map.
                category_id = next((child.text for child in element.iter()
                                    if _local(child.tag) == "categoryId"), None)
                raw = "<yml_catalog><shop><offers>" + ET.tostring(element, encoding="unicode") + "</offers></shop></yml_catalog>"
                for row in parse_xml(raw, source):
                    if category_id in categories:
                        row["category"] = categories[category_id]
                    ident = row.get("external_id")
                    if not ident or ident in seen:
                        continue
                    if row_filter is not None and not row_filter(row):
                        continue
                    # Keep no more than 101 offers, including a partial-wave sentinel.
                    # Bound even the sum of retained per-offer text.
                    seen.add(ident)
                    rows.append(row)
                    if len(rows) >= MAX_ROWS:
                        break
        if category is not None and tag == "category":
            ident, pieces = category
            if ident:
                categories[ident] = "".join(pieces).strip()
            category = None
        stack.pop()
    parser.StartDoctypeDeclHandler = doctype
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = data
    size = 0
    while True:
        chunk = file.read(32768)
        size += len(chunk)
        if size > MAX_BYTES:
            raise ValueError("Feed exceeds bounded size")
        parser.Parse(chunk, not chunk)
        if not chunk:
            break
    return rows

def parse_spooled_feed(file, source, content_type, url_path, parse_xml, parse_csv, row_filter=None):
    """YML uses streaming parse; smaller other formats use the old safe parser."""
    file.seek(0, 2)
    size = file.tell()
    if size > MAX_BYTES:
        raise ValueError("Feed exceeds bounded size")
    file.seek(0)
    if "csv" not in content_type and not url_path.lower().endswith(".csv"):
        try:
            return _stream_yml(file, source, parse_xml, row_filter)
        except _NotYml:
            pass
    if size > SMALL_LIMIT:
        raise ValueError("Non-YML feed exceeds bounded fallback size")
    file.seek(0)
    body = file.read(SMALL_LIMIT + 1).decode("utf-8-sig", errors="replace")
    if body.lstrip().startswith(("{", "[")):
        raise ValueError("JSON feeds are not supported")
    if "csv" in content_type or url_path.lower().endswith(".csv"):
        candidates = parse_csv(body, source)
    else:
        candidates = parse_xml(body, source)
    result, seen = [], set()
    for row in candidates:
        ident = row.get("external_id")
        if not ident or ident in seen or (row_filter is not None and not row_filter(row)):
            continue
        seen.add(ident)
        result.append(row)
        if len(result) >= MAX_ROWS:
            break
    return result
