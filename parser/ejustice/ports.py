"""Ports defining the boundaries of document preprocessing."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class SourceDocument:
    document_id: str
    language: str
    url: str
    html: str


class DocumentSource(Protocol):
    """Retrieves a source document without prescribing its transport."""

    def fetch(self, document_id: str, language: str) -> SourceDocument:
        ...


class DocumentParser(Protocol):
    """Converts a retrieved source document into the domain schema."""

    def parse(self, source: SourceDocument):
        ...
