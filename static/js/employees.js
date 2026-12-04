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

    function button(className, icon, label, onClick) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = className;
        const i = document.createElement("i");
        i.className = icon;
        i.setAttribute("aria-hidden", "true");
        b.append(i, " " + label);
        b.addEventListener("click", onClick);
        return b;
    }

    function cell(label, content) {
        const td = document.createElement("td");
        td.dataset.label = label;
        if (content instanceof Node) td.appendChild(content);
        else td.textContent = content;
        return td;
    }

    function who(emp) {
        const wrap = document.createElement("div");
        wrap.className = "emp-who";
        const avatar = document.createElement("span");
        avatar.className = "sb-avatar emp-avatar";
        avatar.textContent = (emp.name || emp.username).charAt(0).toUpperCase();
        const text = document.createElement("div");
        const name = document.createElement("strong");
        name.textContent = emp.name;
        const user = document.createElement("small");
        user.textContent = "@" + emp.username;
        text.append(name, user);
        wrap.append(avatar, text);
        return wrap;
    }

    function statusBadge(active) {
        const span = document.createElement("span");
        span.className = "rl-badge " + (active ? "rl-badge--completed" : "rl-badge--cancelled");
        span.textContent = active ? "Active" : "Deactivated";
        return span;
    }

    function setCount(list) {
        const active = list.filter((e) => e.active).length;
        $("count-employees").textContent = list.length
            ? `${list.length} employee${list.length === 1 ? "" : "s"} · ${active} active`
            : "No employees yet";
    }

    function message(text) {
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 4;
        td.className = "rl-empty";
        td.textContent = text;
        tr.appendChild(td);
        tbody.replaceChildren(tr);
    }

    async function loadEmployees() {
        const { ok, data } = await api("GET", "/api/employees");
        if (!ok) return message("Could not load employees.");
        setCount(data);
        if (!data.length) return message("No employees yet. Add one above.");
        tbody.replaceChildren();
        data.forEach((emp) => {
            const tr = document.createElement("tr");
            if (!emp.active) tr.classList.add("row-inactive");
            tr.append(cell("Employee", who(emp)), cell("Email", emp.email || "—"), cell("Status", statusBadge(emp.active)));

            const actions = document.createElement("td");
            actions.className = "emp-actions";
            actions.dataset.label = "Actions";
            actions.append(
                button("emp-btn", "fa-regular fa-envelope", "Email", () => {
                    target = emp;
                    $("email-modal-text").textContent = `Employee: ${emp.name} (@${emp.username})`;
                    $("employeeEmailForm").email.value = emp.email || "";
                    open("emailModal");
                }),
                button("emp-btn", "fa-solid fa-key", "Password", () => {
                    target = emp;
                    $("password-modal-text").textContent = `Employee: ${emp.name} (@${emp.username})`;
                    $("employeePasswordForm").reset();
                    open("passwordModal");
                }),
                button(emp.active ? "emp-btn emp-btn--danger" : "emp-btn emp-btn--primary",
                    emp.active ? "fa-solid fa-user-slash" : "fa-solid fa-user-check",
                    emp.active ? "Deactivate" : "Activate", () => {
                    target = emp;
                    $("status-modal-title").textContent = emp.active ? "Deactivate Employee" : "Activate Employee";
                    $("status-modal-text").textContent = emp.active
                        ? `"${emp.username}" will be logged out and won't be able to log in until you activate the account again.`
                        : `"${emp.username}" will be able to log in again.`;
                    const confirm = $("status-modal-confirm");
                    confirm.className = emp.active ? "btn btn-danger" : "btn btn-primary";
                    confirm.textContent = emp.active ? "Deactivate" : "Activate";
                    open("statusModal");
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
