from uuid import uuid4

from app.errors import BusinessError, Conflict, Missing
from app.inventory import change_number
from app.jsoncodec import integer, load, text
from app.releases import active

MAX_PAGE_SIZE = 1000


def _sheet(db, sheet_id):
    key = text(sheet_id, "sheet", 80)
    row = db.execute("SELECT * FROM handovers WHERE id=?", (key,)).fetchone()
    if row is None:
        raise Missing("Handover sheet does not exist")
    return dict(row)


def _total_pages(sheet):
    return -(-sheet["total"] // sheet["page_size"])


def _progress(db, sheet):
    row = db.execute(
        "SELECT COUNT(*) AS pages, COALESCE(SUM(items), 0) AS items FROM handover_marks "
        "WHERE sheet=? AND version=?", (sheet["id"], sheet["version"])).fetchone()
    return {"verified_pages": row["pages"], "verified_items": row["items"],
            "total_pages": _total_pages(sheet), "total_items": sheet["total"],
            "pending_items": sheet["pending"]}


def _view(sheet, progress):
    return {"sheet": sheet["id"], "status": sheet["status"], "version": sheet["version"],
            "generation": sheet["generation"], "ceiling": sheet["ceiling"],
            "page_size": sheet["page_size"], "opened_by": sheet["actor"],
            "signed_by": sheet["signer"], **progress}


def _counts(db, water, ceiling):
    row = db.execute(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(CASE WHEN change_no>? THEN 1 ELSE 0 END), 0) AS pending "
        "FROM changes WHERE change_no<=?", (water, ceiling)).fetchone()
    return row["total"], row["pending"]


def _require_version(db, sheet_id, version):
    sheet = _sheet(db, sheet_id)
    if integer(version, "version", 1) != sheet["version"]:
        raise Conflict("Handover sheet version is void", details={"version": sheet["version"]})
    return sheet


def _require_open(sheet):
    if sheet["status"] != "open":
        raise Conflict("Handover sheet is already signed")
    return sheet


def open(db, actor, page_size=500):
    release = active(db)
    if release is None:
        raise Missing("Publish a catalog before opening a handover sheet")
    size = integer(page_size, "page_size", 1, MAX_PAGE_SIZE)
    ceiling = change_number(db)
    total, pending = _counts(db, release["high_water"], ceiling)
    sheet_id = uuid4().hex
    db.execute(
        "INSERT INTO handovers(id,actor,status,version,generation,published_water,ceiling,"
        "page_size,total,pending) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (sheet_id, actor, "open", 1, release["generation"], release["high_water"],
         ceiling, size, total, pending))
    sheet = _sheet(db, sheet_id)
    return _view(sheet, _progress(db, sheet))


def status(db, sheet_id):
    sheet = _sheet(db, sheet_id)
    return _view(sheet, _progress(db, sheet))


def page(db, sheet_id, index=0):
    sheet = _sheet(db, sheet_id)
    index = integer(index, "page")
    pages = _total_pages(sheet)
    if index >= max(pages, 1):
        raise BusinessError("Page is outside the handover sheet")
    rows = db.execute(
        "SELECT change_no, document_id, sequence, body, withdrawn FROM changes "
        "WHERE change_no<=? ORDER BY change_no LIMIT ? OFFSET ?",
        (sheet["ceiling"], sheet["page_size"], index * sheet["page_size"])).fetchall()
    items = [{"change": row["change_no"], "id": row["document_id"], "sequence": row["sequence"],
              "withdrawn": bool(row["withdrawn"]), "pending": row["change_no"] > sheet["published_water"],
              "record": load(row["body"])} for row in rows]
    return {"sheet": sheet["id"], "version": sheet["version"], "generation": sheet["generation"],
            "page": index, "items": items, "pending": sum(item["pending"] for item in items),
            "has_more": index + 1 < pages}


def verify(db, actor, sheet_id, version, index):
    sheet = _require_open(_require_version(db, sheet_id, version))
    index = integer(index, "page")
    if index >= _total_pages(sheet):
        raise BusinessError("Page is outside the handover sheet")
    items = min(sheet["page_size"], sheet["total"] - index * sheet["page_size"])
    recorded = db.execute(
        "INSERT OR IGNORE INTO handover_marks(sheet,version,page,actor,items) VALUES (?,?,?,?,?)",
        (sheet["id"], sheet["version"], index, actor, items)).rowcount == 1
    return {**_view(sheet, _progress(db, sheet)), "page": index, "recorded": recorded}


def reversion(db, sheet_id, version):
    sheet = _require_open(_require_version(db, sheet_id, version))
    release = active(db)
    ceiling = change_number(db)
    if ceiling == sheet["ceiling"] and release["generation"] == sheet["generation"]:
        raise Conflict("Handover sheet is already at the latest version")
    total, pending = _counts(db, release["high_water"], ceiling)
    new_version = sheet["version"] + 1
    marks = db.execute("SELECT page,actor,items FROM handover_marks WHERE sheet=? AND version=?",
                       (sheet["id"], sheet["version"])).fetchall()
    carried = 0
    for mark in marks:
        # A full page is identical in the new version. A partial tail page grows when
        # new amendments arrive, so its verification must be redone.
        if total == sheet["total"] or (mark["page"] + 1) * sheet["page_size"] <= sheet["total"]:
            db.execute("INSERT INTO handover_marks(sheet,version,page,actor,items) VALUES (?,?,?,?,?)",
                       (sheet["id"], new_version, mark["page"], mark["actor"], mark["items"]))
            carried += 1
    db.execute(
        "UPDATE handovers SET version=?,generation=?,published_water=?,ceiling=?,total=?,pending=? "
        "WHERE id=?",
        (new_version, release["generation"], release["high_water"], ceiling, total, pending,
         sheet["id"]))
    updated = _sheet(db, sheet["id"])
    return {**_view(updated, _progress(db, updated)), "carried_pages": carried}


def sign(db, actor, sheet_id, version):
    sheet = _require_version(db, sheet_id, version)
    if sheet["status"] == "signed":
        return {**_view(sheet, _progress(db, sheet)), "recorded": False}
    progress = _progress(db, sheet)
    if progress["verified_pages"] != progress["total_pages"]:
        raise Conflict("Handover sheet has unverified pages", details=progress)
    db.execute("UPDATE handovers SET status='signed', signer=? WHERE id=?", (actor, sheet["id"]))
    updated = _sheet(db, sheet["id"])
    return {**_view(updated, _progress(db, updated)), "recorded": True}
