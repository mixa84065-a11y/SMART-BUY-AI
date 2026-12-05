import io
import tempfile
import unittest
from xml.etree import ElementTree as ET
from patches.low_memory_feed import parse_spooled_feed, MAX_ROWS

def xml_rows(xml, source):
    node = ET.fromstring(xml).find(".//offer")
    return [{"external_id":node.attrib["id"], "title":node.findtext("name"),
             "price":float(node.findtext("price")), "category":node.findtext("categoryId")}]

def no_csv(*args):
    raise AssertionError("Unexpected fallback")

def parse(data, predicate=None):
    return parse_spooled_feed(io.BytesIO(data), "test", "text/xml", "/feed", xml_rows, no_csv, predicate)

class StreamTests(unittest.TestCase):
    def test_large_file_and_first_wave(self):
        # Build on disk, not a huge in-memory fixture.
        with tempfile.TemporaryFile() as f:
            f.write(b'<?xml version="1.0"?><!DOCTYPE yml_catalog><yml_catalog><shop><categories><category id="10">Books</category></categories><offers>')
            for i in range(30000):
                f.write(f'<offer id="{i}"><name>{"a"*1024}</name><price>100</price><categoryId>10</categoryId></offer>'.encode())
            f.write(b"</offers></shop></yml_catalog>")
            self.assertGreater(f.tell(), 30*1024*1024)
            rows = parse_spooled_feed(f, "test", "text/xml", "/feed", xml_rows, no_csv)
        self.assertEqual(len(rows), MAX_ROWS)
        self.assertEqual(rows[0]["category"], "Books")
        self.assertEqual(rows[-1]["external_id"], "100")

    def test_filter_and_duplicate(self):
        rows = parse(b'<yml_catalog><shop><offers><offer id="1"><name>Bad</name><price>0</price></offer><offer id="1"><name>Good</name><price>2</price></offer><offer id="1"><name>Dup</name><price>3</price></offer></offers></shop></yml_catalog>', lambda r:r["price"]>0)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Good")

    def test_entity_and_external_declaration_rejected(self):
        for d in [b'<!DOCTYPE yml_catalog [<!ENTITY x "x">]>', b'<!DOCTYPE yml_catalog SYSTEM "https://example.test/x">']:
            with self.assertRaises(ValueError):
                parse(d+b'<yml_catalog/>')

    def test_oversized_offer_rejected(self):
        with self.assertRaises(ValueError):
            parse(b'<yml_catalog><shop><offers><offer id="x"><name>'+b'a'*140000+b'</name><price>1</price></offer></offers></shop></yml_catalog>')

    def test_malformed_suffix_not_silently_accepted(self):
        with self.assertRaises(Exception):
            parse(b'<yml_catalog><shop><offers><offer id="1"><name>Good</name><price>2</price></offer></offers></shop></wrong>')

if __name__ == "__main__":
    unittest.main()
