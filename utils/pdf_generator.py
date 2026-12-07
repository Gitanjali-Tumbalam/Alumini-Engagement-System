import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

PDF_OUTPUT_FOLDER = 'pdfs'

NAVY = HexColor('#0b1220')
BLUE = HexColor('#2563eb')
GREY = HexColor('#6b7280')


def generate_invitation_pdf(alumnus, event):
    """
    Generates a personalized PDF invitation for one alumnus + one event.
    alumnus: dict with 'name', 'email'
    event: dict with 'title', 'description', 'event_date', 'event_time', 'venue'

    Returns the saved filename (not full path).
    """
    os.makedirs(PDF_OUTPUT_FOLDER, exist_ok=True)

    safe_name = "".join(c for c in alumnus['name'] if c.isalnum() or c in (' ', '_')).strip().replace(' ', '_')
    filename = f"invite_{event['event_id']}_{alumnus['alumni_id']}_{safe_name}.pdf"
    filepath = os.path.join(PDF_OUTPUT_FOLDER, filename)

    c = canvas.Canvas(filepath, pagesize=A4)
    width, height = A4

    # ---------- Header band ----------
    c.setFillColor(NAVY)
    c.rect(0, height - 45 * mm, width, 45 * mm, fill=1, stroke=0)

    c.setFillColor(HexColor('#ffffff'))
    c.setFont('Helvetica-Bold', 22)
    c.drawString(25 * mm, height - 22 * mm, "AlumniConnect")
    c.setFont('Helvetica', 11)
    c.setFillColor(HexColor('#cbd5e1'))
    c.drawString(25 * mm, height - 30 * mm, "You're Invited")

    # ---------- Body ----------
    y = height - 65 * mm
    c.setFillColor(NAVY)
    c.setFont('Helvetica-Bold', 18)
    c.drawString(25 * mm, y, event.get('title', 'Alumni Event'))

    y -= 12 * mm
    c.setFont('Helvetica', 12)
    c.setFillColor(HexColor('#1f2937'))
    c.drawString(25 * mm, y, f"Dear {alumnus['name']},")

    y -= 8 * mm
    c.setFont('Helvetica', 11)
    c.setFillColor(GREY)
    intro = "You are cordially invited to attend the following event organized by AlumniConnect."
    c.drawString(25 * mm, y, intro)

    # ---------- Event details box ----------
    y -= 14 * mm
    box_top = y
    box_height = 38 * mm
    c.setFillColor(HexColor('#f8fafc'))
    c.roundRect(25 * mm, box_top - box_height, width - 50 * mm, box_height, 4 * mm, fill=1, stroke=0)

    detail_y = box_top - 10 * mm
    c.setFont('Helvetica-Bold', 11)
    c.setFillColor(NAVY)

    event_date = event.get('event_date')
    date_str = event_date.strftime('%d %B %Y') if hasattr(event_date, 'strftime') else str(event_date)
    event_time = event.get('event_time_display', '')

    details = [
        f"Date: {date_str}" + (f"   |   Time: {event_time}" if event_time else ''),
        f"Venue: {event.get('venue') or 'To be announced'}",
    ]
    for line in details:
        c.setFont('Helvetica', 11)
        c.setFillColor(HexColor('#1f2937'))
        c.drawString(32 * mm, detail_y, line)
        detail_y -= 8 * mm

    if event.get('description'):
        c.setFont('Helvetica', 10)
        c.setFillColor(GREY)
        desc = event['description'][:180]
        c.drawString(32 * mm, detail_y, desc)

    # ---------- Footer ----------
    y = box_top - box_height - 16 * mm
    c.setFont('Helvetica', 10)
    c.setFillColor(GREY)
    c.drawString(25 * mm, y, "Please log in to your Alumni Portal to RSVP for this event.")

    c.setFont('Helvetica-Oblique', 9)
    c.setFillColor(HexColor('#9ca3af'))
    c.drawString(25 * mm, 20 * mm, "Regards, GLS University Alumni Cell")

    c.showPage()
    c.save()

    return filename


