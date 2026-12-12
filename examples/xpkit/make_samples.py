"""Generate the demo data: problem input files plus a 4.6 and a 23.4 output
folder with realistic differences. Run from the kit root:
    python samples/make_samples.py
"""
from pathlib import Path

HERE = Path(__file__).parent
good = (HERE / "inputs/policies_good.xml").read_text(encoding="utf-8")

# 1. BOM + DOCTYPE + bad data (duplicate key, bad date, premium mismatch, AUTO without BI)
bad = good.replace('<?xml version="1.0" encoding="UTF-8"?>\n',
                   '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE PolicyBatch SYSTEM "policy.dtd">\n')
bad = bad.replace("POL-1002", "POL-1001", 1)
bad = bad.replace("<ExpirationDate>2028-01-01", "<ExpirationDate>2026-13-01", 1)
bad = bad.replace("<Total>1276.00</Total>", "<Total>1300.00</Total>")
bad = bad.replace('<Coverage code="BI"><Limit>100000</Limit><Premium>412.50</Premium></Coverage>',
                  '<Coverage code="UM"><Limit>100000</Limit><Premium>412.50</Premium></Coverage>')
bad = bad.replace("<Name>Ana Morales</Name>", "<Name>Ana Morales → Trust</Name>")
(HERE / "inputs/policies_bad.xml").write_bytes(b"\xef\xbb\xbf" + bad.encode("utf-8"))

# 2. Not well-formed: control character (common from mainframe/COBOL extracts)
ctrl = good.replace("400 Elm St", "400 Elm St\x1a")
(HERE / "inputs_broken").mkdir(exist_ok=True)
(HERE / "inputs_broken/policies_ctrlchar.xml").write_bytes(ctrl.encode("utf-8"))


# 3. Output folders
def index_xml(version, generated, total, eff, forms, extra=""):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<DocumentIndex>
  <JobId>{'J20261201083000' if version == '4.6' else 'J20261201091500'}</JobId>
  <ProductVersion>{version}</ProductVersion>
  <GeneratedAt>{generated}</GeneratedAt>
  <Document id="POL-1001" type="DEC_PAGE">
    <PolicyNumber>POL-1001</PolicyNumber>
    <EffectiveDate>{eff}</EffectiveDate>
    <TotalPremium>{total}</TotalPremium>
    <PageCount>2</PageCount>
    <Forms>{forms}</Forms>{extra}
    <DeliveryChannel>PRINT</DeliveryChannel>
  </Document>
</DocumentIndex>
"""


forms_a = '<Form id="PP0001"/><Form id="PP0301"/>'
forms_b = '<Form id="PP0301"/><Form id="PP0001"/>'  # same forms, different order
v46 = HERE / "outputs/v46"
v234 = HERE / "outputs/v234"
for d in (v46, v234):
    d.mkdir(parents=True, exist_ok=True)

(v46 / "POL-1001_J20261201083000.xml").write_text(
    index_xml("4.6", "2026-12-01T08:30:00", "1000.00", "01/01/2027", forms_a,
              "\n    <Mailing><Zip>73301</Zip></Mailing>"), encoding="utf-8")
(v234 / "POL-1001_J20261201091500.xml").write_text(
    index_xml("23.4", "2026-12-01T09:15:00", "1000.0", "2027-01-01", forms_b), encoding="utf-8")

(v46 / "job_summary.txt").write_text(
    "Run started: 2026-12-01 08:30\nDocuments: 2\nPages: 4\nErrors: 0\n", encoding="utf-8")
(v234 / "job_summary.txt").write_text(
    "Run started: 2026-12-01 09:15\nDocuments: 2\nPages: 5\nErrors: 0\n", encoding="utf-8")

(v46 / "POL-1002.xml").write_text(index_xml("4.6", "x", "1276.00", "2027-02-15", ""), encoding="utf-8")
(v234 / "POL-1002.xml").write_text(index_xml("23.4", "y", "1276.00", "2027-02-15", ""), encoding="utf-8")

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    def pdf(path, pages, font="Helvetica", printed="Printed on 2026-12-01 08:30"):
        c = canvas.Canvas(str(path), pagesize=letter)
        for i, lines in enumerate(pages, 1):
            c.setFont(font, 11)
            y = 720
            for ln in lines:
                c.drawString(72, y, ln)
                y -= 16
            c.drawString(72, 60, f"{printed}   Page {i} of {len(pages)}")
            c.showPage()
        c.save()

    p1 = ["DECLARATIONS - POL-1001", "Named insured: Ana Morales", "Total premium: $1,000.00"]
    p2 = ["SCHEDULE OF FORMS", "PP0001 Personal Auto Policy", "PP0301 Loss Payable"]
    pdf(v46 / "POL-1001_J20261201083000.pdf", [p1, p2])
    pdf(v234 / "POL-1001_J20261201091500.pdf", [p1, p2], printed="Printed on 2026-12-01 09:15")
    p1b = ["DECLARATIONS - POL-1002", "Named insured: Jose Nunez", "Total premium: $1,276.00"]
    pdf(v46 / "POL-1002.pdf", [p1b, ["SCHEDULE OF FORMS", "HO0003 Homeowners 3"]])
    pdf(v234 / "POL-1002.pdf", [p1b, ["SCHEDULE OF FORMS", "HO0003 Homeowners 3"],
                                ["(continued)"]], font="Times-Roman")
except ImportError:
    print("reportlab not installed - PDF samples skipped")

print("samples generated")
