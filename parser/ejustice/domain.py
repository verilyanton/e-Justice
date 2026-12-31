"""Source-independent legal document models."""

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class DocumentSection:
    """A legal structural unit, such as a chapter or article."""

    heading: str
    text: str
    level: str = "section"


@dataclass
class DocumentReference:
    """A source link or a recognized citation within a legal document."""

    text: str
    url: str
    document_id: Optional[str] = None
    reference_type: str = "link"


@dataclass
class LegalDocument:
    """Normalized schema intended for search, NER, and language-model tasks."""

    document_id: str
    source_url: str
    language: str
    title: str
    document_number: Optional[str] = None
    legal_code: Optional[str] = None
    date: Optional[str] = None
    issuer: Optional[str] = None
    document_type: Optional[str] = None
    pdf_url: Optional[str] = None
    text: str = ""
    sections: List[DocumentSection] = field(default_factory=list)
    references: List[DocumentReference] = field(default_factory=list)
    markdown: str = ""
    search_text: str = ""
    ner_text: str = ""
    llm_chunks: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Return the stable JSON-facing document schema."""
        return {
            "schema_version": "1.0",
            "source": {
                "provider": "legis.md",
                "url": self.source_url,
                "document_id": self.document_id,
                "language": self.language,
                "pdf_url": self.pdf_url,
            },
            "metadata": {
                "title": self.title,
                "document_number": self.document_number,
                "legal_code": self.legal_code,
                "date": self.date,
                "issuer": self.issuer,
                "document_type": self.document_type,
            },
            "text": self.text,
            "sections": [asdict(section) for section in self.sections],
            "references": [asdict(reference) for reference in self.references],
            "markdown": self.markdown,
            "search_text": self.search_text,
            "ner_text": self.ner_text,
            "llm_chunks": self.llm_chunks,
        }
