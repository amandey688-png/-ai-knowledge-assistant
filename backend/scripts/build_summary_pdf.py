"""Renders docs/executive_summary.md to docs/executive_summary.pdf.

Run from backend/:  python scripts/build_summary_pdf.py
"""
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate

DOCS = Path(__file__).resolve().parent.parent.parent / "docs"
styles = getSampleStyleSheet()
title = ParagraphStyle("t", parent=styles["Title"], fontSize=15, spaceAfter=6)
heading = ParagraphStyle("h", parent=styles["Heading2"], fontSize=10.5, spaceBefore=6, spaceAfter=2)
body = ParagraphStyle("b", parent=styles["BodyText"], fontSize=9.2, leading=12.2, spaceAfter=2)

story, words = [], 0
for block in (DOCS / "executive_summary.md").read_text(encoding="utf-8").split("\n\n"):
    block = block.strip()
    if block.startswith("## "):
        story.append(Paragraph(block[3:], heading))
    elif block.startswith("# "):
        story.append(Paragraph(block[2:], title))
    elif block:
        words += len(block.split())
        story.append(Paragraph(block, body))

SimpleDocTemplate(str(DOCS / "executive_summary.pdf"), pagesize=A4, title="Executive Summary",
                  leftMargin=20 * mm, rightMargin=20 * mm, topMargin=16 * mm, bottomMargin=14 * mm).build(story)
print(f"wrote executive_summary.pdf ({words} words of body text)")
