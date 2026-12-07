"""Monthly PPM sheet as Excel: the month's jobs in week blocks (like the screen and the paper form), each job's
photos placed INSIDE cells - one photo per column (Photo 1, Photo 2 ...), shrunk to fit, centred, and set to move
and size with their cell (sorting / resizing keeps them in place). Works in every Excel version and LibreOffice."""
import io
from datetime import date
from pathlib import Path

import xlsxwriter
from sqlalchemy import select

from .clock import local_now
from .db import db_session
from .models import MaintenancePhoto

STATUS = {"done": "Done", "overdue": "Overdue", "due": "Due", "upcoming": "Upcoming", "cancelled": "Cancelled",
          "pending": "Pending"}
STATUS_FILL = {"done": "#E3F4E8", "overdue": "#FBE3E3", "due": "#FFF3D6", "upcoming": "#EEF3FB", "cancelled": "#EEEEEE"}
COLS = [("S.no", 6), ("Date (day)", 13), ("Equipment", 26), ("System", 15), ("Frequency", 12), ("Assigned to", 18),
        ("Status", 11), ("Done on", 12), ("Performed by", 18), ("Result", 12), ("Remarks", 30)]
PHOTO_W = 20            # photo column width (characters) ≈ 145 px
PHOTO_ROW_PT = 96       # row height (points) of a job with photos ≈ 128 px
PAD = 4                 # px around a photo inside its cell
THUMB_MAX = 480         # longest side (px) a photo is stored at - sharp when enlarged, small file


def _col_px(width):
    return int(width * 7 + 5)


def _row_px(points):
    return int(points * 96 / 72)


def _thumb(path):
    """(jpeg bytes, width px, height px) of a photo shrunk for the workbook; the original when Pillow is missing."""
    try:
        from PIL import Image, ImageOps
    except ImportError:  # pragma: no cover - Pillow is in requirements.txt
        data = path.read_bytes()
        return data, None, None
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.thumbnail((THUMB_MAX, THUMB_MAX))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82, optimize=True, dpi=(96, 96))
        return buf.getvalue(), im.width, im.height


def _photos_of(items):
    ids = [pid for i in items for pid in (i.get("photo_ids") or [])]
    if not ids:
        return {}
    rows = db_session.scalars(select(MaintenancePhoto).where(MaintenancePhoto.id.in_(ids))).all()
    return {p.id: p for p in rows}


def _fmt_day(s):
    return date.fromisoformat(s).strftime("%a %d %b") if s else ""


def _fmt_date(s):
    return date.fromisoformat(s).strftime("%d %b %Y") if s else ""


def build(data, photo_dir: Path) -> bytes:
    """`data`: month_sheet_data(...). `photo_dir`: UPLOAD_DIR/maintenance. Returns the .xlsx bytes."""
    items = [i for w in data["weeks"] for i in w["items"]]
    photos = _photos_of(items)
    n_photo = max([len(i.get("photo_ids") or []) for i in items] + [1])
    ncol = len(COLS) + n_photo
    mall = data["mall"]

    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet(f"PPM {data['year']}-{data['month']:02d}")
    f_title = wb.add_format({"bold": True, "font_size": 14, "font_color": "#1F4E79"})
    f_sub = wb.add_format({"font_color": "#555555"})
    f_week = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F4E79", "border": 1})
    f_head = wb.add_format({"bold": True, "bg_color": "#DCE6F1", "border": 1, "text_wrap": True, "valign": "vcenter"})
    f_cell = wb.add_format({"border": 1, "text_wrap": True, "valign": "vcenter"})
    f_none = wb.add_format({"border": 1, "italic": True, "font_color": "#888888", "align": "center"})
    f_status = {k: wb.add_format({"border": 1, "bold": True, "valign": "vcenter", "align": "center", "bg_color": c})
                for k, c in STATUS_FILL.items()}
    f_missing = wb.add_format({"border": 1, "font_color": "#A00000", "valign": "vcenter", "align": "center",
                               "text_wrap": True})

    for c, (_, w) in enumerate(COLS):
        ws.set_column(c, c, w)
    ws.set_column(len(COLS), ncol - 1, PHOTO_W)
    box_w, box_h = _col_px(PHOTO_W), _row_px(PHOTO_ROW_PT)

    ws.merge_range(0, 0, 0, ncol - 1, data["title"], f_title)
    ws.merge_range(1, 0, 1, ncol - 1, f"{mall['code']} · {mall['name']}   |   Jobs {data['total']} · done {data['done']} · "
                                      f"overdue {data['overdue']}   |   exported {local_now():%d %b %Y %H:%M}", f_sub)
    r = 3
    for w in data["weeks"]:
        rng = f"{date.fromisoformat(w['start']):%d %b} – {date.fromisoformat(w['end']):%d %b}"
        ws.merge_range(r, 0, r, ncol - 1, f"{w['label']}   ({rng})", f_week)
        r += 1
        heads = [h for h, _ in COLS] + [f"Photo {k + 1}" for k in range(n_photo)]
        for c, h in enumerate(heads):
            ws.write(r, c, h, f_head)
        r += 1
        if not w["items"]:
            ws.merge_range(r, 0, r, ncol - 1, "No PPM this week", f_none)
            r += 2
            continue
        for n, t in enumerate(w["items"], start=1):
            pids = t.get("photo_ids") or []
            values = [n, _fmt_day(t["alert_date"]), t["asset"]["name"], t["asset"].get("category", ""),
                      t.get("frequency_label", ""), (t.get("assigned_user") or {}).get("name", ""),
                      None, _fmt_date(t.get("done_date")), t.get("performed_by", ""),
                      (t.get("result") or "").replace("_", " ").capitalize(),
                      t.get("remarks") or t.get("cancel_reason") or ""]
            for c, v in enumerate(values):
                if c == 6:
                    st = t["status"]
                    ws.write(r, c, STATUS.get(st, st.title()), f_status.get(st, f_cell))
                else:
                    ws.write(r, c, v, f_cell)
            for k in range(n_photo):
                ws.write_blank(r, len(COLS) + k, None, f_cell)
            if pids:
                ws.set_row(r, PHOTO_ROW_PT)
            for k, pid in enumerate(pids):
                p = photos.get(pid)
                path = photo_dir / str(p.task_id) / p.stored_name if p else None
                if path is None or not path.is_file():
                    ws.write(r, len(COLS) + k, "photo missing", f_missing)
                    continue
                try:
                    img, iw, ih = _thumb(path)
                except Exception:  # unreadable image file
                    ws.write(r, len(COLS) + k, "photo unreadable", f_missing)
                    continue
                opts = {"image_data": io.BytesIO(img), "object_position": 1,
                        "description": f"{t['asset']['name']} – photo {k + 1}"}
                if iw and ih:
                    scale = min((box_w - 2 * PAD) / iw, (box_h - 2 * PAD) / ih)
                    opts.update(x_scale=scale, y_scale=scale,
                                x_offset=int((box_w - iw * scale) / 2), y_offset=int((box_h - ih * scale) / 2))
                ws.insert_image(r, len(COLS) + k, f"photo{pid}.jpg", opts)
            r += 1
        r += 1

    ws.set_landscape()
    ws.set_paper(9)  # A4
    ws.fit_to_pages(1, 0)
    ws.repeat_rows(0, 1)
    wb.close()
    return buf.getvalue()
