"""Add 'Page X of Y' page numbers (centered) to the footer of a .docx file.

Writes a copy with suffix '_paged.docx' alongside the original so the source
is preserved.
"""

from __future__ import annotations

import sys
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


def _make_page_field_run(paragraph, instr_text: str):
    """Append a Word field (e.g. PAGE / NUMPAGES) to the paragraph."""
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_begin)

    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instr_text} "
    run._r.append(instr)

    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run._r.append(fld_sep)

    # Placeholder result shown until Word recalculates fields on open.
    placeholder = OxmlElement("w:t")
    placeholder.text = "1"
    run._r.append(placeholder)

    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_end)


def _add_footer_page_numbers(section) -> None:
    footer = section.footer
    footer.is_linked_to_previous = False
    # Clear existing paragraphs in the footer to avoid duplicate text.
    for p in list(footer.paragraphs):
        p._element.getparent().remove(p._element)
    para = footer.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.add_run("Page ")
    _make_page_field_run(para, "PAGE")
    para.add_run(" of ")
    _make_page_field_run(para, "NUMPAGES")


def add_page_numbers(src: Path, dst: Path) -> None:
    doc = Document(str(src))
    for section in doc.sections:
        _add_footer_page_numbers(section)
    doc.save(str(dst))


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: add_page_numbers.py <input.docx> [output.docx]", file=sys.stderr)
        return 2
    src = Path(sys.argv[1]).resolve()
    if not src.is_file():
        print(f"not a file: {src}", file=sys.stderr)
        return 1
    dst = Path(sys.argv[2]).resolve() if len(sys.argv) >= 3 else src.with_name(
        src.stem + "_paged" + src.suffix
    )
    add_page_numbers(src, dst)
    print(f"wrote {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
