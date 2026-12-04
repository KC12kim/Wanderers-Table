/* Admin only: add menu items, edit name/price/photo, and show/hide them on the public menu. */
document.addEventListener("DOMContentLoaded", () => {
    const $ = (id) => document.getElementById(id);
    const tbody = $("menu-table-body");
    const form = $("addMenuItemForm");
    const fileInput = $("menu-image-input");
    const fileName = $("menu-image-name");
    const preview = $("menu-image-preview");
    const MAX_BYTES = 2 * 1024 * 1024;
    const PHOTO_TYPES = ["image/png", "image/jpeg", "image/webp"];
    const DEFAULT_FILE_TEXT = fileName.textContent;

    const peso = (n) => "₱ " + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const imageUrl = (item, bust) =>
        item.has_upload ? `/menu-images/${item.id}${bust ? `?v=${Date.now()}` : ""}` : `/static/${item.image}`;

    function el(tag, props = {}, children = []) {
        const node = Object.assign(document.createElement(tag), props);
        node.append(...children);
        return node;
    }

    function icon(cls) {
        const i = document.createElement("i");
        i.className = cls;
        i.setAttribute("aria-hidden", "true");
        return i;
    }

    function cell(content, label) {
        const td = document.createElement("td");
        if (label) td.dataset.label = label;
        if (content instanceof Node) td.appendChild(content);
        else td.textContent = content;
        return td;
    }

    /** Check a chosen photo in the browser before uploading. Returns an error message or "". */
    function photoProblem(file) {
        if (!PHOTO_TYPES.includes(file.type)) return "Photo must be a PNG, JPEG or WebP image.";
        if (file.size > MAX_BYTES) return "Photo must be 2 MB or smaller.";
        return "";
    }

    async function patchItem(item, body) {
        const r = await fetch(`/api/menu-items/${item.id}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        if (r.status === 401) {
            window.location.href = "/login";
            return null;
        }
        const data = await r.json().catch(() => ({}));
        if (!r.ok) {
            notify(data.message || "Could not update the item.");
            return null;
        }
        return data.item;
    }

    /* ---------------------------------------------------------------
       Editable cell (used for Name and Price):
       shows the value + an Edit button; Edit swaps in an input with
       Save/Cancel. Enter saves, Esc cancels.
    --------------------------------------------------------------- */
    function editableCell(item, field, opts) {
        const td = el("td", { className: `editable-cell ${opts.className || ""}` });
        td.dataset.label = opts.title;

        function showView() {
            const edit = el("button", { type: "button", className: "mi-icon-btn", title: `Edit ${opts.label}` }, [icon("fa-solid fa-pen")]);
            edit.setAttribute("aria-label", `Edit ${opts.label} of ${item.name}`);
            edit.addEventListener("click", showEdit);
            const text = opts.format(item[field]);
            td.replaceChildren(el("span", { className: "editable-value", textContent: text, title: text }), edit);
        }

        function showEdit() {
            const input = opts.createInput
                ? opts.createInput()
                : el("input", { className: `price-input mi-input ${opts.inputClass || ""}`, ...opts.input });
            input.value = opts.toInput(item[field]);
            input.setAttribute("aria-label", `New ${opts.label} for ${item.name}`);
            if (opts.afterCreate) opts.afterCreate(input);
            const save = el("button", { type: "button", className: "mi-save", textContent: "Save" });
            const cancel = el("button", { type: "button", className: "mi-cancel", textContent: "Cancel" });

            const setBusy = (busy) => (save.disabled = cancel.disabled = input.disabled = busy);

            async function submit() {
                const { value, problem } = opts.parse(input.value);
                if (problem) {
                    notify(problem);
                    input.focus();
                    return;
                }
                if (value === item[field]) return showView();
                setBusy(true);
                try {
                    const updated = await patchItem(item, { [field]: value });
                    if (!updated) return setBusy(false);
                    Object.assign(item, updated);
                    showView();
                    if (field === "name") photoImg(item)?.setAttribute("alt", item.name);
                    if (opts.onSaved) opts.onSaved(item);
                } catch (err) {
                    notify("Network error. Please try again.");
                    setBusy(false);
                }
            }

            save.addEventListener("click", submit);
            cancel.addEventListener("click", showView);
            input.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                    e.preventDefault();
                    submit();
                }
                if (e.key === "Escape") showView();
            });

            td.replaceChildren(el("div", { className: "price-edit mi-edit-row" }, [input, save, cancel]));
            input.focus();
            if (input.select) input.select();
        }

        showView();
        return td;
    }

    const nameOptions = {
        label: "name",
        title: "Name",
        className: "name-cell",
        inputClass: "name-input",
        input: { type: "text", maxLength: 80 },
        format: (v) => v,
        toInput: (v) => v,
        parse: (raw) => {
            const value = raw.trim();
            return value.length < 2 || value.length > 80
                ? { problem: "Name must be 2 to 80 characters." }
                : { value };
        },
    };

    const categoryOptions = {
        label: "category",
        title: "Category",
        className: "category-cell",
        createInput: () => {
            const select = el("select", { className: "price-input mi-input category-input" });
            select.append(...categories.map((c) => el("option", { value: c.name, textContent: c.name })));
            return select;
        },
        format: (v) => v,
        toInput: (v) => v,
        parse: (raw) => (raw ? { value: raw } : { problem: "Please choose a category." }),
        onSaved: () => loadMenu(), // the item may move to a different category group
    };

    const descriptionOptions = {
        label: "description",
        title: "Description",
        className: "description-cell",
        inputClass: "description-input",
        input: { type: "text", maxLength: 200, placeholder: "Short description" },
        format: (v) => v || "—",
        toInput: (v) => v || "",
        parse: (raw) => {
            const value = raw.trim();
            return value.length > 200 ? { problem: "Description must be at most 200 characters." } : { value };
        },
    };

    const priceOptions = {
        label: "price",
        title: "Price",
        className: "price-cell",
        input: { type: "number", min: "0", max: "100000", step: "0.01" },
        format: peso,
        toInput: (v) => Number(v).toFixed(2),
        parse: (raw) => {
            const value = Number(raw);
            return raw.trim() === "" || !Number.isFinite(value) || value < 0 || value > 100000
                ? { problem: "Price must be a number from 0 to 100,000." }
                : { value: Math.round(value * 100) / 100 };
        },
    };

    /* ---------------------------------------------------------------
       Photo cell: thumbnail + "Change" button that uploads right away.
    --------------------------------------------------------------- */
    const photoImgs = new Map();
    const photoImg = (item) => photoImgs.get(item.id);

    function photoCell(item) {
        const img = el("img", { className: "menu-thumb", src: imageUrl(item), alt: item.name });
        photoImgs.set(item.id, img);

        const picker = el("input", { type: "file", accept: PHOTO_TYPES.join(","), className: "visually-hidden" });
        const change = el("button", { type: "button", className: "mi-photo-btn" });
        const setChangeLabel = (text) => change.replaceChildren(icon("fa-solid fa-camera"), " " + text);
        setChangeLabel("Change");
        change.setAttribute("aria-label", `Change photo of ${item.name}`);
        change.addEventListener("click", () => picker.click());

        picker.addEventListener("change", async () => {
            const file = picker.files[0];
            picker.value = "";
            if (!file) return;
            const problem = photoProblem(file);
            if (problem) return notify(problem);

            change.disabled = true;
            setChangeLabel("Uploading…");
            try {
                const body = new FormData();
                body.append("image", file);
                const r = await fetch(`/api/menu-items/${item.id}/photo`, { method: "PUT", body });
                if (r.status === 401) return (window.location.href = "/login");
                const data = await r.json().catch(() => ({}));
                if (!r.ok) return notify(data.message || "Could not change the photo.");
                Object.assign(item, data.item);
                img.src = imageUrl(item, true); // force the browser to load the new photo
            } catch (err) {
                notify("Network error. Please try again.");
            } finally {
                change.disabled = false;
                setChangeLabel("Change");
            }
        });

        const td = el("td", { className: "photo-cell" }, [el("div", { className: "photo-wrap" }, [img, change, picker])]);
        td.dataset.label = "Photo";
        return td;
    }

    /* ---------------------------------------------------------------
       Categories
    --------------------------------------------------------------- */
    let categories = [];
    const categorySelect = $("menu-category-select");
    const categoryList = $("category-list");
    const categoryForm = $("addCategoryForm");

    async function sendJSON(method, url, body) {
        const res = await fetch(url, {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        if (res.status === 401) {
            window.location.href = "/login";
            return null;
        }
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            notify(data.message || "Something went wrong.");
            return null;
        }
        return data;
    }

    /** Move a category one place up (-1) or down (+1) and save the new order. */
    async function moveCategory(index, direction) {
        const target = index + direction;
        if (target < 0 || target >= categories.length) return;
        const ids = categories.map((c) => c.id);
        [ids[index], ids[target]] = [ids[target], ids[index]];
        categoryList.classList.add("is-busy");
        try {
            const data = await sendJSON("PUT", "/api/menu-categories/order", { ids });
            if (data) {
                categories = data.categories;
                renderCategories();
                loadMenu(); // item table follows the new category order
                // keep keyboard focus on the moved category's same arrow
                categoryList.querySelectorAll(".category-row")[target]
                    ?.querySelector(direction < 0 ? ".btn-move-up" : ".btn-move-down")
                    ?.focus();
            }
        } catch (err) {
            notify("Network error. Please try again.");
        } finally {
            categoryList.classList.remove("is-busy");
        }
    }

    function categoryRow(c, index) {
        const count = c.item_count === 0 ? "no items yet" : `${c.item_count} item${c.item_count === 1 ? "" : "s"}`;
        const row = el("li", { className: "category-row" + (c.shown_count ? "" : " category-empty") });
        if (!c.shown_count) row.title = "Not shown on the customer menu until it has a visible item.";

        const up = el("button", { type: "button", className: "btn-move btn-move-up mi-move", title: "Move up", disabled: index === 0 }, [icon("fa-solid fa-arrow-up")]);
        const down = el("button", { type: "button", className: "btn-move btn-move-down mi-move", title: "Move down", disabled: index === categories.length - 1 }, [icon("fa-solid fa-arrow-down")]);
        up.setAttribute("aria-label", `Move ${c.name} up`);
        down.setAttribute("aria-label", `Move ${c.name} down`);
        up.addEventListener("click", () => moveCategory(index, -1));
        down.addEventListener("click", () => moveCategory(index, +1));

        function showView() {
            const rename = el("button", { type: "button", className: "mi-icon-btn", title: "Rename" }, [icon("fa-solid fa-pen")]);
            rename.setAttribute("aria-label", `Rename ${c.name}`);
            rename.addEventListener("click", showEdit);
            row.replaceChildren(
                el("span", { className: "category-position", textContent: index + 1 }),
                el("strong", { className: "category-name", textContent: c.name }),
                el("small", { className: "category-count", textContent: count }),
                el("span", { className: "category-actions" }, [up, down, rename])
            );
        }

        function showEdit() {
            const input = el("input", { type: "text", className: "price-input mi-input category-rename-input", value: c.name, maxLength: 40 });
            input.setAttribute("aria-label", `New name for ${c.name}`);
            const save = el("button", { type: "button", className: "mi-save", textContent: "Save" });
            const cancel = el("button", { type: "button", className: "mi-cancel", textContent: "Cancel" });

            async function submit() {
                const name = input.value.trim().replace(/\s+/g, " ");
                if (name.length < 2 || name.length > 40) {
                    notify("Category must be 2 to 40 characters.");
                    return input.focus();
                }
                if (name === c.name) return showView();
                save.disabled = cancel.disabled = input.disabled = true;
                try {
                    const data = await sendJSON("PATCH", `/api/menu-categories/${c.id}`, { name });
                    if (!data) {
                        save.disabled = cancel.disabled = input.disabled = false;
                        return input.focus();
                    }
                    await loadCategories();
                    loadMenu(); // items show their category's new name
                } catch (err) {
                    notify("Network error. Please try again.");
                    save.disabled = cancel.disabled = input.disabled = false;
                }
            }

            save.addEventListener("click", submit);
            cancel.addEventListener("click", showView);
            input.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                    e.preventDefault();
                    submit();
                }
                if (e.key === "Escape") showView();
            });
            row.replaceChildren(
                el("span", { className: "category-position", textContent: index + 1 }),
                el("span", { className: "category-rename mi-edit-row" }, [input, save, cancel])
            );
            input.focus();
            input.select();
        }

        showView();
        return row;
    }

    function renderCategories() {
        // Ordered list: position, name, item count, ↑ ↓ Rename
        categoryList.replaceChildren(...categories.map(categoryRow));

        // Dropdown in the Add Menu Item form (keep the current choice)
        const chosen = categorySelect.value;
        categorySelect.replaceChildren(
            el("option", { value: "", textContent: "Choose category…" }),
            ...categories.map((c) => el("option", { value: c.name, textContent: c.name }))
        );
        if (categories.some((c) => c.name === chosen)) categorySelect.value = chosen;
    }

    async function loadCategories() {
        const res = await fetch("/api/menu-categories");
        if (res.status === 401) return (window.location.href = "/login");
        if (!res.ok) return;
        categories = await res.json();
        renderCategories();
    }

    categoryForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = categoryForm.querySelector("button[type=submit]");
        btn.disabled = true;
        try {
            const res = await fetch("/api/menu-categories", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ name: categoryForm.name.value }),
            });
            if (res.status === 401) return (window.location.href = "/login");
            const data = await res.json().catch(() => ({}));
            if (!res.ok) return notify(data.message || "Could not add the category.");
            categoryForm.reset();
            await loadCategories();
            categorySelect.value = data.category.name; // ready to add the first item to it
        } catch (err) {
            notify("Network error. Please try again.");
        } finally {
            btn.disabled = false;
        }
    });

    /* --------------------------------------------------------------- */

    async function loadMenu() {
        const res = await fetch("/api/menu-items");
        if (res.status === 401) return (window.location.href = "/login");
        if (!res.ok) return;
        const items = await res.json();
        loadCategories(); // keep item counts up to date

        photoImgs.clear();
        tbody.replaceChildren();
        const shown = items.filter((i) => i.available).length;
        $("count-menu").textContent = items.length
            ? `${items.length} item${items.length === 1 ? "" : "s"} · ${shown} shown on the menu`
            : "No items yet";
        if (!items.length) {
            const td = cell("No menu items yet. Add one above.");
            td.colSpan = 7;
            td.className = "rl-empty";
            tbody.appendChild(el("tr", {}, [td]));
            return;
        }

        items.forEach((item) => {
            const tr = document.createElement("tr");
            if (!item.available) tr.classList.add("row-inactive");

            const pill = el("span", {
                className: "rl-badge " + (item.available ? "rl-badge--completed" : "rl-badge--active"),
                textContent: item.available ? "Shown" : "Hidden",
            });

            const toggle = el("button", {
                type: "button",
                className: item.available ? "emp-btn emp-btn--danger" : "emp-btn emp-btn--primary",
            }, [icon(item.available ? "fa-regular fa-eye-slash" : "fa-regular fa-eye"), item.available ? " Hide" : " Show"]);
            toggle.addEventListener("click", async () => {
                toggle.disabled = true;
                const updated = await patchItem(item, { available: !item.available }).catch(() => null);
                if (updated) loadMenu();
                else toggle.disabled = false;
            });

            const actions = cell(toggle, "Action");
            actions.className = "emp-actions";
            tr.append(
                photoCell(item),
                editableCell(item, "name", nameOptions),
                editableCell(item, "category", categoryOptions),
                editableCell(item, "description", descriptionOptions),
                editableCell(item, "price", priceOptions),
                cell(pill, "Status"),
                actions
            );
            tbody.appendChild(tr);
        });
    }

    /* ---------------- Add Menu Item form ---------------- */

    // Show the chosen file's name and a preview; reject big or wrong files early
    fileInput.addEventListener("change", () => {
        const file = fileInput.files[0];
        preview.hidden = true;
        if (!file) {
            fileName.textContent = DEFAULT_FILE_TEXT;
            return;
        }
        const problem = photoProblem(file);
        if (problem) {
            notify(problem);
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
            if (!res.ok) return notify(data.message || "Could not add the item.");
            form.reset();
            preview.hidden = true;
            fileName.textContent = DEFAULT_FILE_TEXT;
            notify(`"${data.item.name}" was added to the menu.`, "success");
            loadMenu();
        } catch (err) {
            notify("Network error. Please try again.");
        } finally {
            submitBtn.disabled = false;
        }
    });

    loadCategories().then(loadMenu);
});
