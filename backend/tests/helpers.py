"""Factories for small, valid IR documents used across test suites."""

from app.ir.models import (
    Block,
    CitationNode,
    Document,
    DocumentMetadata,
    InTextCitation,
    Reference,
    Section,
    TextRun,
)


def make_reference(
    ref_id: str,
    title: str = "Prior Work",
    author_family: str = "Hopper",
    year: int = 2019,
) -> Reference:
    return Reference(
        id=ref_id,
        raw_string=f"{author_family}. {title}. {year}.",
        csl={
            "title": title,
            "author": [{"family": author_family, "given": "G."}],
            "issued": {"date-parts": [[year]]},
            "type": "article-journal",
        },
        parse_confidence=1.0,
    )


def make_document() -> Document:
    """One section, one block reading 'Prior work exists [cit-0].' citing ref-0."""
    return Document(
        metadata=DocumentMetadata(title="A Tiny Paper", source_filename="tiny.pdf"),
        sections=[
            Section(
                id="sec-0",
                heading="Introduction",
                blocks=[
                    Block(
                        id="sec-0/p-0",
                        content=[
                            TextRun(text="Prior work exists "),
                            CitationNode(citation_id="cit-0"),
                            TextRun(text="."),
                        ],
                    )
                ],
            )
        ],
        references=[make_reference("ref-0")],
        citations=[
            InTextCitation(
                id="cit-0",
                reference_ids=["ref-0"],
                block_id="sec-0/p-0",
                context_sentence="Prior work exists [1].",
            )
        ],
    )
