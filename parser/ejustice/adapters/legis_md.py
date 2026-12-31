"""HTTP and HTML adapter for documents published by legis.md."""

import re
from html.parser import HTMLParser
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

from ..domain import DocumentReference, DocumentSection, LegalDocument
from ..ports import SourceDocument


BASE_URL = "https://www.legis.md/cautare/getResults"
_BLOCK_TAGS = {
    "blockquote", "dd", "dt", "h1", "h2", "h3", "h4", "h5", "h6",
    "li", "p", "pre", "td", "th",
}
_SKIP_TAGS = {"script", "style", "noscript", "svg"}
_STRUCTURE = re.compile(
    r"^(?P<kind>Articol(?:ul)?|Art\.?|Capitolul|Titlul|Sec[țţ]iunea|"
    r"Partea)\s*(?P<number>[IVXLCDM]+|[0-9]+(?:[.-][0-9]+)*)?",
    re.IGNORECASE,
)
_DOCUMENT_NUMBER = re.compile(
    r"(?:nr\.?|num[ăa]rul)\s*([0-9]+(?:[-/][A-Za-z0-9]+)*)", re.IGNORECASE
)
_LEGAL_CODE = re.compile(r"\b[A-ZĂÂÎŞȘŢȚ]{1,12}\d+(?:/\d{4})\b")
_DOCUMENT_HEADER = re.compile(
    r"\b(?P<type>LEGE|HOT[ĂÂA]R[ÎÂI]RE|DECRET|DECIZIE|ORDONAN[ŢȚT]Ă|"
    r"DISPOZI[ŢȚT]IE)\b",
    re.IGNORECASE,
)
_DATE = re.compile(r"\b(?:din\s+)?(?P<date>\d{2}[./-]\d{2}[./-]\d{4})\b", re.I)


class _Node:
    def __init__(self, tag: str, attrs: Dict[str, Optional[str]]):
        self.tag = tag
        self.attrs = attrs
        self.children = []


class _TreeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("document", {})
        self.stack = [self.root]
        self.meta: List[Dict[str, Optional[str]]] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "meta":
            self.meta.append(attrs)
        node = _Node(tag.lower(), attrs)
        self.stack[-1].children.append(node)
        if tag.lower() not in {"area", "base", "br", "col", "embed", "hr", "img",
                               "input", "link", "meta", "param", "source", "wbr"}:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack[-1].tag == tag.lower():
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag.lower():
                del self.stack[index:]
                break

    def handle_data(self, data):
        if data:
            self.stack[-1].children.append(data)


def _walk(node: _Node) -> Iterable[_Node]:
    yield node
    for child in node.children:
        if isinstance(child, _Node):
            yield from _walk(child)


def _plain_text(node: _Node) -> str:
    parts = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
        elif child.tag not in _SKIP_TAGS:
            parts.append(_plain_text(child))
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _markdown_inline(node: _Node, base_url: str = "") -> str:
    output = []
    for child in node.children:
        if isinstance(child, str):
            output.append(child)
        elif child.tag == "br":
            output.append(" ")
        elif child.tag not in _SKIP_TAGS:
            text = _markdown_inline(child, base_url)
            if child.tag == "a" and child.attrs.get("href"):
                url = urljoin(base_url, child.attrs["href"])
                if urlparse(url).scheme in {"http", "https"}:
                    output.append("[{}]({})".format(text.strip(), url))
                else:
                    output.append(text)
            else:
                output.append(text)
    return re.sub(r"\s+", " ", "".join(output)).strip()


def _content_node(root: _Node) -> _Node:
    candidates = []
    for node in _walk(root):
        identity = "{} {}".format(node.attrs.get("id", ""), node.attrs.get("class", ""))
        if re.search(r"document|content|text|result|actului", identity, re.IGNORECASE):
            text = _plain_text(node)
            if len(text) > 80:
                candidates.append((len(text), node))
    if candidates:
        return max(candidates, key=lambda candidate: candidate[0])[1]
    body = next((node for node in _walk(root) if node.tag == "body"), None)
    return body or root


def _blocks(node: _Node, base_url: str) -> List[Tuple[str, str]]:
    blocks = []

    def append_block(tag: str, rendered: str):
        rendered = re.sub(
            r"^((?:Articol(?:ul)?|Art\.?)\s*(?:[IVXLCDM]+|"
            r"\d+(?:[.-]\d+)*))\.(?=\S)",
            r"\1. ",
            rendered,
            flags=re.IGNORECASE,
        )
        blocks.append((tag, rendered))

    def visit(current: _Node):
        if current.tag in _SKIP_TAGS:
            return
        if current.tag in _BLOCK_TAGS:
            rendered = _markdown_inline(current, base_url)
            if rendered:
                append_block(current.tag, rendered)
            return
        inline = []

        def flush_inline():
            rendered = re.sub(r"\s+", " ", "".join(inline)).strip()
            if rendered:
                append_block("p", rendered)
            inline.clear()

        for child in current.children:
            if isinstance(child, str):
                inline.append(child)
            elif child.tag in _SKIP_TAGS:
                continue
            elif child.tag in _BLOCK_TAGS or any(
                descendant.tag in _BLOCK_TAGS for descendant in _walk(child)
            ):
                flush_inline()
                visit(child)
            else:
                inline.append(_markdown_inline(child, base_url))
        flush_inline()

    visit(node)
    if not blocks:
        text = _plain_text(node)
        if text:
            blocks.append(("p", text))
    return blocks


