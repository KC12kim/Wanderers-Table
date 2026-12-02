/* "User" section: change your own username, name or password via PATCH /api/auth/me */
document.addEventListener("DOMContentLoaded", () => {
    const el = (kind, field) => document.getElementById(`${kind}-${field}`);

    function setEditing(field, editing) {
        el("value", field).style.display = editing ? "none" : "inline";
        el("input", field).style.display = editing ? "inline" : "none";
        el("save", field).style.display = editing ? "inline" : "none";
        el("cancel", field).style.display = editing ? "inline" : "none";
        if (editing) el("input", field).focus();
    }

    document.querySelectorAll(".change-btn").forEach((btn) =>
        btn.addEventListener("click", () => setEditing(btn.dataset.field, true))
    );

    document.querySelectorAll(".cancel-btn").forEach((btn) =>
        btn.addEventListener("click", () => {
            const field = btn.id.replace("cancel-", "");
            el("input", field).value = field === "password" ? "" : el("value", field).textContent;
            setEditing(field, false);
        })
    );

    document.querySelectorAll(".save-btn").forEach((btn) =>
        btn.addEventListener("click", async () => {
            const field = btn.id.replace("save-", "");
            const value = el("input", field).value;
            if (value.trim() === "") {
                alert("Field cannot be empty");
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
                if (!res.ok) return alert("Failed to update: " + data.message);
                alert(field.charAt(0).toUpperCase() + field.slice(1) + " updated successfully.");
                location.reload();
            } catch (err) {
                alert("There was an error updating the field.");
            }
        })
    );
});
