document.addEventListener("DOMContentLoaded", () => {
    const loginModal = document.getElementById("loginModal");
    const errorModal = document.getElementById("errorModal");
    const form = document.getElementById("loginForm");

    const open = (m) => (m.style.display = "flex");
    const close = (m) => (m.style.display = "none");

    document.getElementById("openModal").addEventListener("click", () => open(loginModal));
    document.getElementById("closeModal").addEventListener("click", () => close(loginModal));
    document.getElementById("closeError").addEventListener("click", () => close(errorModal));

    function showError(message) {
        document.getElementById("errorMessage").textContent = message;
        open(errorModal);
    }

    // ---- forgot password ----
    const forgotModal = document.getElementById("forgotModal");
    const forgotForm = document.getElementById("forgotForm");
    const forgotMessage = document.getElementById("forgotMessage");

    function showForgotMessage(text, isError) {
        forgotMessage.textContent = text;
        forgotMessage.classList.toggle("is-error", Boolean(isError));
    }

    document.getElementById("openForgot").addEventListener("click", (e) => {
        e.preventDefault();
        close(loginModal);
        forgotForm.reset();
        showForgotMessage("", false);
        open(forgotModal);
        forgotForm.email.focus();
    });
    document.getElementById("closeForgot").addEventListener("click", () => close(forgotModal));
    document.getElementById("backToLogin").addEventListener("click", (e) => {
        e.preventDefault();
        close(forgotModal);
        open(loginModal);
    });

    forgotForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const button = forgotForm.querySelector("button");
        button.disabled = true;
        showForgotMessage("Sending…", false);
        try {
            const res = await fetch("/api/auth/forgot-password", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ email: forgotForm.email.value.trim() }),
            });
            const data = await res.json();
            showForgotMessage(data.message || "Something went wrong. Please try again.", !res.ok);
            if (res.ok) forgotForm.reset();
        } catch (err) {
            showForgotMessage("Network error. Please try again.", true);
        } finally {
            button.disabled = false;
        }
    });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = {
            username: form.username.value.trim(),
            password: form.password.value,
        };
        try {
            const res = await fetch("/api/auth/login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body),
            });
            const data = await res.json();
            if (res.ok) {
                window.location.href = data.redirect;
            } else {
                form.password.value = "";
                showError(data.message || "Invalid username or password");
            }
        } catch (err) {
            showError("Network error. Please try again.");
        }
    });
});