class LegisMdSource:
    """Fetches one document from the legis.md results endpoint."""

    def __init__(self, timeout: int = 20):
        self.timeout = timeout

    def fetch(self, document_id: str, language: str = "ro") -> SourceDocument:
        if not document_id.isdigit():
            raise ValueError("document_id must contain only digits")
        query = urlencode({"doc_id": document_id, "lang": language})
        url = "{}?{}".format(BASE_URL, query)
        request = Request(url, headers={"User-Agent": "e-Justice document processor"})
        with urlopen(request, timeout=self.timeout) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            html = response.read().decode(charset, errors="replace")
        return SourceDocument(document_id, language, url, html)


class LegisMdHtmlParser:
    """Parses legis.md HTML into a search- and NLP-friendly document."""

    def parse(self, source: SourceDocument) -> LegalDocument:
        tree = _TreeParser()
        tree.feed(source.html)
        tree.close()
        root = tree.root
        content = _content_node(root)
        nodes = list(_walk(root))

        title = next((_plain_text(node) for node in nodes
                      if node.tag in {"h1", "h2"} and _plain_text(node)), None)
        if not title:
            title = next((_plain_text(node) for node in nodes
                          if node.tag == "title" and _plain_text(node)),
                         "Document {}".format(source.document_id))
        metadata = self._metadata(tree.meta, nodes, title)
        blocks = _blocks(content, source.url)
        markdown_lines = []
        for tag, text in blocks:
            if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                markdown_lines.append("{} {}".format("#" * min(int(tag[1]), 6), text))
            else:
                markdown_lines.append(text)
        markdown_body = "\n\n".join(markdown_lines)
        text = "\n".join(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
                         for line in markdown_lines)
        references = self._references(content, source.url)
        sections = self._sections(blocks)
        title = metadata.get("title") or title
        search_text = " ".join(value for value in (
            title,
            metadata.get("document_number"),
            metadata.get("legal_code"),
            metadata.get("date"),
            metadata.get("issuer"),
            metadata.get("document_type"),
            text,
        ) if value)
        markdown = "# {}\n\n{}".format(title, markdown_body).strip()

        return LegalDocument(
            document_id=source.document_id,
            source_url=source.url,
            language=source.language,
            title=title,
            document_number=metadata.get("document_number"),
            legal_code=metadata.get("legal_code"),
            date=metadata.get("date"),
            issuer=metadata.get("issuer"),
            document_type=metadata.get("document_type"),
            pdf_url=self._pdf_url(root, source.document_id, source.url),
            text=text,
            sections=sections,
            references=references,
            markdown=markdown,
            search_text=search_text,
            ner_text=text,
            llm_chunks=self._chunks(sections, text),
        )

    @staticmethod
    def _metadata(meta: List[Dict[str, Optional[str]]], nodes: List[_Node],
                  page_title: str) -> Dict[str, Optional[str]]:
        result: Dict[str, Optional[str]] = {"title": page_title}
        for item in meta:
            key = (item.get("property") or item.get("name") or "").lower()
            value = item.get("content")
            if key in {"og:title", "twitter:title"} and value:
                result["title"] = value.strip()
            elif key in {"author", "dc.creator"} and value:
                result["issuer"] = value.strip()

        headings = [
            _plain_text(node) for node in nodes
            if re.fullmatch(r"h[1-6]", node.tag) and _plain_text(node)
        ]
        header_index = next(
            (index for index, heading in enumerate(headings)
             if _DOCUMENT_HEADER.search(heading) and _DOCUMENT_NUMBER.search(heading)),
            None,
        )
        if header_index is not None:
            header = headings[header_index]
            document_type = _DOCUMENT_HEADER.search(header)
            number = _DOCUMENT_NUMBER.search(header)
            date_match = _DATE.search(header)
            if document_type:
                result["document_type"] = document_type.group("type").upper()
            if number:
                result["document_number"] = number.group(1)
            if date_match:
                result["date"] = LegisMdHtmlParser._iso_date(date_match.group("date"))
            if header_index:
                possible_issuer = headings[header_index - 1]
                if (possible_issuer.isupper()
                        and not _DOCUMENT_HEADER.search(possible_issuer)):
                    result["issuer"] = possible_issuer
            if header_index + 1 < len(headings):
                possible_title = headings[header_index + 1]
                if not re.match(r"^(publicat|modificat)\b", possible_title, re.I):
                    result["title"] = possible_title

        page_code = _LEGAL_CODE.search(page_title)
        if page_code:
            result["legal_code"] = page_code.group(0)

        label_map = {
            "issuer": ("emitent", "autoritate emitent", "adoptat de"),
            "date": ("data adopt", "data public", "data actului"),
            "document_type": ("tipul actului", "categoria actului", "tip act"),
            "document_number": ("numărul actului", "numarul actului", "nr. actului"),
        }
        for node in nodes:
            if node.tag not in {"tr", "dt", "div", "li", "p"}:
                continue
            row = _plain_text(node)
            normalized = row.casefold()
            for key, labels in label_map.items():
                if not result.get(key) and any(label in normalized for label in labels):
                    label = next(label for label in labels if label in normalized)
                    value = row[normalized.find(label) + len(label):].strip(" :–-\t")
                    if value:
                        result[key] = value
        number_match = _DOCUMENT_NUMBER.search(" ".join(
            (result.get("title") or "", _plain_text(next(
                (node for node in nodes if node.tag == "body"), nodes[0]
            )))
        ))
        if not result.get("document_number") and number_match:
            result["document_number"] = number_match.group(1)
        return result

    @staticmethod
    def _iso_date(value: str) -> str:
        for date_format in ("%d-%m-%Y", "%d.%m.%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(value, date_format).date().isoformat()
            except ValueError:
                continue
        return value

    @staticmethod
    def _pdf_url(root: _Node, document_id: str, source_url: str) -> Optional[str]:
        for node in _walk(root):
            href = node.attrs.get("href")
            if node.tag != "a" or not href:
                continue
            url = urljoin(source_url, href)
            path = urlparse(url).path.rstrip("/")
            if path.endswith("/cautare/downloadpdf/{}".format(document_id)):
                return url
        return None

    @staticmethod
    def _references(content: _Node, source_url: str) -> List[DocumentReference]:
        references = []
        seen = set()
        for node in _walk(content):
            href = node.attrs.get("href")
            label = _plain_text(node)
            if node.tag != "a" or not href or not label:
                continue
            url = urljoin(source_url, href)
            if urlparse(url).scheme not in {"http", "https"} or url in seen:
                continue
            seen.add(url)
            query = parse_qs(urlparse(url).query)
            doc_id = next(iter(query.get("doc_id", query.get("id", []))), None)
            reference_type = (
                "legislation" if doc_id else
                "attachment" if re.search(r"\.(?:pdf|docx?)$", urlparse(url).path, re.I)
                else "link"
            )
            references.append(DocumentReference(label, url, doc_id, reference_type))
        return references

    @staticmethod
    def _sections(blocks: List[Tuple[str, str]]) -> List[DocumentSection]:
        sections = []
        current_heading = "Document"
        current_level = "document"
        current_text = []
        for tag, block in blocks:
            match = _STRUCTURE.match(block)
            if tag.startswith("h") or match:
                if current_text:
                    sections.append(DocumentSection(
                        current_heading, "\n".join(current_text).strip(), current_level
                    ))
                current_heading = block
                current_level = (match.group("kind").lower() if match else "heading")
                current_text = []
            else:
                current_text.append(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", block))
        if current_text or not sections:
            sections.append(DocumentSection(
                current_heading, "\n".join(current_text).strip(), current_level
            ))
        return sections

    @staticmethod
    def _chunks(sections: List[DocumentSection], text: str,
                max_chars: int = 1800) -> List[str]:
        chunks = []
        current = ""

        def split_long_text(value: str, limit: int) -> List[str]:
            pieces = []
            piece = ""
            for word in value.split():
                while len(word) > limit:
                    if piece:
                        pieces.append(piece)
                        piece = ""
                    pieces.append(word[:limit])
                    word = word[limit:]
                candidate = "{} {}".format(piece, word).strip()
                if piece and len(candidate) > limit:
                    pieces.append(piece)
                    piece = word
                else:
                    piece = candidate
            if piece:
                pieces.append(piece)
            return pieces

        for section in sections:
            paragraphs = [item.strip() for item in section.text.splitlines() if item.strip()]
            if not paragraphs:
                paragraphs = [""]
            section_chunks = []
            section_chunk = section.heading
            for paragraph in paragraphs:
                for piece in split_long_text(paragraph, max_chars - len(section.heading) - 1):
                    candidate = "{}\n{}".format(section_chunk, piece).strip()
                    if len(candidate) > max_chars and section_chunk != section.heading:
                        section_chunks.append(section_chunk)
                        section_chunk = section.heading
                        candidate = "{}\n{}".format(section_chunk, piece).strip()
                    section_chunk = candidate
            if section_chunk.strip() != section.heading or not section_chunks:
                section_chunks.append(section_chunk)
            for section_chunk in section_chunks:
                candidate = "{}\n\n{}".format(current, section_chunk).strip()
                if current and len(candidate) > max_chars:
                    chunks.append(current)
                    current = section_chunk
                else:
                    current = candidate
        if current:
            chunks.append(current)
        if not chunks and text:
            chunks = split_long_text(text, max_chars)
        return chunks
