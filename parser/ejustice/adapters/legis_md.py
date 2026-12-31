"""HTTP and HTML adapter for documents published by legis.md."""

import re
from html.parser import HTMLParser
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urljoin, urlparse
from urllib.request import Request, urlopen

from ..domain import DocumentReference, DocumentSection, LegalDocument
from ..ports import SourceDocument


BASE_URL = "https://www.legis.md/cautare/getResults"
_BLOCK_TAGS = {
    "article", "blockquote", "dd", "div", "dl", "dt", "h1", "h2", "h3",
    "h4", "h5", "h6", "li", "p", "pre", "section", "td", "th", "tr",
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
        if data.strip():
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
    return re.sub(r"[ \t]+", " ", "".join(output)).strip()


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

    def visit(current: _Node):
        if current.tag in _SKIP_TAGS:
            return
        if current.tag in _BLOCK_TAGS:
            rendered = _markdown_inline(current, base_url)
            if rendered:
                blocks.append((current.tag, rendered))
            return
        for child in current.children:
            if isinstance(child, _Node):
                visit(child)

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
                      if node.tag == "h1" and _plain_text(node)), None)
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
        search_text = " ".join(
            value for value in (title, metadata.get("document_number") or "", text) if value
        )
        markdown = "# {}\n\n{}".format(title, markdown_body).strip()

        return LegalDocument(
            document_id=source.document_id,
            source_url=source.url,
            language=source.language,
            title=title,
            document_number=metadata.get("document_number"),
            date=metadata.get("date"),
            issuer=metadata.get("issuer"),
            document_type=metadata.get("document_type"),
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
                if key not in result and any(label in normalized for label in labels):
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
            references.append(DocumentReference(label, url, doc_id))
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
        for section in sections:
            section_text = "{}\n{}".format(section.heading, section.text).strip()
            if not section_text:
                continue
            if current and len(current) + len(section_text) + 2 > max_chars:
                chunks.append(current)
                current = ""
            if len(section_text) > max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                for start in range(0, len(section_text), max_chars):
                    chunks.append(section_text[start:start + max_chars])
            else:
                current = "{}\n\n{}".format(current, section_text).strip()
        if current:
            chunks.append(current)
        if not chunks and text:
            chunks = [text[start:start + max_chars]
                      for start in range(0, len(text), max_chars)]
        return chunks
