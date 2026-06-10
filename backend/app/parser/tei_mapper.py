"""TEI→IR mapper: GROBID's TEI XML becomes the canonical IR.

This is where TEI's imperfect fit to CSL-JSON is handled explicitly
(SYSTEM_DESIGN §3). Body mapping (sections, inline nodes, anchors) is
implemented in this module too — see _map_body.
"""

from lxml import etree

from app.ir.models import (
    Document,
    DocumentMetadata,
    ParseReport,
    Reference,
)

TEI_NS = "http://www.tei-c.org/ns/1.0"
NS = {"tei": TEI_NS}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def map_tei_to_document(tei_xml: str, source_filename: str) -> Document:
    root = etree.fromstring(tei_xml.encode())
    references, biblid_to_refid = _map_references(root)
    sections, citations, warnings = _map_body(root, biblid_to_refid)
    return Document(
        metadata=_map_metadata(root, source_filename),
        sections=sections,
        references=references,
        citations=citations,
        parse_report=ParseReport(warnings=warnings),
    )


def _text(el) -> str:
    """Whitespace-normalized full text content of an element ('' if missing)."""
    if el is None:
        return ""
    return " ".join("".join(el.itertext()).split())


def _map_metadata(root, source_filename: str) -> DocumentMetadata:
    header = root.find(".//tei:teiHeader", NS)
    if header is None:
        return DocumentMetadata(source_filename=source_filename)
    authors = []
    for pers in header.findall(".//tei:sourceDesc//tei:author/tei:persName", NS):
        given = " ".join(_text(f) for f in pers.findall("tei:forename", NS)).strip()
        family = _text(pers.find("tei:surname", NS))
        name = f"{given} {family}".strip()
        if name:
            authors.append(name)
    abstract = " ".join(
        _text(p) for p in header.findall(".//tei:profileDesc/tei:abstract//tei:p", NS)
    ).strip()
    return DocumentMetadata(
        title=_text(header.find(".//tei:titleStmt/tei:title", NS)),
        authors=authors,
        abstract=abstract,
        doi=_text(header.find(".//tei:sourceDesc//tei:idno[@type='DOI']", NS)) or None,
        source_filename=source_filename,
    )


def _map_references(root) -> tuple[list[Reference], dict[str, str]]:
    references: list[Reference] = []
    biblid_to_refid: dict[str, str] = {}
    bibls = root.findall(".//tei:back//tei:listBibl/tei:biblStruct", NS)
    for i, bibl in enumerate(bibls):
        ref_id = f"ref-{i}"
        tei_id = bibl.get(XML_ID)
        if tei_id:
            biblid_to_refid[tei_id] = ref_id
        csl, confidence = _bibl_to_csl(bibl)
        status = "parsed" if ("title" in csl or "author" in csl) else "unparseable"
        references.append(
            Reference(
                id=ref_id,
                raw_string=_raw_reference(bibl),
                csl=csl,
                parse_confidence=confidence,
                parse_status=status,
            )
        )
    return references, biblid_to_refid


def _bibl_to_csl(bibl) -> tuple[dict, float]:
    csl: dict = {"type": "article-journal"}

    a_title = bibl.find("tei:analytic/tei:title", NS)
    m_title = bibl.find("tei:monogr/tei:title", NS)
    if a_title is not None:
        csl["title"] = _text(a_title)
        if m_title is not None:
            csl["container-title"] = _text(m_title)
    elif m_title is not None:
        csl["title"] = _text(m_title)

    authors = []
    for pers in bibl.findall(".//tei:author/tei:persName", NS):
        family = _text(pers.find("tei:surname", NS))
        given = " ".join(_text(f) for f in pers.findall("tei:forename", NS)).strip()
        if family:
            authors.append({"family": family, "given": given})
    if authors:
        csl["author"] = authors

    date = bibl.find(".//tei:imprint/tei:date[@type='published']", NS)
    when = date.get("when") if date is not None else None
    if when and len(when) >= 4 and when[:4].isdigit():
        csl["issued"] = {"date-parts": [[int(when[:4])]]}

    volume = bibl.find(".//tei:biblScope[@unit='volume']", NS)
    if volume is not None and _text(volume):
        csl["volume"] = _text(volume)
    page = bibl.find(".//tei:biblScope[@unit='page']", NS)
    if page is not None:
        if page.get("from"):
            to = page.get("to")
            csl["page"] = page.get("from") + (f"-{to}" if to else "")
        elif _text(page):
            csl["page"] = _text(page)

    doi = bibl.find(".//tei:idno[@type='DOI']", NS)
    if doi is not None and _text(doi):
        csl["DOI"] = _text(doi)

    confidence = sum(k in csl for k in ("title", "author", "issued")) / 3
    return csl, confidence


def _raw_reference(bibl) -> str:
    note = bibl.find("tei:note[@type='raw_reference']", NS)
    if note is not None:
        return _text(note)
    return _text(bibl)


def _map_body(root, biblid_to_refid):
    """Implemented in Task 11. Returns (sections, citations, warnings)."""
    return [], [], []
