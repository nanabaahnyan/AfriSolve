"""FR-25: downloadable PDF Project Agreement (cost, timeline, deliverables,
forfeiture terms). Uses WeasyPrint per the SRS when its native GTK/Pango
libraries are available; otherwise falls back to a pure-Python reportlab
render so the feature still works on machines (e.g. plain Windows) that
don't have those system libraries installed."""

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
    line(f"Poster Down Payment (20%): {escrow.poster_deposit} GHS")
    line(f"Developer Down Payment (20%): {escrow.developer_deposit} GHS")
    line(f"Platform Escrow Management Fee: {escrow.platform_fee_percent}% of each deposit")
    line("")
    line("Timeline & Deliverables", bold=True)
    line("Progress is tracked at 0% (Accepted), 30%, 50%, 80%, and 100% (Delivered).")
    line("At 100% the poster reviews deliverables and confirms sign-off to release escrow.")
    line("")
    line("Forfeiture Terms", bold=True)
    line("If the developer quits or abandons the project, their 20% deposit is transferred to the poster.")
    line("If the poster quits or cancels the project, their 20% deposit is transferred to the developer.")
    line("Forfeiture transfers are initiated by an AfriSolve Hub administrator via Paystack Transfer.")
    line("")
    line("By checking 'I Agree' in the platform before payment, both parties accept these terms.", size=9)

    doc.showPage()
    doc.save()
    return buffer.getvalue()


def _wrap(text, width):
    import textwrap
    return textwrap.wrap(text, width) or ['']
