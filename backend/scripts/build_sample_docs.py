"""Generates the PDF and DOCX sample documents so the repo has one of each format.

Run from backend/:  python scripts/build_sample_docs.py
The outputs are committed, so this only needs re-running when the text below changes.
"""
from pathlib import Path

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).resolve().parent.parent / "sample_docs"

# (heading, [paragraphs]); None = page break (PDF only)
TRAVEL = [
    ("1 Purpose and scope", [
        "This policy covers business travel by all Meridian Works employees. Version 2.1, effective 1 January 2026. Owner: Finance.",
        "Any trip with an estimated total cost above INR 50,000 needs written approval from the department head before booking.",
    ]),
    ("2 Air and rail travel", [
        "Economy class must be booked for all flights shorter than 6 hours. Premium economy is allowed for flights of 6 hours or longer. Business class is not reimbursed.",
        "Flights should be booked at least 14 days before travel. Rail travel is reimbursed up to AC 2-tier class.",
    ]),
    ("3 Hotel accommodation", [
        "Hotel stays are reimbursed up to INR 6,000 per night in metro cities (Mumbai, Delhi, Bengaluru, Chennai, Kolkata, Hyderabad) and up to INR 4,000 per night in all other cities.",
        "For international travel the hotel limit is USD 180 per night.",
    ]),
    None,
    ("4 Meals and daily allowance", [
        "The meal allowance for domestic travel is INR 1,200 per day. For international travel the daily allowance is USD 75 per day. Alcohol is not reimbursed.",
    ]),
    ("5 Local transport", [
        "Taxi and cab fares are reimbursed up to INR 1,500 per day. Use of a personal car is reimbursed at INR 12 per kilometre.",
    ]),
    ("6 Submitting a claim", [
        "Claims must be submitted within 30 days of the trip end date. Claims submitted later than 30 days are rejected unless the department head approves an exception.",
        "An original receipt is required for every expense above INR 500. Approved claims are paid within 10 working days.",
    ]),
    ("7 Travel advance", [
        "An employee can request a travel advance of up to 80 percent of the estimated trip cost. The advance must be settled within 15 days of return.",
    ]),
]

IT = [
    ("Purpose", [
        "This policy explains how Meridian Works employees must use company laptops, accounts and networks. Version 4.0, effective 1 March 2026. Owner: IT.",
    ]),
    ("Passwords and sign-in", [
        "Passwords must be at least 12 characters long and must be changed every 90 days. Passwords must never be shared.",
        "Multi-factor authentication is mandatory for email, VPN and all cloud applications.",
    ]),
    ("Laptops and devices", [
        "Company laptops are replaced every 4 years. A lost or stolen device must be reported to IT within 2 hours.",
        "For hardware faults such as a battery, charger or screen problem, raise an IT ticket. If a repair takes more than 2 working days, IT provides a loaner laptop.",
        "USB storage devices are disabled by default. An exception needs approval from the IT Lead.",
    ]),
    ("Software", [
        "Only software approved by IT may be installed. Requests for new software are raised as an IT ticket and are reviewed within 5 working days.",
    ]),
    ("Network and remote work", [
        "The company VPN must be used whenever an employee works outside the office. Public Wi-Fi may be used only with the VPN connected.",
    ]),
    ("IT support response times", [
        "High priority tickets receive a first response within 4 business hours. Medium priority tickets receive a first response within 1 business day. Low priority tickets receive a first response within 3 business days.",
    ]),
    ("Acceptable use", [
        "Limited personal use of company devices is allowed if it does not affect work or security. Company systems must not be used for illegal content, crypto mining or running a personal business.",
    ]),
]


def build_pdf():
    styles = getSampleStyleSheet()
    story = [Paragraph("TRAVEL AND REIMBURSEMENT POLICY", styles["Title"]), Spacer(1, 12)]
    for item in TRAVEL:
        if item is None:
            story.append(PageBreak())
            continue
        heading, paras = item
        story.append(Paragraph(heading, styles["Heading2"]))
        for p in paras:
            story += [Paragraph(p, styles["BodyText"]), Spacer(1, 6)]
    SimpleDocTemplate(str(OUT / "travel_reimbursement_policy.pdf"), pagesize=A4,
                      title="Travel and Reimbursement Policy").build(story)


def build_docx():
    doc = Document()
    doc.add_heading("IT Usage Policy", 0)
    for heading, paras in IT:
        doc.add_heading(heading, 1)
        for p in paras:
            doc.add_paragraph(p)
    doc.save(str(OUT / "it_usage_policy.docx"))


if __name__ == "__main__":
    build_pdf()
    build_docx()
    print("wrote", [p.name for p in OUT.iterdir()])
