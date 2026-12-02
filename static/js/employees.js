/* Admin only: list and add employees, deactivate/reactivate them, reset passwords.
   Employees are never deleted. Deactivated accounts can't log in. */
document.addEventListener("DOMContentLoaded", () => {
    const $ = (id) => document.getElementById(id);
    const tbody = $("employee-table-body");
    const { open, close } = window.dashboardModal;

    let target = null; // employee the open modal is about

    async function api(method, url, body) {
        const res = await fetch(url, {
            method,
            headers: body ? { "Content-Type": "application/json" } : {},
            body: body ? JSON.stringify(body) : undefined,
        });
        if (res.status === 401) window.location.href = "/login";
        const data = await res.json().catch(() => ({}));
        return { ok: res.ok, status: res.status, data };
    }
    window.dashboardApi = api;

    function button(className, label, onClick) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = className;
        b.textContent = label;
        b.addEventListener("click", onClick);
        return b;
    }

    function cell(text) {
        const td = document.createElement("td");
        td.textContent = text;
        return td;
    }

    function statusBadge(active) {
        const td = document.createElement("td");
        const span = document.createElement("span");
        span.className = "status-pill " + (active ? "status-on" : "status-off");
        span.textContent = active ? "Active" : "Deactivated";
        td.appendChild(span);
        return td;
    }

    async function loadEmployees() {
        const { ok, data } = await api("GET", "/api/employees");
        tbody.replaceChildren();
        if (!ok) return;
        if (!data.length) {
            const tr = document.createElement("tr");
            const td = cell("No employees yet.");
            td.colSpan = 5;
            tr.appendChild(td);
            tbody.appendChild(tr);
            return;
        }
        data.forEach((emp) => {
            const tr = document.createElement("tr");
            if (!emp.active) tr.classList.add("row-inactive");
            tr.append(cell(emp.username), cell(emp.name), cell(emp.email || "—"), statusBadge(emp.active));

            const actions = document.createElement("td");
            actions.className = "action-cell";
            actions.append(
                button(emp.active ? "btn-delete" : "btn-activate", emp.active ? "Deactivate" : "Activate", () => {
                    target = emp;
                    $("status-modal-title").textContent = emp.active ? "Deactivate Employee" : "Activate Employee";
                    $("status-modal-text").textContent = emp.active
                        ? `"${emp.username}" will be logged out and won't be able to log in until you activate the account again.`
                        : `"${emp.username}" will be able to log in again.`;
                    $("status-modal-confirm").className = emp.active ? "btn btn-danger" : "btn btn-primary";
                    open("statusModal");
                }),
                button("btn-password", "Change Email", () => {
                    target = emp;
                    $("email-modal-text").textContent = `Employee: ${emp.username}`;
                    $("employeeEmailForm").email.value = emp.email || "";
                    open("emailModal");
                }),
                button("btn-password", "Change Password", () => {
                    target = emp;
                    $("password-modal-text").textContent = `Employee: ${emp.username}`;
                    $("employeePasswordForm").reset();
                    open("passwordModal");
                })
            );
            tr.appendChild(actions);
            tbody.appendChild(tr);
        });
    }

    $("addEmployeeForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const f = e.target;
        const { ok, data } = await api("POST", "/api/employees", {
            username: f.username.value.trim(),
            name: f.name.value.trim(),
            email: f.email.value.trim(),
            password: f.password.value,
        });
        if (!ok) return notify(data.message);
        f.reset();
        loadEmployees();
    });

    $("status-modal-confirm").addEventListener("click", async () => {
        if (!target) return;
        const { ok, data } = await api("PATCH", `/api/employees/${encodeURIComponent(target.username)}`, {
            active: !target.active,
        });
        close("statusModal");
        if (!ok) return notify(data.message);
        loadEmployees();
    });

    $("employeeEmailForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const { ok, data } = await api("PUT", `/api/employees/${encodeURIComponent(target.username)}/email`, {
            email: e.target.email.value.trim(),
        });
        if (!ok) return notify(data.message);
        close("emailModal");
        loadEmployees();
    });

    $("employeePasswordForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const { ok, data } = await api("PUT", `/api/employees/${encodeURIComponent(target.username)}/password`, {
            password: e.target.password.value,
        });
        if (!ok) return notify(data.message);
        close("passwordModal");
        notify("Password changed.", "success");
    });

    loadEmployees();
});
