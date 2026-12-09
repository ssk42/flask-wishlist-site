// Item form behavior: "Autofill from URL" fetches page metadata and
// fills the form. Shared by the submit and edit item pages. External
// because the production CSP blocks inline script (@spec GIV-CLM-021).
// The submit button's saving state is handled by app-behaviors.js via
// the form's data-item-form attribute.
var autofillBtn = document.getElementById('autofill-btn');
if (autofillBtn) {
    autofillBtn.addEventListener('click', async function () {
        const form = this.form;
        const linkInput = form.querySelector('#link');
        const url = linkInput.value;
        if (!url) {
            alert('Please enter a URL first');
            return;
        }

        const btn = this;
        const originalText = btn.innerHTML;
        // @spec OWN-ITEM-023: users can keep typing while metadata is fetched.
        const fields = {};
        const originalValues = {};
        for (const name of ['description', 'price', 'image_url', 'category']) {
            fields[name] = form.querySelector('#' + name);
            originalValues[name] = fields[name]?.value;
        }
        const edited = new Set();
        const recordEdit = (event) => edited.add(event.target);
        const sameLink = () => !edited.has(linkInput) && linkInput.value === url;
        const untouched = (name) => fields[name] && !edited.has(fields[name]) &&
            fields[name].value === originalValues[name];
        form.addEventListener('input', recordEdit);
        form.addEventListener('change', recordEdit);
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Fetching...';

        try {
            const response = await fetch('/api/fetch-metadata', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': form.querySelector('input[name="csrf_token"]').value
                },
                body: JSON.stringify({ url: url })
            });

            const data = await response.json();
            if (!sameLink()) return;
            if (data.error) {
                console.error(data.error);
                alert('Could not fetch details. Please fill manually.');
            } else {
                if (data.title && untouched('description')) {
                    // Truncate if too long (DB limit 750)
                    fields.description.value = data.title.substring(0, 749);
                }
                if (data.price && untouched('price')) fields.price.value = data.price;
                if (data.image_url && untouched('image_url')) fields.image_url.value = data.image_url;
                if (data.category && untouched('category') && !fields.category.value) {
                    fields.category.value = data.category;
                }

                // Visual feedback
                linkInput.classList.add('is-valid');
                setTimeout(() => linkInput.classList.remove('is-valid'), 2000);
            }
        } catch (e) {
            if (sameLink()) {
                console.error(e);
                alert('Failed to connect to server.');
            }
        } finally {
            form.removeEventListener('input', recordEdit);
            form.removeEventListener('change', recordEdit);
            btn.disabled = false;
            btn.innerHTML = originalText;
        }
    });
}
