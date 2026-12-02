/* Staff dashboard: reservations list/history, details, complete/cancel, logout. */
document.addEventListener("DOMContentLoaded", () => {
    const $ = (id) => document.getElementById(id);

    const sections = {
        "reservation-list-section": [$("reservation-list-section")],
        "reservation-history-section": [$("reservation-history-section")],
        "user-section": [$("user-section")],
        "employee-section": [$("employee-section")],
        "menu-section": [$("menu-section")],
    };
    const detailSections = [$("reservation-details-section"), $("reservation-historydetails-section")];

    let selectedToken = null;
    let pendingState = null;

    /* ---------------- generic modal helpers ---------------- */
    const openModal = (id) => ($(id).style.display = "block");
    const closeModal = (id) => ($(id).style.display = "none");
    window.dashboardModal = { open: openModal, close: closeModal };

    document.querySelectorAll("[data-close]").forEach((el) =>
        el.addEventListener("click", () => closeModal(el.dataset.close))
    );
    window.addEventListener("click", (e) => {
        if (e.target.classList && e.target.classList.contains("modal")) e.target.style.display = "none";
    });

    /* ---------------- sidebar ---------------- */
    document.querySelectorAll(".sidebar-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.querySelectorAll(".sidebar-btn").forEach((b) => b.classList.remove("active"));
            btn.classList.add("active");
            Object.values(sections).flat().forEach((s) => s && (s.style.display = "none"));
            detailSections.forEach((s) => (s.style.display = "none"));
            (sections[btn.dataset.section] || []).forEach((s) => s && (s.style.display = "block"));
        });
    });

    /* ---------------- logout ---------------- */
    $("logoutBtn").addEventListener("click", async () => {
        try {
            await fetch("/api/auth/logout", { method: "POST" });
        } finally {
            window.location.href = "/login";
        }
    });

    /* ---------------- formatting ---------------- */
    const toAMPM = (hhmm) => {
        if (!hhmm) return "---";
        let [h, m] = hhmm.split(":").map(Number);
        return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h >= 12 ? "PM" : "AM"}`;
    };
    const niceDate = (iso) => {
        if (!iso) return "---";
        const [y, m, d] = iso.split("-").map(Number);
        return new Date(y, m - 1, d).toLocaleDateString();
    };
    const equipment = (r) => [r.projector && "Projector", r.mic && "Microphone"].filter(Boolean).join(", ") || "None";
    const peso = (n) => "₱ " + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    /* ---------------- data ---------------- */
    async function fetchReservations(view) {
        const res = await fetch(`/api/reservations?view=${view}`);
        if (res.status === 401) {
            window.location.href = "/login";
            return [];
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
    }

    async function loadAll() {
        try {
            const [active, history] = await Promise.all([fetchReservations("active"), fetchReservations("history")]);
            populateTable(active, "list");
            populateTable(history, "history");
        } catch (err) {
            console.error("Error fetching reservations:", err);
            ["list", "history"].forEach((t) => setTableMessage(t, "Could not load reservations."));
        }
    }

    function setTableMessage(type, text) {
        const tbody = $(`reservation-table-body-${type}`);
        const tr = document.createElement("tr");
        const td = document.createElement("td");
        td.colSpan = 3;
        td.textContent = text;
        tr.appendChild(td);
        tbody.replaceChildren(tr);
    }

    function populateTable(reservations, type) {
        const tbody = $(`reservation-table-body-${type}`);
        if (!reservations.length) return setTableMessage(type, "No reservations found");
        tbody.replaceChildren();

        reservations.forEach((r) => {
            const tr = document.createElement("tr");
            const third = type === "list" ? toAMPM(r.start_time) : r.state;
            [r.name, niceDate(r.date), third].forEach((text) => {
                const td = document.createElement("td");
                td.textContent = text;
                tr.appendChild(td);
            });
            tr.addEventListener("click", () => {
                tbody.querySelectorAll("tr").forEach((row) => row.classList.remove("selected"));
                tr.classList.add("selected");
                showDetails(r, type);
            });
            tbody.appendChild(tr);
        });
    }

    function showDetails(r, type) {
        const set = (key, value) => ($(`detail-${key}-${type}`).textContent = value);
        set("id", r.reservation_token);
        set("name", r.name);
        set("contact", `${r.contact_number} / ${r.email}`);
        set("type", r.reservation_type === "event" ? "Event" : "Regular");
        set("date", niceDate(r.date));
        set("guests", r.number_of_guests);
        set("start", toAMPM(r.start_time));
        set("end", toAMPM(r.end_time));
        set("equip", equipment(r));
        set("price", peso(r.estimated_price));
        set("payment", r.payment_method || "---");
        set("paymentid", r.payment_id || "---");

        if (type === "list") {
            selectedToken = r.reservation_token;
            $("reservation-details-section").style.display = "block";
        } else {
            const badge = $("detail-state-history");
            badge.textContent = r.state;
            badge.className = "state-badge " + (r.state === "COMPLETED" ? "state-completed" : r.state === "CANCELLED" ? "state-cancelled" : "state-active");
            $("reservation-historydetails-section").style.display = "block";
        }
    }

    /* ---------------- complete / cancel ---------------- */
    const confirmBtn = $("action-modal-confirm");

    function askAction(state) {
        const title = $("action-modal-title");
        const text = $("action-modal-text");
        if (!selectedToken) {
            title.textContent = "No Reservation Selected";
            text.textContent = "Please select a reservation first.";
            confirmBtn.style.display = "none";
        } else {
            pendingState = state;
            title.textContent = state === "CANCELLED" ? "Cancel Reservation" : "Complete Reservation";
            text.textContent = state === "CANCELLED" ? "Are you sure you want to cancel this reservation?" : "Mark this reservation as complete?";
            confirmBtn.style.display = "inline-block";
        }
        openModal("actionModal");
    }

    $("btn-cancel-list").addEventListener("click", () => askAction("CANCELLED"));
    $("btn-complete-list").addEventListener("click", () => askAction("COMPLETED"));

    confirmBtn.addEventListener("click", async () => {
        if (!selectedToken || !pendingState) return;
        const text = $("action-modal-text");
        confirmBtn.style.display = "none";
        try {
            const res = await fetch(`/api/reservations/${encodeURIComponent(selectedToken)}`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ state: pendingState }),
            });
            const data = await res.json();
            text.textContent = res.ok ? "Reservation updated." : data.message;
            if (res.ok) {
                selectedToken = null;
                $("reservation-details-section").style.display = "none";
                await loadAll();
            }
        } catch (err) {
            text.textContent = "Failed to update reservation.";
        }
        setTimeout(() => closeModal("actionModal"), 1200);
    });

    /* ---------------- search (name + date + time/state, all words must match) ---------------- */
    function setupSearchFilter(inputId, tbodyId) {
        const input = $(inputId);
        const tbody = $(tbodyId);
        input.addEventListener("input", () => {
            const keywords = input.value.toLowerCase().trim().split(/\s+/);
            Array.from(tbody.rows).forEach((row) => {
                const text = row.textContent.toLowerCase();
                row.style.display = keywords.every((k) => text.includes(k)) ? "" : "none";
            });
        });
    }
    setupSearchFilter("search-input-list", "reservation-table-body-list");
    setupSearchFilter("search-input-history", "reservation-table-body-history");

    loadAll();
});
