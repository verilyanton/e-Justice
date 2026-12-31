"""CLI for converting a legis.md document to JSON or linked Markdown."""

import argparse
import json
import sys
from typing import Optional

from .ejustice.adapters.legis_md import LegisMdHtmlParser, LegisMdSource
from .ejustice.application import PreprocessDocument
from .ejustice.domain import LegalDocument
from .ejustice.ports import DocumentParser, DocumentSource


def preprocess_legis_document(
    document_id: str = "154104",
    language: str = "ro",
    source: Optional[DocumentSource] = None,
    parser: Optional[DocumentParser] = None,
) -> LegalDocument:
    """Fetch and preprocess one legis.md document for search and NLP."""
    use_case = PreprocessDocument(
        source if source is not None else LegisMdSource(),
        parser if parser is not None else LegisMdHtmlParser(),
    )
    return use_case.execute(document_id, language)


def main(argv=None):
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument("--doc-id", default="154104")
    argument_parser.add_argument("--language", default="ro")
    argument_parser.add_argument("--format", choices=("json", "markdown"), default="json")
    argument_parser.add_argument("--output", help="Write output to a file instead of stdout")
    args = argument_parser.parse_args(argv)

    document = preprocess_legis_document(args.doc_id, args.language)
    output = (document.markdown if args.format == "markdown"
              else json.dumps(document.to_dict(), ensure_ascii=False, indent=2))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as output_file:
            output_file.write(output + "\n")
    else:
        sys.stdout.write(output + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
