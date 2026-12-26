"""Fixed, independently authored document families for Phase 2."""
from io import BytesIO

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


HTML_DOCUMENTS = {
    "/accounts/westmere": """
    <!doctype html><html><body>
    <main><article><h1>Westmere Water Members Report</h1>
    <section><h2>Cash and investments</h2><div class="statement">
    <p>Amounts are stated in millions of pounds sterling.</p>
    <table><caption>Liquidity at the reporting date</caption>
    <thead>
      <tr><th rowspan="2">Division</th><th rowspan="2">Line item</th>
          <th scope="colgroup" colspan="2">Audited</th><th scope="colgroup" colspan="2">Operating plan</th></tr>
      <tr><th scope="col">2025</th><th scope="col">2024</th><th scope="col">2025</th><th scope="col">2024</th></tr>
    </thead>
    <tbody>
      <tr><th scope="rowgroup" rowspan="2">Network</th><th scope="row">Unrestricted cash</th>
          <td>7.90</td><td>8.04</td><td>6.55</td><td>6.80</td></tr>
      <tr><th scope="row">Collateral posted</th><td>(2.41)<sup>a</sup></td><td>(1.95)</td><td>—</td><td></td></tr>
    </tbody><tfoot><tr><td colspan="6">(a) Restricted until completion of the northern pumping station.</td></tr></tfoot>
    </table></div></section></article></main>
    """,
    "/district/allocations": """
    <!doctype html><html><body><main><h1>Trent Basin Works Committee</h1>
    <section><h2>September capital reconciliation</h2><p>Values in thousands of euros.</p>
    <table>
      <thead>
        <tr><th rowspan="2">Area</th><th rowspan="2">Scheme</th><th id="window" colspan="2">September 2026</th></tr>
        <tr><th id="approved" scope="col">Approved</th><th id="spent" scope="col">Spent</th></tr>
      </thead>
      <tbody>
        <tr><th scope="rowgroup" rowspan="0">Quays</th><th scope="row">South ramp</th>
            <td headers="window approved">13,260</td><td headers="window spent">12,901</td></tr>
        <tr><th scope="row">Crane road resurfacing</th><td headers="window approved">2,880</td>
            <td headers="window spent">(34)</td></tr>
      </tbody>
      <tbody><tr><th scope="rowgroup">Parks</th><th scope="row">Tern habitat boardwalk</th>
            <td colspan="2" headers="window approved spent">Not started</td></tr></tbody>
    </table></section></main>
    """,
    "/manual/mercury": """
    <!doctype html><html><body><nav>Other manuals</nav><main>
    <article><h1>Mercury Cabinet Service Manual</h1>
    <section><h2>Maintenance procedure</h2>
    <div class="text">The <strong>isolation lock</strong> has a <span>blue witness mark</span> when fully seated.</div>
    <dl><dt>Deferred start</dt><dd>Wait until the oil return gauge reads zero before restarting.</dd></dl>
    <div><section><h3>Humidity logger</h3>
      <p>The inspection sheet lists the cabinet serial number. The humidity logger stores 288 samples in its circular buffer.
      Retrieve the history through the service console.</p>
    </section></div></section></article></main>
    """,
    "/permits/embankment": """
    <!doctype html><html><body><main><article><h1>East Embankment Temporary Occupancy Ordinance</h1>
    <section><h2>Part II: temporary access</h2><article>
    <h3>Fenced storage</h3>
    <blockquote><p>A storage permit expires at sunset on the final day. However, a permit issued for frost protection
    remains valid until noon on the next working day. Vehicles must clear the approach lane.</p></blockquote>
    <p>A replacement permit is printed on buff stock.</p></article></section></article></main>
    """,
    "/bulletin/field-survey": """
    <!doctype html><html><body><main><h1>Estuary Station May Bulletin</h1>
    <section><h2>Tracer monitoring at the eastern gate</h2><p>Samples were taken at half-hour intervals.</p>
    <figure><img src="/plot.svg" alt="Tracer concentration by location">
    <figcaption>Figure 4. The highest tracer concentration was 18.6 mg/L at station E7.</figcaption></figure>
    </section></main>
    """,
}


def line_set(pdf, left, top, lines):
    pdf.setFont("Helvetica", 10)
    for index, line in enumerate(lines):
        pdf.drawString(left, top - index * 15, line)


def engineering_circular() -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter, invariant=1)
    pdf.setFont("Helvetica-Bold", 20)
    pdf.drawString(46, 747, "Northbridge Compressor Service Circular")
    line_set(pdf, 46, 707, [
        "Drive coupling access is limited to authorized staff.",
        "Remove the inspection cover after isolation.",
        "Inspect witness marks before tightening.",
    ])
    line_set(pdf, 326, 707, [
        "Store the grease cartridge at room temperature.",
        "Discard empty cartridges in a labeled drum.",
        "Record the batch number in the parts ledger.",
    ])
    pdf.showPage()
    pdf.setFont("Helvetica-Bold", 19)
    pdf.drawString(46, 747, "Pre-commissioning Acceptance and Closeout")
    line_set(pdf, 46, 708, [
        "Two technicians must sign the change log.",
        "The log remains with the control cabinet.",
        "Retain the original worksheet for 30 days.",
    ])
    line_set(pdf, 326, 708, [
        "The bypass valve remains fully open.",
        "Measure the intake pressure after ten minutes.",
        "Enter the value in the commissioning register.",
    ])
    pdf.save()
    return buffer.getvalue()


def ruled_ledger() -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter, invariant=1)
    pdf.setFont("Helvetica-Bold", 19)
    pdf.drawString(49, 747, "Wye Transit Year-End Ledger")
    line_set(pdf, 49, 694, ["Amounts shown in thousands of Australian dollars."])
    x = (49, 249, 365, 487)
    y = (667, 640, 614, 588, 562)
    for index, point in enumerate(y):
        pdf.line(x[1] if index == 1 else x[0], point, x[-1], point)
    for index, point in enumerate(x):
        pdf.line(point, y[-1], point, y[1] if index == 2 else y[0])
    line_set(pdf, 56, 638, ["Ledger account"])
    line_set(pdf, 256, 650, ["Audited financial year"])
    line_set(pdf, 256, 624, ["2025"])
    line_set(pdf, 372, 624, ["2024"])
    for vertical, label, first, second in [
        (597, "Deferred fare refunds", "(1,418)", "(1,203)"),
        (571, "Fare cash held in trust", "24,410", "23,202"),
    ]:
        line_set(pdf, 56, vertical, [label])
        line_set(pdf, 256, vertical, [first])
        line_set(pdf, 372, vertical, [second])
    pdf.save()
    return buffer.getvalue()


def borderless_ledger() -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter, invariant=1)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(51, 741, "Shore Point Program Accounts")
    line_set(pdf, 51, 699, ["Figures in millions of Canadian dollars."])
    pdf.drawCentredString(328, 677, "2024")
    pdf.drawCentredString(435, 677, "2023")
    for vertical, label, first, second in [
        (654, "Emergency shelter renewal", "9.82", "7.10"),
        (633, "Field vehicle retirements", "(0.58)", "(0.19)"),
        (612, "Dock electrification", "17.40", "11.68"),
    ]:
        pdf.drawString(51, vertical, label)
        pdf.drawCentredString(328, vertical, first)
        pdf.drawCentredString(435, vertical, second)
    pdf.save()
    return buffer.getvalue()


PDF_DOCUMENTS = {
    "/circular/northbridge.pdf": engineering_circular,
    "/ledger/wye.pdf": ruled_ledger,
    "/accounts/shore.pdf": borderless_ledger,
}
