---
status: OK
---

# feed-filtering Arrow

## Artifacts
- **LLD**: [docs/intent/boundary-viewer/feed-filtering.md](../../intent/boundary-viewer/feed-filtering.md)
- **EARS Specs**: [docs/intent/boundary-viewer/feed-filtering/feed-filtering-specs.md](../../intent/boundary-viewer/feed-filtering/feed-filtering-specs.md)

## ORM Cleanup Coverage

- **Requirements**: VW-FEED-009–014.
- **Tests**: `tests/unit/test_orm_query_cleanup.py`.

## Literal description matching

- **Requirement**: VW-FEED-005; archived item scope remains OWN-ITEM-012.
- **Tests**: `tests/unit/test_literal_item_search.py`, `tests/browser/test_items_filtering.py`.
- **Code**: `items_list` in `blueprints/items.py`, `list_items` in `blueprints/api_v1.py`.
