# FR-25: PDF Project Agreement — WeasyPrint when GTK/Pango is available, else a pure-Python reportlab fallback.

from django.template.loader import render_to_string


def render_agreement_pdf(escrow):
    html = render_to_string('problems/agreement_pdf.html', {
        'escrow': escrow,
        'problem': escrow.problem,
    })

    try:
        from weasyprint import HTML
        return HTML(string=html).write_pdf()
    except Exception:
        return _render_with_reportlab(escrow)


def _render_with_reportlab(escrow):
    import io
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    problem = escrow.problem
    buffer = io.BytesIO()
    doc = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 25 * mm

    def line(text, size=10, gap=6 * mm, bold=False):
        nonlocal y
        doc.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
        for wrapped in _wrap(text, 95):
            doc.drawString(20 * mm, y, wrapped)
            y -= gap

    line("AfriSolve Hub — Project Agreement", size=16, bold=True, gap=10 * mm)
    line(f"Project: {problem.title}", bold=True)
    line(f"Poster: {problem.poster.username}    Developer: {problem.assigned_developer.username if problem.assigned_developer else 'N/A'}")
    line(f"Agreed Total Cost: {escrow.agreed_cost} GHS")
    line(f"Poster Upfront Deposit ({escrow.funding_percent_choice}%): {escrow.full_deposit_amount()} GHS")
    line("The developer pays nothing upfront.")
    line(f"Platform Escrow Management Fee: {escrow.platform_fee_percent}% of each released amount")
    line("")
    line("Milestones & Release", bold=True)
    line("Funds release progressively as each project milestone is confirmed by the poster/admin,")
    line("in proportion to that milestone's weight, never exceeding what has actually been deposited.")
    if escrow.funding_percent_choice == 70:
        line("Since only 70% was funded upfront, the poster must pay the remaining 30% before the")
        line("final milestone(s) can be released.")
    line("")
    line("Forfeiture Terms", bold=True)
    line("If the developer quits or abandons the project, the remaining un-released escrow balance")
    line("is refunded to the poster.")
    line("If the poster quits or cancels the project, the remaining un-released escrow balance is")
    line("paid out to the developer.")
    line("All forfeiture/refund transfers are initiated by an AfriSolve Hub administrator via Paystack Transfer.")
    line("")
    line("By checking 'I Agree' in the platform before payment, both parties accept these terms.", size=9)

    doc.showPage()
    doc.save()
    return buffer.getvalue()


def _wrap(text, width):
    import textwrap
    return textwrap.wrap(text, width) or ['']
