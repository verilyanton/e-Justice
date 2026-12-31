"""Application use case for fetching and preprocessing legal documents."""

from .ports import DocumentParser, DocumentSource


class PreprocessDocument:
    """Coordinates source retrieval and source-specific parsing."""

    def __init__(self, source: DocumentSource, parser: DocumentParser):
        self.source = source
        self.parser = parser

    def execute(self, document_id: str, language: str = "ro"):
        source_document = self.source.fetch(document_id, language)
        return self.parser.parse(source_document)
