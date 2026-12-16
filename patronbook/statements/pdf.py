"""PDF member statements and the one-page options sheet, drawn with ReportLab.

ReportLab needs no system libraries, so PDFs work the same on a laptop, in CI and in
the Docker image.
"""

from __future__ import annotations

import io
from decimal import Decimal

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from patronbook.coop.models import Cooperative
from patronbook.money import format_bp, format_cents
from patronbook.statements.builder import MemberStatement
from patronbook.version import build_info

INK = colors.HexColor("#1b1d1c")
MUTED = colors.HexColor("#5f6663")
BRAND = colors.HexColor("#1f6f4a")
BRAND_SOFT = colors.HexColor("#e8f2ec")
RULE = colors.HexColor("#d9dcd9")
PAPER_TINT = colors.HexColor("#f6f5f1")
SERIES = {
    "collective": colors.HexColor("#257de0"),
    "cash": colors.HexColor("#f47230"),
    "held": colors.HexColor("#00b894"),
}


def _clean(text: str) -> str:
    """Helvetica has no Unicode minus sign; use the ASCII hyphen in PDFs."""
    return str(text).replace("−", "-")


def money(cents: int | None) -> str:
    return "-" if cents is None else _clean(format_cents(cents))


def _styles():
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "title",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=18,
            leading=22,
            textColor=INK,
            alignment=0,
            spaceAfter=2,
        ),
        "kicker": ParagraphStyle(
            "kicker",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8,
            leading=10,
            textColor=BRAND,
            spaceAfter=2,
        ),
        "h2": ParagraphStyle(
            "h2",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11.5,
            leading=14,
            textColor=INK,
            spaceBefore=12,
            spaceAfter=6,
        ),
        "body": ParagraphStyle(
            "body",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12.5,
            textColor=INK,
        ),
        "small": ParagraphStyle(
            "small",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=10,
            textColor=MUTED,
        ),
        "right": ParagraphStyle(
            "right",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9,
            leading=12,
            textColor=INK,
            alignment=TA_RIGHT,
        ),
        "figure": ParagraphStyle(
            "figure",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=15,
            leading=18,
            textColor=INK,
        ),
        "figlabel": ParagraphStyle(
            "figlabel",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.5,
            leading=9.5,
            textColor=MUTED,
        ),
    }


def _footer(canvas, doc, coop: Cooperative, title: str):
    canvas.saveState()
    width, _ = doc.pagesize
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.5)
    canvas.line(doc.leftMargin, 0.55 * inch, width - doc.rightMargin, 0.55 * inch)
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(MUTED)
    canvas.drawString(doc.leftMargin, 0.4 * inch, _clean(f"{coop.name} · {title}"))
    canvas.drawRightString(
        width - doc.rightMargin,
        0.4 * inch,
        _clean(f"Page {doc.page} · Prepared with Patronbook {build_info().label}"),
    )
    canvas.restoreState()


def _figure_cells(figures, styles, col_width):
    cells = []
    for label, value, note in figures:
        cells.append(
            [
                Paragraph(_clean(label), styles["figlabel"]),
                Paragraph(_clean(value), styles["figure"]),
                Paragraph(_clean(note), styles["small"]),
            ]
        )
    table = Table([cells], colWidths=[col_width] * len(cells))
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PAPER_TINT),
                ("LINEBEFORE", (1, 0), (-1, -1), 2, colors.white),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    return table


