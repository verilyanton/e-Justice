import json
import unittest

from parser.ejustice.adapters.legis_md import LegisMdHtmlParser
from parser.ejustice.application import PreprocessDocument
from parser.ejustice.ports import SourceDocument
from parser.preprocess_legis import preprocess_legis_document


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

LEGIS_MD_PAGE_HTML = """
<html><head><title>LP439/1995</title></head><body>
<a href="/cautare/downloadpdf_act/154104">Fişa</a>
<a href="/cautare/downloadpdf/154104">Pdf</a>
<div id="contentdoc" class="doc">
  <div class="docx">
    <h4>Republica Moldova</h4>
    <h4>PARLAMENTUL</h4>
    <h4>LEGE Nr. 439<br>din 27-04-1995</h4>
    <h4>regnului animal</h4>
    <h4>Publicat : 09-11-1995 în Monitorul Oficial Nr. 62-63 art. 688</h4>
    <p>Parlamentul adoptă prezenta lege.</p>
    <p>Titlul I</p>
    <p>DISPOZIŢII GENERALE</p>
    <p>Articolul 1. Domeniul de acţiune a legii</p>
    <p>Prezenta lege stabilește cadrul juridic pentru protecția regnului animal.</p>
    <p>MODIFICAT</p>
    <p><a href="/cautare/getResults?doc_id=154098&amp;lang=ro">
      LP53 din 09.04.26
    </a></p>
  </div>
</div>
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

    def test_parses_actual_legis_layout_into_search_ner_and_llm_fields(self):
        source = SourceDocument(
            "154104",
            "ro",
            "https://www.legis.md/cautare/getResults?doc_id=154104&lang=ro",
            LEGIS_MD_PAGE_HTML,
        )
        document = LegisMdHtmlParser().parse(source)
        result = document.to_dict()

        self.assertEqual(document.title, "regnului animal")
        self.assertEqual(document.document_type, "LEGE")
        self.assertEqual(document.document_number, "439")
        self.assertEqual(document.legal_code, "LP439/1995")
        self.assertEqual(document.date, "1995-04-27")
        self.assertEqual(document.issuer, "PARLAMENTUL")
        self.assertEqual(document.pdf_url,
                         "https://www.legis.md/cautare/downloadpdf/154104")
        self.assertIn("Articolul 1.", document.text)
        self.assertIn("Prezenta lege stabilește", document.ner_text)
        self.assertIn("regnului animal", document.search_text)
        self.assertIn("LP439/1995", document.search_text)
        self.assertTrue(any(section.heading.startswith("Articolul 1.")
                            for section in document.sections))
        reference = next(item for item in result["references"]
                         if item["document_id"] == "154098")
        self.assertEqual(reference["reference_type"], "legislation")
        self.assertIn("154098", document.markdown)
        self.assertTrue(document.llm_chunks)
        self.assertTrue(all(len(chunk) <= 1800 for chunk in document.llm_chunks))

    def test_public_preprocessing_function_accepts_injected_ports(self):
        document = preprocess_legis_document(
            "149970", source=FakeSource(), parser=LegisMdHtmlParser()
        )

        self.assertEqual(document.document_id, "149970")
        self.assertTrue(document.search_text)
        self.assertTrue(document.ner_text)


if __name__ == "__main__":
    unittest.main()
