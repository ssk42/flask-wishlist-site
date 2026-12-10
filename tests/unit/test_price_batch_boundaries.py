"""Each price batch commits independently when another batch fails."""

import pytest

from models import Item, db
from services.price_service import update_stale_prices


@pytest.mark.parametrize("failed_batch", [0, 1])
def test_successful_batch_survives_another_batch_failure(app, user, monkeypatch, failed_batch):
    with app.app_context():
        db.session.add_all([
            Item(description=f"Fixture gift {index}", user_id=user, price=10,
                 link=f"https://example.invalid/fixture-{index}")
            for index in range(26)
        ])
        db.session.commit()

    batches = []

    async def fetch_batch(urls):
        batches.append(tuple(urls))
        if len(batches) - 1 == failed_batch:
            raise RuntimeError("Synthetic batch outage")
        return {url: 12 for url in urls}

    monkeypatch.setattr("services.price_async.fetch_prices_batch", fetch_batch)
    stats = update_stale_prices(app, db, Item)

    assert list(map(len, batches)) == [25, 1]
    succeeded = set(batches[1 - failed_batch])
    assert stats["prices_updated"] == len(succeeded)
    assert stats["errors"] == len(batches[failed_batch])

    with app.app_context():
        items = db.session.scalars(db.select(Item)).all()
        assert {gift.link for gift in items if gift.price == 12} == succeeded
        assert all(gift.price == 10 for gift in items if gift.link not in succeeded)