def _data_table(rows, col_widths, *, numeric_from=1, total_row=False, header_bg=BRAND_SOFT):
    table = Table(rows, colWidths=col_widths, repeatRows=1)
    style = [
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("BACKGROUND", (0, 0), (-1, 0), header_bg),
        ("ALIGN", (numeric_from, 0), (-1, -1), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, 0), 0.75, BRAND),
        ("LINEBELOW", (0, 1), (-1, -1), 0.25, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    if total_row:
        style += [
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("LINEABOVE", (0, -1), (-1, -1), 0.75, INK),
        ]
    table.setStyle(TableStyle(style))
    return table


def _schedule_chart(schedule: list[tuple[int, int]], width: float, height: float = 90):
    """Columns of money still held, one per planned payout year."""
    drawing = Drawing(width, height)
    if not schedule:
        return drawing
    top = max(c for _, c in schedule) or 1
    plot_h = height - 28
    base_y = 14
    n = len(schedule)
    band = width / max(n, 1)
    bar_w = min(24, band * 0.6)
    drawing.add(Rect(0, base_y, width, 0.5, fillColor=RULE, strokeColor=None))
    for i, (year, cents) in enumerate(schedule):
        x = i * band + (band - bar_w) / 2
        h = max(1.5, plot_h * cents / top)
        drawing.add(Rect(x, base_y, bar_w, h, fillColor=BRAND, strokeColor=None, rx=2, ry=2))
        drawing.add(
            String(
                x + bar_w / 2,
                base_y + h + 3,
                money(cents).split(".")[0],
                fontName="Helvetica",
                fontSize=6.5,
                fillColor=INK,
                textAnchor="middle",
            )
        )
        drawing.add(
            String(
                x + bar_w / 2,
                3,
                str(year) if year else "Unscheduled",
                fontName="Helvetica",
                fontSize=7,
                fillColor=MUTED,
                textAnchor="middle",
            )
        )
    return drawing


def statement_pdf(statement: MemberStatement) -> bytes:
    s = _styles()
    buf = io.BytesIO()
    coop = statement.coop
    member = statement.member
    fy = statement.fiscal_year
    title = f"{fy.label} capital account statement" if fy else "Capital account statement"
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.7 * inch,
        rightMargin=0.7 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.8 * inch,
        title=f"{title} — {member.name}",
        author=coop.name,
        subject="Patronage allocation and internal capital account",
        creator=f"Patronbook {build_info().label}",
    )
    width = doc.width
    story = []

    header = Table(
        [
            [
                [
                    Paragraph(_clean(coop.name.upper()), s["kicker"]),
                    Paragraph(_clean(title), s["title"]),
                    Paragraph(_clean(coop.address_line), s["small"]),
                ],
                [
                    Paragraph(f"<b>{_clean(member.name)}</b>", s["right"]),
                    Paragraph(
                        _clean(
                            " · ".join(
                                p
                                for p in [
                                    member.member_number and f"Member {member.member_number}",
                                    member.email,
                                ]
                                if p
                            )
                        ),
                        ParagraphStyle("r2", parent=s["small"], alignment=TA_RIGHT),
                    ),
                    Paragraph(
                        f"Issued {statement.generated_on:%B %-d, %Y}",
                        ParagraphStyle("r3", parent=s["small"], alignment=TA_RIGHT),
                    ),
                ],
            ]
        ],
        colWidths=[width * 0.62, width * 0.38],
    )
    header.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("LINEBELOW", (0, 0), (-1, 0), 1.5, BRAND),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story += [header, Spacer(1, 12)]

    a = statement.allocation
    if a and fy:
        next_payout = statement.account.next_payout
        figures = [
            (
                f"Allocated to you for {fy.label}",
                money(a.allocated_cents),
                f"{a.share_percent}% of member patronage",
            ),
            ("Paid to you in cash", money(a.cash_cents), statement.cash_status),
            (
                f"Held from {fy.label}",
                money(statement.this_year_held_cents),
                f"Planned payout in {a.due_year}" if a.due_year else "Nothing held",
            ),
            (
                "Your capital account today",
                money(statement.held_cents),
                f"Next payout {next_payout.due_year}: {money(next_payout.outstanding_cents)}"
                if next_payout and next_payout.due_year
                else "No payouts scheduled",
            ),
        ]
    else:
        next_payout = statement.account.next_payout
        figures = [
            ("Your capital account today", money(statement.held_cents), "Still held for you"),
            ("Paid out to you so far", money(statement.total_paid_out_cents), "From earlier years"),
            (
                "Next planned payout",
                money(next_payout.outstanding_cents) if next_payout else "-",
                f"In {next_payout.due_year}" if next_payout and next_payout.due_year else "",
            ),
        ]
    story.append(_figure_cells(figures, s, width / len(figures)))

    if a and fy and fy.adopted_scenario:
        sc = fy.adopted_scenario
        net = fy.net_margin_cents or 0
        pool = statement.year_pool_cents
        story.append(Paragraph(f"How your {fy.label} allocation was worked out", s["h2"]))
        basis = {
            "hours": f"{a.hours:,.2f} hours worked",
            "wages": f"{money(a.wages_cents)} in gross wages",
            "blend": f"{a.hours:,.2f} hours and {money(a.wages_cents)} in wages",
        }[fy.basis]
        rows = [
            ["Step", "Amount"],
            [f"The co-op's {fy.label} net margin from member work", money(net)],
            [f"Kept in the collective reserve ({format_bp(sc.collective_bp)})", money(net - pool)],
            [f"Shared among members by patronage ({format_bp(sc.individual_bp)})", money(pool)],
            [f"Your share: {basis} = {a.share_percent}% of the total", money(a.allocated_cents)],
            [f"Paid in cash ({format_bp(sc.cash_bp)})", money(a.cash_cents)],
            [
                f"Held in your capital account, planned payout in {a.due_year}"
                if a.due_year
                else "Held in your capital account",
                money(a.retained_cents),
            ],
        ]
        story.append(_data_table(rows, [width * 0.75, width * 0.25]))
        story.append(
            Paragraph(
                _clean(
                    f"The members chose Option {sc.label} ({sc.summary}) on "
                    f"{fy.adopted_on:%B %-d, %Y}."
                ),
                s["small"],
            )
        )

    if statement.schedule:
        story.append(Paragraph("When the money held for you is planned to be paid", s["h2"]))
        story.append(_schedule_chart(statement.schedule, width))
        story.append(
            Paragraph(
                "Planned years are set when each allocation is made. The board pays them out "
                "when the co-op can afford to; your statement will show any change.",
                s["small"],
            )
        )

    if statement.history:
        story.append(Paragraph("Your capital account, year by year", s["h2"]))
        rows = [["Year", "Allocated", "Cash paid", "Held", "Paid out", "Still held", "Payout year"]]
        for h in statement.history:
            al = h.allocation
            rows.append(
                [
                    f"{al.fiscal_year.label}{' (brought forward)' if al.is_opening else ''}",
                    money(al.allocated_cents),
                    money(al.cash_cents),
                    money(al.retained_cents),
                    money(h.redeemed_cents),
                    money(h.outstanding_cents) if not al.is_loss else "-",
                    str(al.due_year or "-"),
                ]
            )
        rows.append(
            [
                "Total",
                "",
                "",
                "",
                money(statement.total_paid_out_cents),
                money(statement.held_cents),
                "",
            ]
        )
        cw = width / 7
        story.append(
            _data_table(
                rows,
                [cw * 1.6, cw, cw * 0.9, cw * 0.9, cw * 0.9, cw * 0.9, cw * 0.8],
                total_row=True,
            )
        )

    explainer = [
        Paragraph("What this statement means", s["h2"]),
        Paragraph(
            "<b>Your capital account is not a bank account.</b> It is the co-op's record of "
            "money you earned through your work that the co-op is still using. The co-op "
            "owes it to you and plans to pay it out in the year shown. It does not earn "
            "interest and you cannot withdraw it early, except as your bylaws allow (for "
            "example, when you leave).",
            s["body"],
        ),
        Spacer(1, 5),
    ]
    if statement.is_qualified:
        explainer.append(
            Paragraph(
                "<b>Taxes.</b> The whole allocation, including the part held in your account, "
                "counts as income in the year you receive this notice. The cash portion is "
                "paid partly so you can cover that tax. The co-op will send you Form 1099-PATR "
                "showing the total in Box 1. When the held amount is paid out later, it is not "
                "taxed again.",
                s["body"],
            )
        )
    else:
        explainer.append(
            Paragraph(
                "<b>Taxes.</b> The cash portion counts as income this year. The part held in "
                "your account was issued with a nonqualified notice, so it is taxed when it is "
                "paid out to you, and will appear in Box 5 of Form 1099-PATR that year.",
                s["body"],
            )
        )
    explainer += [
        Spacer(1, 5),
        Paragraph(
            _clean(
                f"Questions? Contact {coop.contact_email or coop.name}. This statement is "
                "information, not tax advice."
            ),
            s["small"],
        ),
    ]
    story.append(KeepTogether(explainer))

    doc.build(
        story,
        onFirstPage=lambda c, d: _footer(c, d, coop, f"{title} — {member.name}"),
        onLaterPages=lambda c, d: _footer(c, d, coop, f"{title} — {member.name}"),
    )
    return buf.getvalue()


