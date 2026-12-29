"""A download's workbook follows its own request, not later edits."""
from hashlib import sha256
from io import BytesIO

import pytest
from openpyxl import load_workbook

from models import Item, User, db


def workbook_rows(body):
    with BytesIO(body) as stream:
        workbook = load_workbook(stream, read_only=True)
        try:
            return list(workbook.active.values)
        finally:
            workbook.close()


# @spec VW-FEED-016
@pytest.mark.parametrize(
    "endpoint,description_index",
    [("/export_items", 1), ("/export_my_status_updates", 0)],
    ids=["all-gifts", "my-status-updates"],
)
def test_an_open_excel_download_is_not_replaced_by_the_next_download(
    app, client, tmp_path, monkeypatch, endpoint, description_index,
):
    monkeypatch.chdir(tmp_path)
    with app.app_context():
        viewer = User(name="Workbook viewer", email="workbook-viewer@example.invalid")
        recipient = User(name="Workbook recipient", email="workbook-recipient@example.invalid")
        db.session.add_all([viewer, recipient])
        db.session.flush()
        gift = Item(description="Original fixture gift", user_id=recipient.id, last_updated_by_id=viewer.id,
                    status="Claimed", priority="High", price=20)
        db.session.add(gift)
        db.session.add_all([
            Item(description=sha256(f"fixture item {i}".encode()).hexdigest(),
                 user_id=recipient.id, last_updated_by_id=viewer.id, status="Claimed", priority="Low")
            for i in range(320)
        ])
        db.session.commit()
        viewer_id, gift_id = viewer.id, gift.id
    with client.session_transaction() as session:
        session["_user_id"], session["_fresh"] = str(viewer_id), True

    with client.get(endpoint, buffered=False) as original:
        assert original.status_code == 200
        assert int(original.headers["Content-Length"]) > 8192
        with app.app_context():
            db.session.get(Item, gift_id).description = "Edited fixture gift"
            db.session.commit()
        with client.get(endpoint) as edited:
            assert edited.status_code == 200
            assert edited.headers["Content-Disposition"] == original.headers["Content-Disposition"]
            edited_rows = workbook_rows(edited.data)
        original_rows = workbook_rows(original.data)

    assert len(original_rows) == len(edited_rows) == 322
    original_names = {row[description_index] for row in original_rows[1:]}
    edited_names = {row[description_index] for row in edited_rows[1:]}
    assert original_names - edited_names == {"Original fixture gift"}
    assert edited_names - original_names == {"Edited fixture gift"}
    assert not list(tmp_path.iterdir())
