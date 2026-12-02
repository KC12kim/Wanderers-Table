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
