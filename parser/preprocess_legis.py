"""CLI for converting a legis.md document to JSON or linked Markdown."""

import argparse
import json
import sys

from .ejustice.adapters.legis_md import LegisMdHtmlParser, LegisMdSource
from .ejustice.application import PreprocessDocument


def main(argv=None):
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument("--doc-id", default="149970")
    argument_parser.add_argument("--language", default="ro")
    argument_parser.add_argument("--format", choices=("json", "markdown"), default="json")
    argument_parser.add_argument("--output", help="Write output to a file instead of stdout")
    args = argument_parser.parse_args(argv)

    use_case = PreprocessDocument(LegisMdSource(), LegisMdHtmlParser())
    document = use_case.execute(args.doc_id, args.language)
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
