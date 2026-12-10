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
