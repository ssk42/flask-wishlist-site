"""Each price batch commits independently when another batch fails."""

import pytest
from sqlalchemy import select

from models import Item, PriceHistory, db
from services.price_service import update_stale_prices


@pytest.mark.parametrize("failed_batch", [0, 1])
# @spec AUTO-PRC-007, AUTO-PRC-009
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


# @spec AUTO-PRC-009
def test_completed_batch_is_committed_before_the_next_fetch(app, user, monkeypatch):
    class SyntheticTaskStop(BaseException):
        """Simulate a task stopping without reaching the normal final commit."""

    with app.app_context():
        gifts = [Item(description=f"Fixture gift {index}", user_id=user, price=10,
                      link=f"https://example.invalid/fixture-{index}") for index in range(26)]
        db.session.add_all(gifts)
        db.session.flush()
        # The incoming prices are already present in recent history. This
        # exercises the chunk commit even when no history row needs writing.
        db.session.add_all([PriceHistory(item_id=gift.id, price=12, source="auto") for gift in gifts])
        db.session.commit()

    batches = []

    async def fetch_batch(urls):
        batches.append(tuple(urls))
        if len(batches) == 2:
            # A new connection observes committed prices, not ORM identity-map state.
            with db.engine.connect() as reader:
                visible = dict(reader.execute(select(Item.link, Item.price)).all())
            assert {link for link, price in visible.items() if price == 12} == set(batches[0])
            assert visible[urls[0]] == 10
            raise SyntheticTaskStop
        return {url: 12 for url in urls}

    monkeypatch.setattr("services.price_async.fetch_prices_batch", fetch_batch)
    with pytest.raises(SyntheticTaskStop):
        update_stale_prices(app, db, Item)

    assert list(map(len, batches)) == [25, 1]
    with app.app_context():
        prices = dict(db.session.execute(select(Item.link, Item.price)).all())
        assert {link for link, price in prices.items() if price == 12} == set(batches[0])
        assert prices[batches[1][0]] == 10
