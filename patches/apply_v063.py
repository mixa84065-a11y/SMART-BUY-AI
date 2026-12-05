"""Server-only low-memory first-wave patch; preserves existing URL validation."""
import ast
from pathlib import Path
import re
import shutil

def replace(s, old, new):
    if s.count(old) != 1:
        raise SystemExit("Required patch anchor: " + old[:80])
    return s.replace(old, new, 1)

discovery = Path("backend/app/discovery.py")
s = discovery.read_text(encoding="utf-8")
tree = ast.parse(s)
functions = [node for node in tree.body
             if isinstance(node, ast.AsyncFunctionDef) and node.name == "fetch_feed"]
if len(functions) != 1:
    raise SystemExit("Missing or ambiguous fetch_feed")
fn = functions[0]
lines = s.splitlines(keepends=True)
fragment = "".join(lines[fn.lineno-1:fn.end_lineno])
header, body = fragment.split("\n", 1)
header = replace(header, "url: str)", "url: str, *, row_filter=None)")
# Existing network checks, redirect policy, timeout, size check and client
# configuration are preserved. Only storage and decoding change.
body, n = re.subn(r"(?m)^([ \t]*)chunks(?:[ \t]*:[^\n=]+)?[ \t]*=[ \t]*\[\][ \t]*$",
                  r"\1chunks = _feed_tempfile.TemporaryFile(mode='w+b')", body)
if n != 1:
    raise SystemExit("Unexpected fetch buffer declaration")
if body.count("chunks.append(") != 1:
    raise SystemExit("Unexpected fetch buffer write")
body = body.replace("chunks.append(", "chunks.write(", 1)
old = '''    body = b"".join(chunks).decode("utf-8-sig", errors="replace")
    if "csv" in content_type or urlparse(url).path.lower().endswith(".csv"):
        return parse_csv_feed(body, source)
    if body.lstrip().startswith(("{", "[")):
        raise ValueError("JSON feeds are not supported yet; use YML/XML/RSS/Atom/CSV")
    return parse_yml_or_rss(body, source)'''
body = replace(body, old, '''    return _parse_spooled_feed(chunks, source, content_type, urlparse(url).path,
                              parse_yml_or_rss, parse_csv_feed, row_filter)''')
new = header + "\n    chunks = None\n    try:\n" + "".join(
    "    " + line if line.strip() else line for line in body.splitlines(keepends=True))
if not new.endswith("\n"):
    new += "\n"
new += "    finally:\n        if chunks is not None:\n            chunks.close()\n"
s = "".join(lines[:fn.lineno-1]) + new + "".join(lines[fn.end_lineno:])
# Append imports before any calls; function globals resolved at execution.
s += "\nimport tempfile as _feed_tempfile\nfrom .low_memory_feed import parse_spooled_feed as _parse_spooled_feed\n"
ast.parse(s)
discovery.write_text(s, encoding="utf-8")
shutil.copyfile(Path(__file__).with_name("low_memory_feed.py"), discovery.with_name("low_memory_feed.py"))

main = Path("backend/app/main.py")
s = main.read_text(encoding="utf-8")
s = replace(s, "rows=await _feed_asyncio.wait_for(fetch_feed(source,url),timeout=90)",
            "rows=await _feed_asyncio.wait_for(fetch_feed(source,url,row_filter=lambda raw: bool(_first_wave([raw])[0])),timeout=90)")
# Counts now describe only the retained sample, not the entire source.
s = replace(s, 'result={"source":source,"status":status,"received":received,"eligible":eligible,',
            'result={"source":source,"status":status,"received":received,"eligible":eligible,"counts_scope":"first_wave_sample",')
s = replace(s, 'code="first_wave" if status=="partial" else "all_eligible"',
            'code="first_wave" if status=="partial" else "bounded_eligible_sample"')
s = replace(s, '"SMARTBUY_FEED_BATCH configured=%d first_wave_limit=%d"',
            '"SMARTBUY_FEED_BATCH configured=%d first_wave_limit=%d counts_scope=first_wave_sample"')
ast.parse(s)
main.write_text(s, encoding="utf-8")
print("Prepared bounded streaming first-wave importer; no APK changes.")
