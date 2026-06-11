import pathlib

from app.parser.tei_mapper import map_tei_to_document

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()

UNPARSEABLE_BIBL = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><back><div><listBibl>
<biblStruct xml:id="b0"><note type="raw_reference">mystery reference 1999</note></biblStruct>
</listBibl></div></back></text></TEI>"""


def test_metadata_extracted():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    assert doc.metadata.title == "A Tiny Paper"
    assert doc.metadata.authors == ["Ada Lovelace"]
    assert doc.metadata.abstract == "We study tiny things."
    assert doc.metadata.doi == "10.1234/tiny"
    assert doc.metadata.source_filename == "tiny.pdf"


def test_reference_mapped_to_csl():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    [ref] = doc.references
    assert ref.id == "ref-0"
    assert ref.csl["title"] == "Prior Work"
    assert ref.csl["container-title"] == "Journal of Things"
    assert ref.csl["author"] == [{"family": "Hopper", "given": "Grace"}]
    assert ref.csl["issued"] == {"date-parts": [[2019]]}
    assert ref.csl["volume"] == "7"
    assert ref.csl["page"] == "1-10"
    assert ref.raw_string.startswith("G. Hopper.")
    assert ref.parse_status == "parsed"
    assert ref.parse_confidence == 1.0


def test_reference_with_no_fields_is_unparseable():
    doc = map_tei_to_document(UNPARSEABLE_BIBL, "x.pdf")
    [ref] = doc.references
    assert ref.parse_status == "unparseable"
    assert ref.raw_string == "mystery reference 1999"


EMPTY_TITLE_BIBL = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><back><div><listBibl>
<biblStruct xml:id="b0"><analytic><title/><author><persName>
<forename type="first">Jimmy</forename><surname>Ba</surname></persName></author></analytic>
<monogr><title/><imprint><date type="published" when="2016"/></imprint></monogr>
<note type="raw_reference">J. Ba. Layer normalization. 2016.</note></biblStruct>
</listBibl></div></back></text></TEI>"""


def test_empty_title_element_is_not_a_title():
    doc = map_tei_to_document(EMPTY_TITLE_BIBL, "x.pdf")
    [ref] = doc.references
    assert "title" not in ref.csl
    assert ref.parse_status == "parsed"  # author + year still present
    assert ref.parse_confidence < 1.0


URL_REF_TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body/><back><div><listBibl>
    <biblStruct xml:id="b0">
      <monogr>
        <title level="m">TensorFlow</title>
        <ptr target="https://www.tensorflow.org"/>
        <imprint/>
      </monogr>
    </biblStruct>
  </listBibl></div></back></text>
</TEI>"""


def test_url_extracted_and_webpage_typed():
    doc = map_tei_to_document(URL_REF_TEI, "x.pdf")
    [ref] = doc.references
    assert ref.csl["URL"] == "https://www.tensorflow.org"
    # URL-only source (no DOI, no container) is a web resource, not a journal article
    assert ref.csl["type"] == "webpage"


URL_AND_DOI_TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body/><back><div><listBibl>
    <biblStruct xml:id="b0">
      <monogr>
        <title level="m">TensorFlow</title>
        <ptr target="https://www.tensorflow.org"/>
        <idno type="DOI">10.1000/x</idno>
        <imprint/>
      </monogr>
    </biblStruct>
  </listBibl></div></back></text>
</TEI>"""


def test_url_with_doi_keeps_journal_type():
    doc = map_tei_to_document(URL_AND_DOI_TEI, "x.pdf")
    [ref] = doc.references
    assert ref.csl["URL"] == "https://www.tensorflow.org"
    # a DOI signals a formal publication, so don't re-type as webpage
    assert ref.csl["type"] == "article-journal"


URL_AND_PAGES_TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body/><back><div><listBibl>
    <biblStruct xml:id="b0">
      <monogr>
        <title level="m">TensorFlow</title>
        <ptr target="https://www.tensorflow.org"/>
        <imprint>
          <biblScope unit="page" from="1" to="9"/>
        </imprint>
      </monogr>
    </biblStruct>
  </listBibl></div></back></text>
</TEI>"""


def test_url_with_page_locator_keeps_journal_type():
    doc = map_tei_to_document(URL_AND_PAGES_TEI, "x.pdf")
    [ref] = doc.references
    assert ref.csl["URL"] == "https://www.tensorflow.org"
    # a page range signals a formal publication, so don't re-type as webpage
    assert ref.csl["type"] == "article-journal"
