"""Generate 4 sample .docx files for exercising / demoing xmigrate:

  insurance_policy_simple.docx   - clean-ish insurance letter, simple fields
  insurance_policy_complex.docx  - messy insurance declarations page
  word_properties_simple.docx    - simple custom document properties + DOCPROPERTY fields
  word_properties_complex.docx   - content controls data-bound to a custom XML part

All are hand-built valid OOXML packages (zipfile + raw XML strings) so they
open in Word and are readable by xmigrate without any third-party library.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

OUT = Path(__file__).parent / "sample_documents"
OUT.mkdir(exist_ok=True)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

BASE_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
{extra_overrides}
</Types>"""

BASE_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
{extra_rels}
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
{extra_doc_rels}
</Relationships>"""

DOC_WRAPPER = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body>
{body}
<w:sectPr/>
</w:body>
</w:document>"""


def build(path: Path, body_xml: str, extra_parts: dict | None = None,
          extra_overrides: str = "", extra_rels: str = "", extra_doc_rels: str = ""):
    extra_parts = extra_parts or {}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", BASE_CONTENT_TYPES.format(extra_overrides=extra_overrides))
        zf.writestr("_rels/.rels", BASE_RELS.format(extra_rels=extra_rels))
        zf.writestr("word/_rels/document.xml.rels", DOC_RELS.format(extra_doc_rels=extra_doc_rels))
        zf.writestr("word/document.xml", DOC_WRAPPER.format(body=body_xml))
        for name, data in extra_parts.items():
            zf.writestr(name, data)


# ---------------------------------------------------------------------------
# 1. insurance_policy_simple.docx
#    - plain paragraphs, one simple field (w:fldSimple) for a policy number
#    - a few simple scalar custom document properties (docProps/custom.xml)
#    - nothing that should trip any rule: a "golden" clean baseline
# ---------------------------------------------------------------------------

SIMPLE_INSURANCE_BODY = """
<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/><w:sz w:val="32"/></w:rPr><w:t>CERTIFICATE OF INSURANCE</w:t></w:r></w:p>
<w:p><w:r><w:t>This certifies that a policy of insurance has been issued to the Named Insured below.</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Named Insured: </w:t></w:r><w:r><w:t>Alvarado Family Trust</w:t></w:r></w:p>
<w:p>
  <w:r><w:t xml:space="preserve">Policy Number: </w:t></w:r>
  <w:fldSimple w:instr="DOCPROPERTY PolicyNumber \\* MERGEFORMAT">
    <w:r><w:t>HO-4471-9922</w:t></w:r>
  </w:fldSimple>
</w:p>
<w:p><w:r><w:t xml:space="preserve">Effective Date: </w:t></w:r><w:r><w:t>January 1, 2026</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Coverage: </w:t></w:r><w:r><w:t>Homeowners HO-3, dwelling limit $450,000.</w:t></w:r></w:p>
<w:p><w:r><w:t>This certificate is issued as a matter of information only and confers no rights upon the certificate holder.</w:t></w:r></w:p>
"""

SIMPLE_CUSTOM_PROPS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
            xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="PolicyNumber"><vt:lpwstr>HO-4471-9922</vt:lpwstr></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="3" name="InsuredName"><vt:lpwstr>Alvarado Family Trust</vt:lpwstr></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="4" name="EffectiveDate"><vt:lpwstr>2026-01-01</vt:lpwstr></property>
</Properties>"""

build(
    OUT / "insurance_policy_simple.docx",
    SIMPLE_INSURANCE_BODY,
    extra_parts={"docProps/custom.xml": SIMPLE_CUSTOM_PROPS},
    extra_overrides='<Override PartName="/docProps/custom.xml" ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/>',
    extra_rels='<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>',
)


# ---------------------------------------------------------------------------
# 2. insurance_policy_complex.docx
#    - tracked changes (underwriter edit), content control, nested/merged
#      table (coverage schedule), complex field (IF/MERGEFIELD-style with
#      cached result), smart quotes/em-dash boilerplate, many custom props
# ---------------------------------------------------------------------------

COMPLEX_INSURANCE_BODY = """
<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/><w:sz w:val="32"/></w:rPr><w:t>COMMERCIAL PROPERTY DECLARATIONS</w:t></w:r></w:p>

<w:p>
  <w:sdt>
    <w:sdtPr><w:alias w:val="Named Insured"/><w:tag w:val="NamedInsured"/></w:sdtPr>
    <w:sdtContent>
      <w:r><w:t>Named Insured: Riverside Logistics Group LLC</w:t></w:r>
    </w:sdtContent>
  </w:sdt>
