/* Admin only: add menu items (with photo upload) and show/hide them on the public menu. */
document.addEventListener("DOMContentLoaded", () => {
    const $ = (id) => document.getElementById(id);
    const tbody = $("menu-table-body");
    const form = $("addMenuItemForm");
    const fileInput = $("menu-image-input");
    const fileName = $("menu-image-name");
    const preview = $("menu-image-preview");
    const MAX_BYTES = 2 * 1024 * 1024;
    const DEFAULT_FILE_TEXT = fileName.textContent;

    const peso = (n) => "₱ " + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const imageUrl = (item) => (item.has_upload ? `/menu-images/${item.id}` : `/static/${item.image}`);

    function cell(content) {
        const td = document.createElement("td");
        if (content instanceof Node) td.appendChild(content);
        else td.textContent = content;
        return td;
    }

    /* Price cell: shows the price with an Edit button; Edit swaps in an input with Save/Cancel. */
    function priceCell(item) {
        const td = document.createElement("td");
        td.className = "price-cell";

        function showView() {
            const text = document.createElement("span");
            text.textContent = peso(item.price);
            const edit = document.createElement("button");
            edit.type = "button";
            edit.className = "btn-edit-price";
            edit.title = "Edit price";
            edit.textContent = "Edit";
            edit.addEventListener("click", showEdit);
            td.replaceChildren(text, edit);
        }

        function showEdit() {
            const input = document.createElement("input");
            input.type = "number";
            input.min = "0";
            input.max = "100000";
            input.step = "0.01";
            input.value = Number(item.price).toFixed(2);
            input.className = "price-input";
            input.setAttribute("aria-label", `New price for ${item.name}`);

            const save = document.createElement("button");
            save.type = "button";
            save.className = "btn-activate";
            save.textContent = "Save";

            const cancel = document.createElement("button");
            cancel.type = "button";
            cancel.className = "btn-cancel-edit";
            cancel.textContent = "Cancel";

            async function submit() {
                const value = Number(input.value);
                if (input.value.trim() === "" || !Number.isFinite(value) || value < 0 || value > 100000) {
                    alert("Price must be a number from 0 to 100,000.");
                    input.focus();
                    return;
                }
                if (value === Number(item.price)) return showView();
                save.disabled = cancel.disabled = input.disabled = true;
                try {
                    const r = await fetch(`/api/menu-items/${item.id}`, {
                        method: "PATCH",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ price: value }),
                    });
                    if (r.status === 401) return (window.location.href = "/login");
                    const data = await r.json().catch(() => ({}));
                    if (!r.ok) {
                        alert(data.message || "Could not update the price.");
                        save.disabled = cancel.disabled = input.disabled = false;
                        return;
                    }
                    item.price = data.item.price;
                    showView();
                } catch (err) {
                    alert("Network error. Please try again.");
                    save.disabled = cancel.disabled = input.disabled = false;
                }
            }

            save.addEventListener("click", submit);
            cancel.addEventListener("click", showView);
            input.addEventListener("keydown", (e) => {
                if (e.key === "Enter") submit();
                if (e.key === "Escape") showView();
            });

            const wrap = document.createElement("div");
            wrap.className = "price-edit";
            wrap.append(input, save, cancel);
            td.replaceChildren(wrap);
            input.focus();
            input.select();
        }

        showView();
        return td;
    }

    async function loadMenu() {
        const res = await fetch("/api/menu-items");
        if (res.status === 401) return (window.location.href = "/login");
        if (!res.ok) return;
        const items = await res.json();

        // Suggest existing categories while typing
        const categories = [...new Set(items.map((i) => i.category))];
        $("menu-categories").replaceChildren(
            ...categories.map((c) => Object.assign(document.createElement("option"), { value: c }))
        );

        tbody.replaceChildren();
        if (!items.length) {
            const td = cell("No menu items yet.");
            td.colSpan = 6;
            const tr = document.createElement("tr");
            tr.appendChild(td);
            tbody.appendChild(tr);
            return;
        }

        items.forEach((item) => {
            const tr = document.createElement("tr");
            if (!item.available) tr.classList.add("row-inactive");

            const img = document.createElement("img");
            img.className = "menu-thumb";
            img.src = imageUrl(item);
            img.alt = item.name;

            const pill = document.createElement("span");
            pill.className = "status-pill " + (item.available ? "status-on" : "status-off");
            pill.textContent = item.available ? "Shown" : "Hidden";

            const toggle = document.createElement("button");
            toggle.type = "button";
            toggle.className = item.available ? "btn-delete" : "btn-activate";
            toggle.textContent = item.available ? "Hide" : "Show";
            toggle.addEventListener("click", async () => {
                const r = await fetch(`/api/menu-items/${item.id}`, {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ available: !item.available }),
                });
                if (!r.ok) {
                    const data = await r.json().catch(() => ({}));
                    return alert(data.message || "Could not update the item.");
                }
                loadMenu();
            });

            const actions = cell(toggle);
            actions.className = "action-cell";
            tr.append(cell(img), cell(item.name), cell(item.category), priceCell(item), cell(pill), actions);
            tbody.appendChild(tr);
        });
    }

    // Show the chosen file's name and a preview; reject big or wrong files early
    fileInput.addEventListener("change", () => {
        const file = fileInput.files[0];
        preview.hidden = true;
        if (!file) {
            fileName.textContent = DEFAULT_FILE_TEXT;
            return;
        }
        if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
            alert("Photo must be a PNG, JPEG or WebP image.");
            fileInput.value = "";
            fileName.textContent = DEFAULT_FILE_TEXT;
            return;
        }
        if (file.size > MAX_BYTES) {
            alert("Photo must be 2 MB or smaller.");
            fileInput.value = "";
            fileName.textContent = DEFAULT_FILE_TEXT;
            return;
        }
        fileName.textContent = file.name;
        preview.src = URL.createObjectURL(file);
        preview.hidden = false;
    });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const submitBtn = form.querySelector("button[type=submit]");
        submitBtn.disabled = true;
        try {
            const res = await fetch("/api/menu-items", { method: "POST", body: new FormData(form) });
            if (res.status === 401) return (window.location.href = "/login");
            const data = await res.json().catch(() => ({}));
            if (!res.ok) return alert(data.message || "Could not add the item.");
            form.reset();
            preview.hidden = true;
            fileName.textContent = DEFAULT_FILE_TEXT;
            alert(`"${data.item.name}" was added to the menu.`);
            loadMenu();
        } catch (err) {
            alert("Network error. Please try again.");
        } finally {
            submitBtn.disabled = false;
        }
    });

    loadMenu();
});
