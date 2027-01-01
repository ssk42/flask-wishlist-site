---
status: OK
---

# item-claiming Arrow

## Artifacts
- **LLD**: [docs/intent/boundary-giver/item-claiming.md](../../intent/boundary-giver/item-claiming.md)
- **EARS Specs**: [docs/intent/boundary-giver/item-claiming/item-claiming-specs.md](../../intent/boundary-giver/item-claiming/item-claiming-specs.md)

## ORM Cleanup Coverage

- **Requirements**: GIV-CLM-009, GIV-CLM-012–017.
- **Tests**: `tests/unit/test_orm_query_cleanup.py`.

## First-party core asset delivery

- **Requirement**: GIV-CLM-032 (alongside GIV-CLM-018 and GIV-CLM-019).
- **Tests**: `tests/unit/test_local_browser_assets.py`, `tests/browser/test_quick_view_actions_csp.py` with all off-origin requests blocked, and `tests/unit/test_verify_public_wishlist_assets.py` for exact public delivery, and `tests/unit/test_verify_home_server_images.py` for candidate image admission.
- **Code**: `templates/base.html`, `config.py`, `app.py`, `scripts/verify-public-wishlist-assets.py`, `scripts/verify-home-server-images.py`, versioned `static/vendor/` files and integrity manifest.