</w:p>

<w:p>
  <w:r><w:t xml:space="preserve">Policy Number: </w:t></w:r>
  <w:r><w:fldChar w:fldCharType="begin"/></w:r>
  <w:r><w:instrText xml:space="preserve"> MERGEFIELD PolicyNumber </w:instrText></w:r>
  <w:r><w:fldChar w:fldCharType="separate"/></w:r>
  <w:r><w:t>CPP-88213-RL</w:t></w:r>
  <w:r><w:fldChar w:fldCharType="end"/></w:r>
</w:p>

<w:p>
  <w:ins w:id="101" w:author="Underwriting" w:date="2026-11-03T14:22:00Z">
    <w:r><w:t>Endorsement CP-04-20 (Wind/Hail Exclusion) added per underwriter review.</w:t></w:r>
  </w:ins>
  <w:del w:id="102" w:author="Underwriting" w:date="2026-11-03T14:22:00Z">
    <w:r><w:delText>Standard wind/hail coverage applies without exclusion.</w:delText></w:r>
  </w:del>
</w:p>

<w:p><w:r><w:t>&#8220;Insured Premises&#8221; means the locations scheduled below &#8212; see Schedule A.</w:t></w:r></w:p>

<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Schedule A &#8212; Coverage Summary</w:t></w:r></w:p>

<w:tbl>
  <w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>
  <w:tblGrid><w:gridCol/><w:gridCol/><w:gridCol/></w:tblGrid>
  <w:tr>
    <w:tc><w:p><w:r><w:t>Location</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>Coverage</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>Limit</w:t></w:r></w:p></w:tc>
  </w:tr>
  <w:tr>
    <w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>101 Harbor Way</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>Building</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>$2,100,000</w:t></w:r></w:p></w:tc>
  </w:tr>
  <w:tr>
    <w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>
    <w:tc><w:p><w:r><w:t>Business Personal Property</w:t></w:r></w:p></w:tc>
    <w:tc>
      <w:p>
        <w:tbl>
          <w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>
          <w:tr><w:tc><w:p><w:r><w:t>Stock</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>$500,000</w:t></w:r></w:p></w:tc></w:tr>
          <w:tr><w:tc><w:p><w:r><w:t>Equipment</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>$300,000</w:t></w:r></w:p></w:tc></w:tr>
        </w:tbl>
      </w:p>
    </w:tc>
  </w:tr>
</w:tbl>

<w:p><w:r><w:t>Premium is subject to audit&#8230; final figures may vary.</w:t></w:r></w:p>
"""

COMPLEX_CUSTOM_PROPS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
            xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="PolicyNumber"><vt:lpwstr>CPP-88213-RL</vt:lpwstr></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="3" name="InsuredName"><vt:lpwstr>Riverside Logistics Group LLC</vt:lpwstr></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="4" name="EffectiveDate"><vt:filetime>2026-03-01T00:00:00Z</vt:filetime></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="5" name="ExpirationDate"><vt:filetime>2027-03-01T00:00:00Z</vt:filetime></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="6" name="UnderwriterID"><vt:i4>4471</vt:i4></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="7" name="RenewalFlag"><vt:bool>false</vt:bool></property>
</Properties>"""

build(
    OUT / "insurance_policy_complex.docx",
    COMPLEX_INSURANCE_BODY,
    extra_parts={"docProps/custom.xml": COMPLEX_CUSTOM_PROPS},
    extra_overrides='<Override PartName="/docProps/custom.xml" ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/>',
    extra_rels='<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>',
)


# ---------------------------------------------------------------------------
# 3. word_properties_simple.docx
#    - a short memo whose only notable feature is a handful of simple
#      DOCPROPERTY fields pulling from docProps/custom.xml
# ---------------------------------------------------------------------------

SIMPLE_PROPS_BODY = """
<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Account Summary Memo</w:t></w:r></w:p>
<w:p>
  <w:r><w:t xml:space="preserve">Client: </w:t></w:r>
  <w:fldSimple w:instr="DOCPROPERTY ClientName"><w:r><w:t>Nguyen, T.</w:t></w:r></w:fldSimple>
</w:p>
<w:p>
  <w:r><w:t xml:space="preserve">Account Number: </w:t></w:r>
  <w:fldSimple w:instr="DOCPROPERTY AccountNumber"><w:r><w:t>AC-55213</w:t></w:r></w:fldSimple>
</w:p>
<w:p><w:r><w:t>No open items at this time.</w:t></w:r></w:p>
"""

SIMPLE_PROPS_CUSTOM = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
            xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="2" name="ClientName"><vt:lpwstr>Nguyen, T.</vt:lpwstr></property>