def _checkbox(size: float = 14) -> Drawing:
    drawing = Drawing(size, size)
    drawing.add(
        Rect(0, 0, size, size, fillColor=None, strokeColor=INK, strokeWidth=1.2, rx=2, ry=2)
    )
    return drawing


def _split_bar(result, width: float, largest: int) -> Drawing:
    """One stacked bar: collective, paid in cash, held — scaled to the largest option."""
    height = 16
    drawing = Drawing(width, height)
    alloc = result.allocation
    parts = [
        ("collective", max(alloc.collective_cents, 0)),
        ("cash", max(alloc.total_cash_cents, 0)),
        ("held", max(alloc.total_retained_cents, 0)),
    ]
    total = sum(v for _, v in parts) or 1
    scale = width * (total / max(largest, 1))
    x = 0.0
    for key, value in parts:
        w = scale * value / total
        if w <= 0:
            continue
        drawing.add(
            Rect(x, 2, max(w - 1.5, 0.5), height - 4, fillColor=SERIES[key], strokeColor=None)
        )
        x += w
    return drawing


def comparison_pdf(context: dict) -> bytes:
    s = _styles()
    fy = context["fy"]
    coop = Cooperative.load()
    results = context["ok_results"]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(letter),
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.75 * inch,
        title=f"{fy.label} patronage options",
        author=coop.name,
        creator=f"Patronbook {build_info().label}",
    )
    width = doc.width
    totals = context["totals"]
    story = [
        Paragraph(_clean(coop.name.upper()), s["kicker"]),
        Paragraph(f"{fy.label} patronage: options for the member vote", s["title"]),
        Paragraph(
            _clean(
                f"Net margin to allocate {money(fy.net_margin_cents)} · "
                f"{totals['members']} members · {totals['hours']:,.2f} hours · "
                f"prepared {context['generated_on']:%B %-d, %Y}"
            ),
            s["small"],
        ),
        Spacer(1, 10),
    ]

    if not results:
        story.append(Paragraph("No option can be calculated yet.", s["body"]))
    else:
        n = len(results)
        label_w = width * 0.30
        col_w = (width - label_w) / n
        head = [""] + [f"Option {r.scenario.label}" for r in results]
        rows = [
            head,
            ["Split (individual / collective)"] + [r.scenario.split_label for r in results],
            ["Paid in cash now"] + [format_bp(r.scenario.cash_bp) for r in results],
            ["Years held before payout"] + [str(r.scenario.retention_years) for r in results],
            ["To the collective reserve"] + [money(r.allocation.collective_cents) for r in results],
            ["To members' accounts"] + [money(r.allocation.individual_pool_cents) for r in results],
            ["   paid in cash"] + [money(r.allocation.total_cash_cents) for r in results],
            ["   held in capital accounts"]
            + [money(r.allocation.total_retained_cents) for r in results],
            ["Planned payout year"] + [str(r.allocation.due_year or "-") for r in results],
            ["Split at a glance"]
            + [_split_bar(r, col_w - 14, context["largest"]) for r in results],
        ]
        per = context["per_thousand"]
        if per:
            rows.append(
                ["For every 1,000 hours worked: allocated"] + [money(p["allocated"]) for p in per]
            )
            rows.append(
                ["   cash now / held"] + [f"{money(p['cash'])} / {money(p['held'])}" for p in per]
            )
        rows.append(["Your vote (tick one)"] + [_checkbox() for _ in results])
        table = Table(rows, colWidths=[label_w] + [col_w] * n)
        style = [
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 11),
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 9),
            ("TEXTCOLOR", (0, 0), (-1, -1), INK),
            ("ALIGN", (1, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("BACKGROUND", (0, 0), (-1, 0), BRAND_SOFT),
            ("LINEBELOW", (0, 0), (-1, 0), 1, BRAND),
            ("LINEBELOW", (0, 1), (-1, -2), 0.25, RULE),
            ("FONTNAME", (0, 5), (-1, 5), "Helvetica-Bold"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("BOX", (1, -1), (-1, -1), 0.25, RULE),
            ("ROWHEIGHT", (0, -1), (-1, -1), 30),
        ]
        for i in range(1, n + 1):
            style.append(("LINEBEFORE", (i, 0), (i, -1), 0.25, RULE))
        table.setStyle(TableStyle(style))
        story.append(table)
        legend = " · ".join(
            f'<font color="{SERIES[k].hexval().replace("0x", "#")}">■</font> {label}'
            for k, label in [
                ("collective", "Collective reserve"),
                ("cash", "Paid in cash"),
                ("held", "Held in capital accounts"),
            ]
        )
        story.append(Spacer(1, 4))
        story.append(Paragraph(legend, s["small"]))
        story.append(Spacer(1, 8))
        story.append(
            Paragraph(
                "<b>Before you vote.</b> Members pay income tax on their whole allocation in "
                "the year it is made, including the part held in their capital account. The cash "
                "portion helps cover that tax; qualified notices require at least 20% in cash. "
                "The collective reserve belongs to the co-op as a whole and is never paid out to "
                "individual members.",
                s["body"],
            )
        )
        warnings = [w for r in results for w in r.warnings]
        for w in warnings:
            story.append(Paragraph(_clean(f"Note: {w}"), s["small"]))

        story.append(PageBreak())
        story.append(Paragraph(f"{fy.label}: what each option means for each member", s["h2"]))
        member_head = ["Member", "Hours"]
        for r in results:
            member_head += [f"{r.scenario.label}: allocated", "cash", "held"]
        member_rows = [member_head]
        for row in context["rows"]:
            line = [_clean(row["member"].name), f"{Decimal(row['hours']):,.2f}"]
            for share in row["shares"]:
                if share:
                    line += [
                        money(share.allocated_cents),
                        money(share.cash_cents),
                        money(share.retained_cents),
                    ]
                else:
                    line += ["-", "-", "-"]
            member_rows.append(line)
        name_w = width * 0.2
        hours_w = width * 0.07
        rest = (width - name_w - hours_w) / (3 * n)
        story.append(_data_table(member_rows, [name_w, hours_w] + [rest] * (3 * n), numeric_from=1))

    doc.build(
        story,
        onFirstPage=lambda c, d: _footer(c, d, coop, f"{fy.label} patronage options"),
        onLaterPages=lambda c, d: _footer(c, d, coop, f"{fy.label} patronage options"),
    )
    return buf.getvalue()
