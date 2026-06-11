"""TEI→IR mapper: GROBID's TEI XML becomes the canonical IR.

This is where TEI's imperfect fit to CSL-JSON is handled explicitly
(SYSTEM_DESIGN §3). Body mapping (sections, inline nodes, anchors) is
implemented in this module too — see _map_body.
"""

import itertools

from lxml import etree

from app.ir.models import (
    Block,
    CitationNode,
    Document,
    DocumentMetadata,
    InTextCitation,
    ParseReport,
    Reference,
    Section,
    TextRun,
)

TEI_NS = "http://www.tei-c.org/ns/1.0"
NS = {"tei": TEI_NS}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def map_tei_to_document(tei_xml: str, source_filename: str) -> Document:
    root = etree.fromstring(tei_xml.encode())
    metadata = _map_metadata(root, source_filename)
    references, biblid_to_refid = _map_references(root)
    sections, citations, warnings = _map_body(root, biblid_to_refid)
    if metadata.abstract:
        # The abstract ships as a real leading section so commands/review/diff
        # can target it uniformly. metadata.abstract stays as the parse-time
        # snapshot; the view model and export read the section when present.
        sections.insert(
            0,
            Section(
                id="sec-abstract",
                heading="Abstract",
                blocks=[
                    Block(
                        id="sec-abstract/p-0",
                        content=[TextRun(text=metadata.abstract)],
                    )
                ],
            ),
        )
    total_bibr = len(root.findall(".//tei:ref[@type='bibr']", NS))
    marker_warnings = sum("no matching reference" in w for w in warnings)
    unaccounted = total_bibr - len(citations) - marker_warnings
    if unaccounted > 0:
        warnings.append(
            f"{unaccounted} in-text citation marker(s) occur outside the mapped body prose "
            "(e.g. abstract or footnotes) and were not anchored"
        )
    return Document(
        metadata=metadata,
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

    a_title = _text(bibl.find("tei:analytic/tei:title", NS))
    m_title = _text(bibl.find("tei:monogr/tei:title", NS))
    if a_title:
        csl["title"] = a_title
        if m_title:
            csl["container-title"] = m_title
    elif m_title:
        csl["title"] = m_title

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

    ptr = bibl.find(".//tei:ptr", NS)
    url = (ptr.get("target") or "").strip() if ptr is not None else ""
    if url:
        csl["URL"] = url
        if all(k not in csl for k in ("DOI", "container-title", "volume", "page")):
            # URL with no DOI/venue/locator = software or web page; "webpage"
            # makes citation styles render the URL instead of an empty journal slot.
            csl["type"] = "webpage"

    confidence = sum(k in csl for k in ("title", "author", "issued")) / 3
    return csl, confidence


def _raw_reference(bibl) -> str:
    note = bibl.find("tei:note[@type='raw_reference']", NS)
    if note is not None:
        return _text(note)
    return _text(bibl)


def _map_body(root, biblid_to_refid):
    sections: list[Section] = []
    citations: list[InTextCitation] = []
    warnings: list[str] = []
    counter = itertools.count()

    body = root.find(".//tei:text/tei:body", NS)
    if body is None:
        return sections, citations, ["TEI has no body — no sections extracted"]

    for si, div in enumerate(body.findall("tei:div", NS)):
        sec_id = f"sec-{si}"
        head = div.find("tei:head", NS)
        blocks: list[Block] = []
        for pi, p in enumerate(div.findall("tei:p", NS)):
            block_id = f"{sec_id}/p-{pi}"
            nodes = []
            # With segmentSentences=1, paragraphs contain <s> sentence elements;
            # fall back to the paragraph itself (context = whole paragraph).
            units = p.findall("tei:s", NS) or [p]
            for i, unit in enumerate(units):
                if i > 0:
                    nodes.append(TextRun(text=" "))
                context = _text(unit)
                nodes.extend(
                    _inline_nodes(
                        unit, context, block_id, biblid_to_refid, citations, counter, warnings
                    )
                )
            blocks.append(Block(id=block_id, content=_merge_text_runs(nodes)))
        if blocks or head is not None:
            sections.append(Section(id=sec_id, heading=_text(head), level=1, blocks=blocks))

    return sections, citations, warnings


def _inline_nodes(el, context, block_id, biblid_to_refid, citations, counter, warnings):
    nodes = []
    if el.text:
        nodes.append(TextRun(text=el.text))
    for child in el:
        tag = etree.QName(child).localname
        if tag == "ref" and child.get("type") == "bibr":
            target_attr = (child.get("target") or "").strip()
            # Handle multiple targets (e.g. "#b1 #b2")
            raw_targets = target_attr.split()
            ref_ids = []
            for t in raw_targets:
                rid = biblid_to_refid.get(t.lstrip("#"))
                if rid is not None:
                    ref_ids.append(rid)
            ref_ids = list(dict.fromkeys(ref_ids))  # dedup repeated targets, keep order
            label = "".join(child.itertext())
            if ref_ids:
                cit_id = f"cit-{next(counter)}"
                citations.append(
                    InTextCitation(
                        id=cit_id,
                        reference_ids=ref_ids,
                        block_id=block_id,
                        context_sentence=context,
                    )
                )
                nodes.append(CitationNode(citation_id=cit_id))
            else:
                warnings.append(
                    f"in-text marker '{label}' in {block_id} has no matching reference entry"
                )
                nodes.append(TextRun(text=label))
        else:
            # formulas, emphasis, non-bibliographic refs: flatten to text (text-only scope)
            flattened = "".join(child.itertext())
            if flattened:
                nodes.append(TextRun(text=flattened))
        if child.tail:
            nodes.append(TextRun(text=child.tail))
    return nodes


def _merge_text_runs(nodes):
    merged = []
    for node in nodes:
        if merged and isinstance(node, TextRun) and isinstance(merged[-1], TextRun):
            merged[-1] = TextRun(text=merged[-1].text + node.text)
        else:
            merged.append(node)
    return [n for n in merged if not (isinstance(n, TextRun) and n.text == "")]
