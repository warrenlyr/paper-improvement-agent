from app.export.latex import export_latex
from app.ir.models import (
    Block, CitationNode, Document, DocumentMetadata, ExternalSource,
    InTextCitation, Reference, Resolution, ResolutionStatus, Section, TextRun,
)


def make_doc():
    return Document(
        metadata=DocumentMetadata(title="P"),
        sections=[Section(id="sec-1", heading="Intro", blocks=[Block(
            id="sec-1/p-1",
            content=[TextRun(text="Cited claim "), CitationNode(citation_id="cit-1"),
                     TextRun(text=". More text.")],
        )])],
        references=[Reference(id="ref-1", raw_string="raw", csl={"title": "T"},
                              resolution=Resolution(status=ResolutionStatus.RESOLVED,
                                                    source=ExternalSource.OPENALEX,
                                                    matched_id="W1", url="https://x/w1",
                                                    match_confidence=0.9))],
        citations=[InTextCitation(id="cit-1", reference_ids=["ref-1"],
                                  block_id="sec-1/p-1", context_sentence="Cited claim")],
    )


def doc_with_uncited():
    doc = make_doc()
    doc.references.append(Reference(id="ref-2", raw_string="Uncited entry, 2021.",
                                    csl={"title": "Uncited entry"},
                                    resolution=Resolution(status=ResolutionStatus.UNRESOLVED)))
    return doc


def test_structure_and_cite_markers():
    tex = export_latex(make_doc(), style="ieee")
    assert "\\documentclass" in tex and "\\begin{document}" in tex and "\\end{document}" in tex
    assert "\\section{Intro}" in tex
    assert "\\cite{ref-1}" in tex
    assert "text and citations only" in tex.lower()  # honest scope statement


def test_every_reference_exported_even_uncited():
    tex = export_latex(doc_with_uncited(), style="ieee")
    assert "\\bibitem{ref-1}" in tex and "\\bibitem{ref-2}" in tex
    # cited entries come first (citeproc order), uncited appended after
    assert tex.index("\\bibitem{ref-1}") < tex.index("\\bibitem{ref-2}")


def test_numeric_prefix_stripped_from_entries():
    tex = export_latex(make_doc(), style="ieee")
    bib = tex[tex.index("\\begin{thebibliography}"):]
    import re
    assert not re.search(r"\\bibitem\{ref-\d+\}\s*\[\d+\]", bib)


def test_latex_specials_escaped():
    doc = make_doc()
    doc.sections[0].blocks[0].content[0].text = "50% of $x_i$ & #1 {braces} ~a ^b \\cmd "
    tex = export_latex(doc, style="ieee")
    assert "50\\%" in tex and "\\&" in tex and "\\#" in tex
    assert "\\_" in tex and "\\{" in tex and "\\}" in tex
    assert "\\textbackslash{}" in tex


def test_multi_reference_citation_renders_one_cite():
    doc = make_doc()
    doc.citations[0].reference_ids = ["ref-1", "ref-2"]
    doc.references.append(Reference(id="ref-2", raw_string="Another, 2020.",
                                    csl={"title": "Another"},
                                    resolution=Resolution(status=ResolutionStatus.UNRESOLVED)))
    tex = export_latex(doc, style="ieee")
    assert "\\cite{ref-1,ref-2}" in tex


def test_abstract_section_exports_as_abstract_env():
    doc = make_doc()
    doc.sections.insert(
        0,
        Section(id="sec-abstract", heading="Abstract", blocks=[
            Block(id="sec-abstract/p-0", content=[TextRun(text="We study things.")]),
        ]),
    )
    tex = export_latex(doc, style="ieee")
    assert "\\begin{abstract}" in tex
    assert "We study things." in tex
    assert "\\section{Abstract}" not in tex
