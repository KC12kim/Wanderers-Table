/* Admin login page: log in, forgot password. */
document.addEventListener("DOMContentLoaded", () => {
    const loginModal = document.getElementById("loginModal");
    const forgotModal = document.getElementById("forgotModal");
    const form = document.getElementById("loginForm");
    const errorBox = document.getElementById("errorMessage");

    const open = (m) => (m.style.display = "flex");
    const close = (m) => (m.style.display = "none");

    function showError(message) {
        errorBox.textContent = message;
        errorBox.hidden = !message;
    }

    function openLogin() {
        close(forgotModal);
        showError("");
        open(loginModal);
        form.username.focus();
    }

    document.getElementById("openModal").addEventListener("click", openLogin);
    document.getElementById("closeModal").addEventListener("click", () => close(loginModal));

    // click outside the box or press Esc to close
    [loginModal, forgotModal].forEach((m) =>
        m.addEventListener("click", (e) => {
            if (e.target === m) close(m);
        })
    );
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") [loginModal, forgotModal].forEach(close);
    });

    // show / hide password
    document.querySelectorAll(".pw-toggle").forEach((btn) =>
        btn.addEventListener("click", () => {
            const input = btn.parentElement.querySelector("input");
            const show = input.type === "password";
            input.type = show ? "text" : "password";
            btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
            btn.setAttribute("aria-pressed", String(show));
            btn.querySelector("i").className = show ? "fa-solid fa-eye-slash" : "fa-solid fa-eye";
            input.focus();
        })
    );

    // ---- forgot password ----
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
        openLogin();
    });

    forgotForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const button = forgotForm.querySelector(".submit-btn");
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

    // ---- log in ----
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const username = form.username.value.trim();
        const password = form.password.value;
        if (!username || !password) {
            showError("Enter your username and password.");
            (username ? form.password : form.username).focus();
            return;
        }
        const button = form.querySelector(".submit-btn");
        button.disabled = true;
        button.textContent = "Logging in…";
        showError("");
        try {
            const res = await fetch("/api/auth/login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ username, password }),
            });
            const data = await res.json();
            if (res.ok) {
                window.location.href = data.redirect;
                return;
            }
            form.password.value = "";
            form.password.focus();
            showError(data.message || "Invalid username or password");
        } catch (err) {
            showError("Network error. Please try again.");
        }
        button.disabled = false;
        button.textContent = "Log In";
    });
});
