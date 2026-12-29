// Cross-page micro-behaviors, delegated at document level so they also
// work inside HTMX-swapped partials. The production CSP blocks inline
// event handlers, so templates declare these hooks with data-*
// attributes and classes instead (@spec GIV-CLM-021):
//
//   form[data-confirm-message]  - ask before submitting; the message is
//                                 the attribute's value.
//   form[data-item-form]        - on submit, disable the submit button
//                                 and swap in its data-saving-label.
//   .js-split-amount            - button that fills the input named by
//                                 data-target with data-amount.
//   .js-img-fallback            - image that swaps to data-fallback-src
//                                 once if it fails to load.
//   .js-history-back            - link that navigates back in history.

// Saving-state swap: disable the form's submit button and, when it
// declares a saving label, show it with a spinner.
function armSavingButton(form) {
    var button = form.querySelector('button[type="submit"]');
    if (button && !button.disabled) {
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
        if (button.dataset.savingLabel) {
            button.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> ' + button.dataset.savingLabel;
        }
    }
}

document.addEventListener('submit', function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement)) {
        return;
    }
    if (form.dataset.confirmMessage &&
        !window.confirm(form.dataset.confirmMessage)) {
        event.preventDefault();
        return;
    }
    var button = form.querySelector('button[type="submit"]');
    if (form.hasAttribute('data-item-form') ||
        (button && button.dataset.savingLabel)) {
        armSavingButton(form);
    }
});

document.addEventListener('click', function (event) {
    var amountButton = event.target.closest('.js-split-amount');
    if (amountButton) {
        var input = document.getElementById(amountButton.dataset.target);
        if (input) {
            input.value = amountButton.dataset.amount;
        }
        return;
    }
    var backLink = event.target.closest('.js-history-back');
    if (backLink) {
        event.preventDefault();
        window.history.back();
    }
});

// Image error events do not bubble; capture phase still sees them.
document.addEventListener('error', function (event) {
    var img = event.target;
    if (img && img.classList && img.classList.contains('js-img-fallback') &&
        !img.dataset.fallbackApplied) {
        img.dataset.fallbackApplied = 'true';
        img.src = img.dataset.fallbackSrc;
    }
}, true);

// @spec VW-RSP-007: dismiss the desktop sidebar without moving keyboard focus.
(function () {
    var sidebar = document.querySelector('.sidebar');
    if (!sidebar) {
        return;
    }
    sidebar.addEventListener('pointerleave', function () {
        sidebar.classList.remove('is-hover-dismissed');
    });
    sidebar.addEventListener('focusout', function (event) {
        if (!sidebar.contains(event.relatedTarget)) {
            sidebar.classList.remove('is-focus-dismissed');
        }
    });
    var supportsKeyboardExpansion = window.CSS && CSS.supports &&
        CSS.supports('selector(.sidebar:has(:focus-visible))');
    document.addEventListener('keydown', function (event) {
        if (event.key !== 'Escape' || event.defaultPrevented || document.querySelector('.modal.show, dialog[open]')) {
            return;
        }
        if (sidebar.matches(':hover')) {
            sidebar.classList.add('is-hover-dismissed');
        }
        if (supportsKeyboardExpansion && sidebar.contains(document.activeElement) &&
            document.activeElement.matches(':focus-visible')) {
            sidebar.classList.add('is-focus-dismissed');
        }
    });
}());

// A dialog can reopen for another gift before the earlier request completes.
// Remove old actions immediately, and let only the latest response populate it.
(function () {
    var requests = new WeakMap();

    function giftDialogTarget(event) {
        var target = event.detail.target;
        return target instanceof HTMLElement && target.hasAttribute('data-gift-dialog-content') ? target : null;
    }

    function renderState(target, templateId) {
        var template = document.getElementById(templateId);
        target.replaceChildren(template.content.cloneNode(true));
    }

    document.addEventListener('htmx:beforeRequest', function (event) {
        var target = giftDialogTarget(event);
        if (target) {
            requests.set(target, event.detail.xhr);
            renderState(target, 'gift-dialog-loading');
        }
    });

    document.addEventListener('htmx:beforeSwap', function (event) {
        var target = giftDialogTarget(event);
        if (target && requests.get(target) !== event.detail.xhr) {
            event.preventDefault();
        }
    });

    document.addEventListener('htmx:afterRequest', function (event) {
        var target = giftDialogTarget(event);
        if (!target || requests.get(target) !== event.detail.xhr) {
            return;
        }
        requests.delete(target);
        // HTMX 1.9 does not set failed on a network error; XHR reports status 0.
        if (event.detail.failed || event.detail.xhr.status === 0) {
            renderState(target, 'gift-dialog-error');
        }
    });
}());

// Quick View's claim buttons target the current page's card. On a confirmed
// update close the dialog and focus the replacement card's trigger.
// @spec GIV-CLM-025, GIV-CLM-027
document.addEventListener('DOMContentLoaded', function () {
    var modal = document.getElementById('quickViewModal');
    if (!modal) {
        return;
    }
    var openCount = 0;
    var modalShown = false;
    var origin = new WeakMap();

    modal.addEventListener('show.bs.modal', function () {
        openCount += 1;
        modalShown = false;
    });
    modal.addEventListener('shown.bs.modal', function () {
        modalShown = true;
    });

    function quickViewAction(event) {
        var button = event.detail.elt;
        return button instanceof HTMLElement && button.hasAttribute('data-quick-view-action') ? button : null;
    }

    function didUpdate(event) {
        return event.detail.xhr.getResponseHeader('X-Wishlist-Quick-View-Result') === 'updated';
    }

    document.addEventListener('htmx:beforeRequest', function (event) {
        if (quickViewAction(event)) {
            origin.set(event.detail.xhr, openCount);
        }
    });

    document.addEventListener('htmx:beforeSwap', function (event) {
        // A sign-in redirect or a server error is not a replacement card.
        if (origin.has(event.detail.xhr) && !didUpdate(event)) {
            event.detail.shouldSwap = false;
        }
    });

    document.addEventListener('htmx:afterRequest', function (event) {
        var button = quickViewAction(event);
        if (!button || origin.get(event.detail.xhr) !== openCount || !modal.classList.contains('show')) {
            return;
        }
        if (!didUpdate(event)) {
            var message = modal.querySelector('[data-quick-view-error]');
            if (message) {
                var xhr = event.detail.xhr;
                if (xhr.status === 409 && xhr.getResponseHeader('X-Wishlist-Quick-View-Result') === 'rejected') {
                    message.textContent = xhr.responseText + ' Close and reopen the gift for the latest status.';
                }
                message.hidden = false;
            }
            return;
        }
        var requestOpenCount = origin.get(event.detail.xhr);
        var cardId = button.getAttribute('hx-target').slice(1);
        function closeUpdatedGift() {
            if (requestOpenCount !== openCount || !modal.classList.contains('show')) {
                return;
            }
            var replacement = document.getElementById(cardId);
            var trigger = replacement && replacement.querySelector('[data-bs-target="#quickViewModal"]');
            var instance = window.bootstrap.Modal.getInstance(modal);
            if (instance) {
                if (trigger) {
                    modal.addEventListener('hidden.bs.modal', function () { trigger.focus(); }, { once: true });
                }
                instance.hide();
            }
        }
        // @spec GIV-CLM-031: Bootstrap ignores hide() during the opening
        // transition. Finish this action when the same dialog is shown.
        if (modalShown) {
            closeUpdatedGift();
        } else {
            modal.addEventListener('shown.bs.modal', closeUpdatedGift, { once: true });
        }
    });
});