<property fmtid="{{D5CDD505-2E9C-101B-9397-08002B2CF9AE}}" pid="3" name="AccountNumber"><vt:lpwstr>AC-55213</vt:lpwstr></property>
</Properties>"""

build(
    OUT / "word_properties_simple.docx",
    SIMPLE_PROPS_BODY,
    extra_parts={"docProps/custom.xml": SIMPLE_PROPS_CUSTOM},
    extra_overrides='<Override PartName="/docProps/custom.xml" ContentType="application/vnd.openxmlformats-officedocument.custom-properties+xml"/>',
    extra_rels='<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties" Target="docProps/custom.xml"/>',
)


# ---------------------------------------------------------------------------
# 4. word_properties_complex.docx
#    - content controls (w:sdt) with w:dataBinding pointing into a custom
#      XML data island (customXml/item1.xml) -- the real mechanism behind
#      most "structured data bound into a Word template" integrations
# ---------------------------------------------------------------------------

CUSTOM_XML_ITEM = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<ClaimData xmlns="http://example.com/schemas/claimdata">
  <ClaimNumber>CLM-2026-77410</ClaimNumber>
  <PolicyNumber>HO-4471-9922</PolicyNumber>
  <Adjuster>
    <Name>J. Okafor</Name>
    <Region>Southeast</Region>
  </Adjuster>
  <LossDate>2026-02-14</LossDate>
  <ReserveAmount>18500.00</ReserveAmount>
</ClaimData>"""

CUSTOM_XML_ITEM_PROPS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<ds:datastoreItem ds:itemID="{11111111-2222-3333-4444-555555555555}" xmlns:ds="http://schemas.openxmlformats.org/officeDocument/2006/customXml">
<ds:schemaRefs><ds:schemaRef ds:uri="http://example.com/schemas/claimdata"/></ds:schemaRefs>
</ds:datastoreItem>"""

CUSTOM_XML_ITEM_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps" Target="itemProps1.xml"/>
</Relationships>"""

COMPLEX_PROPS_BODY = """
<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Claim Notice</w:t></w:r></w:p>

<w:p>
  <w:sdt>
    <w:sdtPr>
      <w:alias w:val="Claim Number"/>
      <w:tag w:val="ClaimNumber"/>
      <w:dataBinding w:storeItemID="{{11111111-2222-3333-4444-555555555555}}" w:xpath="/*[local-name()='ClaimData']/*[local-name()='ClaimNumber']"/>
    </w:sdtPr>
    <w:sdtContent>
      <w:r><w:t>CLM-2026-77410</w:t></w:r>
    </w:sdtContent>
  </w:sdt>
</w:p>

<w:p>
  <w:sdt>
    <w:sdtPr>
      <w:alias w:val="Policy Number"/>
      <w:tag w:val="PolicyNumber"/>
      <w:dataBinding w:storeItemID="{{11111111-2222-3333-4444-555555555555}}" w:xpath="/*[local-name()='ClaimData']/*[local-name()='PolicyNumber']"/>
    </w:sdtPr>
    <w:sdtContent>
      <w:r><w:t>HO-4471-9922</w:t></w:r>
    </w:sdtContent>
  </w:sdt>
</w:p>

<w:p>
  <w:sdt>
    <w:sdtPr>
      <w:alias w:val="Adjuster Name"/>
      <w:tag w:val="AdjusterName"/>
      <w:dataBinding w:storeItemID="{{11111111-2222-3333-4444-555555555555}}" w:xpath="/*[local-name()='ClaimData']/*[local-name()='Adjuster']/*[local-name()='Name']"/>
    </w:sdtPr>
    <w:sdtContent>
      <w:r><w:t>J. Okafor</w:t></w:r>
    </w:sdtContent>
  </w:sdt>
</w:p>

<w:p><w:r><w:t>Please contact the adjuster above with any questions regarding this claim.</w:t></w:r></w:p>
"""

build(
    OUT / "word_properties_complex.docx",
    COMPLEX_PROPS_BODY,
    extra_parts={
        "customXml/item1.xml": CUSTOM_XML_ITEM,
        "customXml/itemProps1.xml": CUSTOM_XML_ITEM_PROPS,
        "customXml/_rels/item1.xml.rels": CUSTOM_XML_ITEM_RELS,
    },
    extra_rels='<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" Target="customXml/item1.xml"/>',
    extra_doc_rels='<Relationship Id="rIdCX1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml" Target="../customXml/item1.xml"/>',
)

print(f"Wrote 4 sample documents to {OUT}")
