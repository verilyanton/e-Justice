import json
import unittest

from parser.ejustice.adapters.legis_md import LegisMdHtmlParser
from parser.ejustice.application import PreprocessDocument
from parser.ejustice.ports import SourceDocument


SAMPLE_HTML = """
<html><head><title>Legea nr. 100</title></head><body>
<main id="document-content">
  <h1>Legea nr. 100 din 1 ianuarie 2020</h1>
  <p>Emitent: Parlamentul</p>
  <h2>Articolul 1. Obiectul legii</h2>
  <p>Prezenta lege stabilește cadrul juridic.
     <a href="/cautare/getResults?doc_id=123&lang=ro">Codul civil</a>.</p>
  <p><a href="javascript:alert(1)">Unsafe link</a></p>
  <h2>Articolul 2. Scop</h2>
  <p>Legea se aplică în Republica Moldova.</p>
</main>
</body></html>
"""


class FakeSource:
    def fetch(self, document_id, language):
        return SourceDocument(
            document_id, language,
            "https://www.legis.md/cautare/getResults?doc_id={}&lang={}".format(
                document_id, language
            ),
            SAMPLE_HTML,
        )


class LegisMdPreprocessorTests(unittest.TestCase):
    def test_builds_nlp_and_search_schema_with_linked_markdown(self):
        document = PreprocessDocument(FakeSource(), LegisMdHtmlParser()).execute("149970")
        result = document.to_dict()

        self.assertEqual(result["source"]["document_id"], "149970")
        self.assertEqual(result["metadata"]["title"], "Legea nr. 100 din 1 ianuarie 2020")
        self.assertIn("Articolul 1", result["text"])
        self.assertIn("Legea nr. 100", result["search_text"])
        self.assertEqual(result["ner_text"], result["text"])
        self.assertTrue(result["llm_chunks"])
        self.assertIn("[Codul civil](https://www.legis.md/cautare/getResults?doc_id=123&lang=ro)",
                      result["markdown"])
        self.assertIn("Unsafe link", result["markdown"])
        self.assertNotIn("[Unsafe link](", result["markdown"])
        self.assertEqual(result["references"][0]["document_id"], "123")
        self.assertTrue(any(section["level"] == "articolul"
                            for section in result["sections"]))
        json.dumps(result, ensure_ascii=False)

    def test_fetch_port_validates_document_id_before_network_access(self):
        from parser.ejustice.adapters.legis_md import LegisMdSource

        with self.assertRaises(ValueError):
            LegisMdSource().fetch("../149970", "ro")


if __name__ == "__main__":
    unittest.main()
