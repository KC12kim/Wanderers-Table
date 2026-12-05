/* Admin dashboard: reservations list/history, details, payment check, complete/cancel, logout. */
document.addEventListener("DOMContentLoaded", () => {
    const $ = (id) => document.getElementById(id);

    const sections = {
        "reservation-list-section": [$("reservation-list-section")],
        "reservation-history-section": [$("reservation-history-section")],
        "user-section": [$("user-section")],
        "menu-section": [$("menu-section")],
    };
    const detailSections = [$("reservation-details-section"), $("reservation-historydetails-section")];

    let selectedToken = null;
    let selectedReservation = null;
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

    /* ---------------- list / details on small screens ----------------
       1100px and below there is no room for the list and the details side
       by side, so opening a reservation swaps the list for its details. */
    const compact = window.matchMedia("(max-width: 1100px)");

    function openDetailView(type) {
        document.body.classList.remove("dash-detail-list", "dash-detail-history");
        document.body.classList.add(`dash-detail-${type}`);
        if (compact.matches) window.scrollTo({ top: 0, behavior: "smooth" });
    }

    function closeDetailView(type) {
        document.body.classList.remove(`dash-detail-${type}`);
        const section = type === "list" ? $("reservation-details-section") : $("reservation-historydetails-section");
        if (compact.matches) {
            section.style.display = "none";
            const row = $(`reservation-table-body-${type}`).querySelector("tr.selected");
            if (row) row.scrollIntoView({ block: "center" });
        }
    }

    document.querySelectorAll(".rd-back").forEach((btn) =>
        btn.addEventListener("click", () => closeDetailView(btn.dataset.back))
    );

    /* ---------------- sidebar ---------------- */
    document.querySelectorAll(".sidebar-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.body.classList.remove("dash-detail-list", "dash-detail-history");
            document.querySelectorAll(".sidebar-btn").forEach((b) => b.classList.remove("active"));
            btn.classList.add("active");
            Object.values(sections).flat().forEach((s) => s && (s.style.display = "none"));
            detailSections.forEach((s) => (s.style.display = "none"));
            (sections[btn.dataset.section] || []).forEach((s) => s && (s.style.display = "block"));
        });
    });

    /* ---------------- logout ---------------- */
    $("logoutBtn").addEventListener("click", () => {
        openModal("logoutModal");
        $("logout-modal-dismiss").focus();
    });
    $("logout-modal-confirm").addEventListener("click", async () => {
        const btn = $("logout-modal-confirm");
        btn.disabled = true;
        btn.textContent = "Logging out…";
        try {
            await fetch("/api/auth/logout", { method: "POST" });
        } finally {
            window.location.href = "/login";
        }
    });
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && $("logoutModal").style.display === "block") closeModal("logoutModal");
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
    const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
    const equipment = (r) => {
        const tables = r.tables || 1;
        const extra = r.extra_chairs || 0;
        return plural(tables, "table") + (extra ? `, ${plural(extra, "added chair")}` : "") +
            ` (${tables * 4 + extra} seats)`;
    };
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
        td.colSpan = tbody.closest("table").querySelectorAll("thead th").length || 1;
        td.className = "rl-empty";
        td.textContent = text;
        tr.appendChild(td);
        tbody.replaceChildren(tr);
        setCount(type, 0);
        const note = $(`nomatch-${type}`);
        if (note) note.hidden = true;
    }

    function setCount(type, n, reservations = []) {
        const el = $(`count-${type}`);
        if (!el) return;
        const what = type === "list" ? "active" : "past";
        let text = `${n} ${what} reservation${n === 1 ? "" : "s"}`;
        if (type === "history") {
            const done = reservations.filter((r) => r.state === "COMPLETED").length;
            const cancelled = reservations.filter((r) => r.state === "CANCELLED").length;
            if (n) text += ` · ${done} completed · ${cancelled} cancelled`;
            $("filter-n-all").textContent = n;
            $("filter-n-completed").textContent = done;
            $("filter-n-cancelled").textContent = cancelled;
        }
        el.textContent = text;
    }

    function badge(text, kind) {
        const span = document.createElement("span");
        span.className = `rl-badge rl-badge--${kind}`;
        span.textContent = text;
        return span;
    }

    function populateTable(reservations, type) {
        const tbody = $(`reservation-table-body-${type}`);
        if (!reservations.length) return setTableMessage(type, "No reservations found");
        tbody.replaceChildren();

        setCount(type, reservations.length, reservations);

        reservations.forEach((r) => {
            const tr = document.createElement("tr");
            tr.dataset.state = (r.state || "").toLowerCase();
            tr.dataset.token = r.reservation_token;
            const isEvent = r.reservation_type === "event";
            const typeBadge = badge(isEvent ? "Event" : "Regular", isEvent ? "event" : "regular");
            const time = `${toAMPM(r.start_time)} – ${toAMPM(r.end_time)}`;
            const payBadge = r.payment_verified ? badge("Confirmed", "paid") : badge("To check", "topay");
            const cells = type === "list"
                ? [["Name", r.name], ["Date", niceDate(r.date)], ["Time", time], ["Guests", `${r.number_of_guests} · ${plural(r.tables || 1, "table")}`],
                   ["Type", typeBadge], ["Payment", payBadge]]
                : [["Name", r.name], ["Date", niceDate(r.date)], ["Time", time], ["Type", typeBadge],
                   ["Status", badge(r.state.charAt(0) + r.state.slice(1).toLowerCase(), r.state.toLowerCase())]];
            cells.forEach(([label, value], i) => {
                const td = document.createElement("td");
                td.dataset.label = label;
                if (i === 0) td.className = "rl-name";
                if (value instanceof Node) td.appendChild(value);
                else td.textContent = value;
                tr.appendChild(td);
            });
            tr.addEventListener("click", () => {
                tbody.querySelectorAll("tr").forEach((row) => row.classList.remove("selected"));
                tr.classList.add("selected");
                showDetails(r, type);
            });
            tbody.appendChild(tr);
        });
        applyFilters(type);
    }

    function showDetails(r, type) {
        const set = (key, value) => ($(`detail-${key}-${type}`).textContent = value);
        set("id", r.reservation_token);
        set("name", r.name);
        set("phone", r.contact_number || "---");
        set("email", r.email || "---");
        set("type", r.reservation_type === "event" ? "Event" : "Regular");
        set("date", niceDate(r.date));
        set("guests", r.number_of_guests);
        set("start", toAMPM(r.start_time));
        set("end", toAMPM(r.end_time));
        set("equip", equipment(r));
        set("price", peso(r.estimated_price));
        set("payment", r.payment_method || "---");
        set("paymentid", r.payment_id || "---");
        set("downpayment", peso(r.downpayment));
        set("balance", peso(r.balance));
        const received = $(`detail-received-${type}`);
        if (r.payment_verified) {
            const when = r.payment_verified_at ? new Date(r.payment_verified_at).toLocaleDateString() : "";
            received.textContent = `${peso(r.amount_paid)} (checked by ${r.payment_verified_by || "admin"}${when ? ", " + when : ""})`;
            received.className = "";
        } else {
            received.textContent = "Not yet confirmed";
            received.className = "rd-received--pending";
        }

        if (type === "list") {
            selectedToken = r.reservation_token;
            selectedReservation = r;
            const payBtn = $("btn-payment-list");
            payBtn.querySelector("span").textContent = r.payment_verified ? "Edit Payment Received" : "Confirm Payment";
            payBtn.classList.toggle("is-done", r.payment_verified);
            $("reservation-details-section").style.display = "block";
            openDetailView("list");
        } else {
            const done = r.state === "COMPLETED";
            const cancelled = r.state === "CANCELLED";
            const kind = done ? "completed" : cancelled ? "cancelled" : "active";
            $("detail-status-history").className = `rh-status rh-status--${kind}`;
            $("detail-stateicon-history").className = "rh-status-icon fa-solid " +
                (done ? "fa-circle-check" : cancelled ? "fa-circle-xmark" : "fa-clock");
            set("state", r.state.charAt(0) + r.state.slice(1).toLowerCase());
            set("statenote", done ? "The guests were served. Nothing left to do."
                : cancelled ? "This reservation was cancelled. Nothing left to do."
                : "This reservation is still open.");
            $("reservation-historydetails-section").style.display = "block";
            openDetailView("history");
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
            $("action-modal-dismiss").textContent = "OK";
        } else {
            pendingState = state;
            const cancelling = state === "CANCELLED";
            title.textContent = cancelling ? "Cancel Reservation" : "Complete Reservation";
            text.textContent = cancelling ? "Are you sure you want to cancel this reservation? This can't be undone." : "Mark this reservation as complete?";
            confirmBtn.textContent = cancelling ? "Yes, Cancel It" : "Mark Complete";
            confirmBtn.className = cancelling ? "btn btn-danger" : "btn btn-primary";
            $("action-modal-dismiss").textContent = cancelling ? "Keep Reservation" : "Not Yet";
            confirmBtn.style.display = "";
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
                document.body.classList.remove("dash-detail-list");
                await loadAll();
            }
        } catch (err) {
            text.textContent = "Failed to update reservation.";
        }
        setTimeout(() => closeModal("actionModal"), 1200);
    });

    /* ---------------- admin confirms the GCash downpayment ---------------- */
    const payForm = $("paymentForm");
    const payInput = $("pm-amount");
    const payError = $("pm-error");

    $("btn-payment-list").addEventListener("click", () => {
        const r = selectedReservation;
        if (!r) return;
        $("pm-token").textContent = r.reservation_token;
        $("pm-ref").textContent = r.payment_id || "---";
        $("pm-expected").textContent = peso(r.downpayment);
        $("pm-total").textContent = peso(r.estimated_price);
        payInput.max = r.estimated_price;
        payInput.value = r.payment_verified ? r.amount_paid : r.downpayment;
        payError.textContent = "";
        $("pm-save").disabled = false;
        openModal("paymentModal");
        payInput.focus();
        payInput.select();
    });

    payForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const r = selectedReservation;
        const amount = parseFloat(payInput.value);
        if (!r) return;
        if (!(amount > 0) || amount > r.estimated_price) {
            payError.textContent = `Enter an amount from 0.01 to ${peso(r.estimated_price)}.`;
            return;
        }
        $("pm-save").disabled = true;
        try {
            const res = await fetch(`/api/reservations/${encodeURIComponent(r.reservation_token)}/payment`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ amount_received: amount }),
            });
            const data = await res.json().catch(() => ({}));
            if (res.status === 401) return (window.location.href = "/login");
            if (!res.ok) {
                payError.textContent = data.message || "Could not save the payment.";
                $("pm-save").disabled = false;
                return;
            }
            closeModal("paymentModal");
            await loadAll();
            showDetails(data.reservation, "list");
            const row = Array.from($("reservation-table-body-list").rows)
                .find((tr) => tr.dataset.token === data.reservation.reservation_token);
            if (row) row.classList.add("selected");
        } catch (err) {
            console.error(err);
            payError.textContent = "Network error. Please try again.";
            $("pm-save").disabled = false;
        }
    });

    /* ---------------- search + status filter (all words must match) ---------------- */
    const statusFilter = { list: "all", history: "all" };

    function applyFilters(type) {
        const input = $(`search-input-${type}`);
        const tbody = $(`reservation-table-body-${type}`);
        const keywords = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
        const status = statusFilter[type];
        let shown = 0;
        let dataRows = 0;
        Array.from(tbody.rows).forEach((row) => {
            if (!row.dataset.state && row.querySelector(".rl-empty")) return;
            dataRows += 1;
            const text = row.textContent.toLowerCase();
            const match = keywords.every((k) => text.includes(k)) && (status === "all" || row.dataset.state === status);
            row.style.display = match ? "" : "none";
            if (match) shown += 1;
        });
        const note = $(`nomatch-${type}`);
        if (note) {
            note.textContent = keywords.length ? "No reservations match your search." : `No ${status} reservations yet.`;
            note.hidden = !(dataRows && !shown);
        }
    }

    ["list", "history"].forEach((type) =>
        $(`search-input-${type}`).addEventListener("input", () => applyFilters(type))
    );

    document.querySelectorAll(".rh-filter").forEach((btn) =>
        btn.addEventListener("click", () => {
            document.querySelectorAll(".rh-filter").forEach((b) => {
                b.classList.toggle("is-active", b === btn);
                b.setAttribute("aria-pressed", b === btn ? "true" : "false");
            });
            statusFilter.history = btn.dataset.filter;
            applyFilters("history");
        })
    );

    loadAll();
});
