/* "Reset password" page opened from the emailed link. */
document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("resetForm");
    const message = document.getElementById("resetMessage");

    function show(text, isError) {
        message.textContent = text;
        message.classList.toggle("is-error", Boolean(isError));
    }

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (form.password.value !== form.confirm.value) {
            return show("The two passwords don't match.", true);
        }
        const button = form.querySelector("button");
        button.disabled = true;
        try {
            const res = await fetch("/api/auth/reset-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ token: form.dataset.token, password: form.password.value }),
            });
            const data = await res.json();
            if (res.ok) {
                form.remove();
                show("Your password has been changed. You can now log in with it.", false);
                return;
            }
            show(data.message || "Something went wrong. Please try again.", true);
        } catch (err) {
            show("Network error. Please try again.", true);
        }
        button.disabled = false;
    });
});
