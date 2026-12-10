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

// @spec VW-RSP-007: let Escape dismiss the desktop hover overlay without moving focus.
(function () {
    var sidebar = document.querySelector('.sidebar');
    if (!sidebar) {
        return;
    }
    sidebar.addEventListener('pointerleave', function () {
        sidebar.classList.remove('is-hover-dismissed');
    });
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && !event.defaultPrevented &&
            sidebar.matches(':hover') && !document.querySelector('.modal.show, dialog[open]')) {
            sidebar.classList.add('is-hover-dismissed');
        }
    });
}());

// Quick View's claim buttons target the current page's card. On a confirmed
// update close the dialog and focus the replacement card's trigger.
document.addEventListener('DOMContentLoaded', function () {
    var modal = document.getElementById('quickViewModal');
    if (!modal) {
        return;
    }
    var openCount = 0;
    var origin = new WeakMap();

    modal.addEventListener('show.bs.modal', function () {
        openCount += 1;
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
        var replacement = document.getElementById(button.getAttribute('hx-target').slice(1));
        var trigger = replacement && replacement.querySelector('[data-bs-target="#quickViewModal"]');
        var instance = window.bootstrap.Modal.getInstance(modal);
        if (instance) {
            if (trigger) {
                modal.addEventListener('hidden.bs.modal', function () { trigger.focus(); }, { once: true });
            }
            instance.hide();
        }
    });
});
