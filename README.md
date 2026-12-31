# e-Justice
Source code and parsed data for e-Justice project

The original website of the project used to be located at https://e-justice.science/

## Legal document preprocessing

The `parser/ejustice` package starts a hexagonal Python architecture without
changing the existing legacy parser scripts:

- `domain.py` defines the source-independent legal document schema.
- `ports.py` defines the document retrieval and parsing boundaries.
- `application.py` coordinates the preprocessing use case.
- `adapters/legis_md.py` fetches and parses legis.md HTML.

The output includes document metadata, normalized text, article/section units,
source links, linked Markdown, search and NER text, and bounded LLM chunks. Run
the example document through the live adapter with:

```sh
python -m parser.preprocess_legis --doc-id 149970 --language ro
python -m parser.preprocess_legis --doc-id 149970 --format markdown
```

Use `--output path` to write the result to a file. The JSON schema is versioned
and keeps source metadata separate from document metadata. The `tests` suite
uses an offline HTML fixture:

```sh
python -m unittest discover -s tests
```
