/* "User" section: change your own username, name or password via PATCH /api/auth/me */
document.addEventListener("DOMContentLoaded", () => {
    const el = (kind, field) => document.getElementById(`${kind}-${field}`);

    const changeBtn = (field) => document.querySelector(`.change-btn[data-field="${field}"]`);

    // While editing, the "change" button is hidden; it comes back only after Save or Cancel.
    function setEditing(field, editing) {
        el("value", field).style.display = editing ? "none" : "";
        changeBtn(field).style.display = editing ? "none" : "";
        el("input", field).style.display = editing ? "block" : "none";
        el("save", field).style.display = editing ? "inline-block" : "none";
        el("cancel", field).style.display = editing ? "inline-block" : "none";
        el("field", field).classList.toggle("editing", editing);
        if (editing) el("input", field).focus();
    }

    document.querySelectorAll(".change-btn").forEach((btn) =>
        btn.addEventListener("click", () => setEditing(btn.dataset.field, true))
    );

    document.querySelectorAll(".cancel-btn").forEach((btn) =>
        btn.addEventListener("click", () => {
            const field = btn.id.replace("cancel-", "");
            el("input", field).value = el("input", field).defaultValue;
            setEditing(field, false);
        })
    );

    document.querySelectorAll(".save-btn").forEach((btn) =>
        btn.addEventListener("click", async () => {
            const field = btn.id.replace("save-", "");
            const value = el("input", field).value;
            if (value.trim() === "") {
                notify("Field cannot be empty");
                return;
            }
            try {
                const res = await fetch("/api/auth/me", {
                    method: "PATCH",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ field, value }),
                });
                const data = await res.json();
                if (res.status === 401) return (window.location.href = "/login");
                if (!res.ok) return notify("Failed to update: " + data.message);
                setEditing(field, false);
                await notify(field.charAt(0).toUpperCase() + field.slice(1) + " updated successfully.", "success");
                location.reload();
            } catch (err) {
                notify("There was an error updating the field.");
            }
        })
    );
});