def generate_report_pdf(summary, event_breakdown):
    """
    Generates a downloadable engagement summary report PDF.
    summary: dict with total_alumni, total_events, total_invitations, total_rsvps
    event_breakdown: list of dicts with title, event_date, invitations_sent,
                      accepted_count, declined_count, maybe_count, no_response_count

    Returns an in-memory BytesIO buffer (not saved to disk).
    """
    import io
    buffer = io.BytesIO()

    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    # ---------- Header ----------
    c.setFillColor(NAVY)
    c.rect(0, height - 35 * mm, width, 35 * mm, fill=1, stroke=0)
    c.setFillColor(HexColor('#ffffff'))
    c.setFont('Helvetica-Bold', 20)
    c.drawString(20 * mm, height - 18 * mm, "AlumniConnect")
    c.setFont('Helvetica', 11)
    c.setFillColor(HexColor('#cbd5e1'))
    c.drawString(20 * mm, height - 26 * mm, "Alumni Engagement Report")

    from datetime import datetime as _dt
    c.setFont('Helvetica', 9)
    c.drawRightString(width - 20 * mm, height - 18 * mm, _dt.now().strftime('%d %B %Y'))

    y = height - 50 * mm

    # ---------- Summary cards ----------
    c.setFont('Helvetica-Bold', 13)
    c.setFillColor(NAVY)
    c.drawString(20 * mm, y, "Summary")
    y -= 10 * mm

    cards = [
        ("Total Alumni", summary.get('total_alumni', 0)),
        ("Total Events", summary.get('total_events', 0)),
        ("Invitations Sent", summary.get('total_invitations', 0)),
        ("Total RSVPs", summary.get('total_rsvps', 0)),
    ]
    card_width = (width - 40 * mm - 3 * 6 * mm) / 4
    x = 20 * mm
    for label, value in cards:
        c.setFillColor(HexColor('#f8fafc'))
        c.roundRect(x, y - 22 * mm, card_width, 22 * mm, 3 * mm, fill=1, stroke=0)
        c.setFillColor(BLUE)
        c.setFont('Helvetica-Bold', 16)
        c.drawString(x + 4 * mm, y - 10 * mm, str(value))
        c.setFillColor(GREY)
        c.setFont('Helvetica', 8)
        c.drawString(x + 4 * mm, y - 18 * mm, label)
        x += card_width + 6 * mm

    y -= 35 * mm

    # ---------- Per-event RSVP breakdown table ----------
    c.setFont('Helvetica-Bold', 13)
    c.setFillColor(NAVY)
    c.drawString(20 * mm, y, "Event RSVP Breakdown")
    y -= 10 * mm

    headers = ["Event", "Date", "Sent", "Accepted", "Declined", "Maybe", "No Resp."]
    col_widths = [55 * mm, 25 * mm, 16 * mm, 20 * mm, 20 * mm, 16 * mm, 18 * mm]

    def draw_row(values, y_pos, bold=False, bg=None):
        x = 20 * mm
        if bg:
            c.setFillColor(bg)
            c.rect(20 * mm, y_pos - 5 * mm, sum(col_widths), 7 * mm, fill=1, stroke=0)
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', 8.5)
        c.setFillColor(NAVY if bold else HexColor('#1f2937'))
        for val, cw in zip(values, col_widths):
            c.drawString(x + 2 * mm, y_pos - 2.5 * mm, str(val)[:28])
            x += cw

    draw_row(headers, y, bold=True, bg=HexColor('#eff6ff'))
    y -= 8 * mm

    if not event_breakdown:
        c.setFont('Helvetica-Oblique', 9)
        c.setFillColor(GREY)
        c.drawString(20 * mm, y, "No events yet.")
    else:
        for row in event_breakdown:
            if y < 25 * mm:
                c.showPage()
                y = height - 25 * mm
            date_str = row['event_date'].strftime('%d %b %Y') if hasattr(row['event_date'], 'strftime') else str(row['event_date'])
            responded = (row.get('accepted_count') or 0) + (row.get('declined_count') or 0) + (row.get('maybe_count') or 0)
            no_response = max((row.get('invitations_sent') or 0) - responded, 0)
            draw_row([
                row['title'], date_str,
                row.get('invitations_sent') or 0,
                row.get('accepted_count') or 0,
                row.get('declined_count') or 0,
                row.get('maybe_count') or 0,
                no_response
            ], y)
            y -= 7 * mm

    # ---------- Footer ----------
    c.setFont('Helvetica-Oblique', 8)
    c.setFillColor(GREY)
    c.drawString(20 * mm, 15 * mm, "Generated by AlumniConnect -- GLS University Alumni Cell")

    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer