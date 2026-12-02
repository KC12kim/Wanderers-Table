/*********************************************************
 *  RESERVATION FLOW (Home + Menu pages)
 *
 *  Form -> POST /api/reservations/quote  (200 price / 400 invalid / 409 taken)
 *       -> Summary -> Payment details
 *       -> POST /api/reservations        (201 created / 400 / 409)
 *       -> Payment confirmed -> Booking success
 *
 *  Prices shown while typing are a preview; the server calculates
 *  the real price and that is what gets saved.
 *********************************************************/
(function () {
    "use strict";

    const RATES = { regularFlat: 75, regularHourly: 50, eventHourly: 1000, equipmentHourly: 150 };
    const OPEN_MINUTE = 13 * 60;   // 1:00 PM
    const CLOSE_OFFSET = 12 * 60;  // 1:00 AM = 720 minutes after opening

    const $ = (id) => document.getElementById(id);
    const form = $("reservationForm");
    if (!form) return;

    const typeInput = $("type");
    const regularBtn = $("regularTab");
    const eventBtn = $("eventTab");
    const slider = $("slider");
    const eventOptions = $("eventOptions");
    const nameInput = $("name");
    const emailInput = $("email");
    const contactInput = $("contact_number");
    const guestsInput = $("guests");
    const occasionInput = $("occasion");
    const dateInput = $("date");
    const startInput = $("start");
    const hoursInput = $("hours");
    const endInput = $("end");
    const projector = $("projector");
    const mic = $("mic");
    const priceText = $("priceText");

    const fieldErrors = {
        name: $("nameError"),
        email: $("emailError"),
        contact_number: $("contactError"),
        date: $("dateError"),
        start_time: $("startTimeError"),
        hours: $("endTimeError"),
    };

    let currentQuote = null;     // last successful quote from the server
    let currentPayload = null;   // the form data that produced it
    let savedReservation = null; // reservation returned by POST /api/reservations

    /* ---------------- modal helpers ---------------- */
    function closeAllModals() {
        document.querySelectorAll(".modal").forEach((m) => (m.style.display = "none"));
    }
    function showModal(id) {
        closeAllModals();
        $(id).style.display = "flex";
    }
    function closeModal(id) {
        $(id).style.display = "none";
    }
    function showError(message, returnToForm = true) {
        $("errorMessage").textContent = message;
        $("errorOkBtn").onclick = () => (returnToForm ? showModal("reservationFormModal") : closeAllModals());
        showModal("errorModal");
    }

    document.querySelectorAll("[data-close]").forEach((el) =>
        el.addEventListener("click", () => closeModal(el.dataset.close))
    );
    document.querySelectorAll(".bookTableBtn").forEach((btn) =>
        btn.addEventListener("click", () => showModal("reservationFormModal"))
    );

    /* ---------------- formatting ---------------- */
    function peso(n) {
        return "Php " + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function toAMPM(hhmm) {
        if (!hhmm) return "---";
        let [h, m] = hhmm.split(":").map(Number);
        const suffix = h >= 12 ? "PM" : "AM";
        return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${suffix}`;
    }
    function niceDate(iso) {
        if (!iso) return "---";
        const [y, m, d] = iso.split("-").map(Number);
        return new Date(y, m - 1, d).toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
    }
    function equipmentText(r) {
        const list = [];
        if (r.projector) list.push("Projector");
        if (r.mic) list.push("Speaker with Microphone");
        return list.length ? list.join(", ") : "None";
    }

    /* ---------------- business-rule preview ---------------- */
    function bookedHours(type, hours) {
        return type === "event" || hours >= 2 ? Math.ceil(hours) : hours;
    }
    function previewPrice() {
        // Show a fee only once the customer has picked when they're coming.
        if (!dateInput.value || !startInput.value) {
            priceText.textContent = peso(0);
            return;
        }
        const hours = parseFloat(hoursInput.value) || 0;
        const guests = parseInt(guestsInput.value, 10) || 1;
        const billed = bookedHours(typeInput.value, hours);
        let total;
        if (typeInput.value === "regular") {
            total = hours < 2 ? RATES.regularFlat * guests : RATES.regularHourly * billed * guests;
        } else {
            total = RATES.eventHourly * billed;
            if (projector.checked) total += RATES.equipmentHourly * billed;
            if (mic.checked) total += RATES.equipmentHourly * billed;
        }
        priceText.textContent = peso(total);
    }
    function previewEndTime() {
        if (!startInput.value || !hoursInput.value) {
            endInput.value = "";
            return;
        }
        const [h, m] = startInput.value.split(":").map(Number);
        const minutes = h * 60 + m + Math.round(bookedHours(typeInput.value, parseFloat(hoursInput.value)) * 60);
        const hh = Math.floor(minutes / 60) % 24;
        endInput.value = toAMPM(`${String(hh).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`);
    }
    function refreshPreview() {
        previewEndTime();
        previewPrice();
    }

    /* ---------------- tabs ---------------- */
    function setType(type) {
        typeInput.value = type;
        const isEvent = type === "event";
        slider.style.left = isEvent ? "50%" : "0%";
        eventBtn.classList.toggle("active", isEvent);
        regularBtn.classList.toggle("active", !isEvent);
        eventOptions.style.display = isEvent ? "block" : "none";
        document.querySelectorAll(".equip-option").forEach((o) => (o.style.display = isEvent ? "flex" : "none"));
        if (!isEvent) {
            projector.checked = false;
            mic.checked = false;
        }
        refreshPreview();
    }
    regularBtn.addEventListener("click", () => setType("regular"));
    eventBtn.addEventListener("click", () => setType("event"));

    /* ---------------- client-side validation ---------------- */
    function clearErrors() {
        Object.values(fieldErrors).forEach((el) => el && (el.textContent = ""));
    }
    function setFieldError(field, message) {
        const el = fieldErrors[field];
        if (el) el.textContent = message;
    }
    function validateForm() {
        clearErrors();
        let ok = true;
        const fail = (field, msg) => {
            setFieldError(field, msg);
            ok = false;
        };

        if (nameInput.value.trim().length < 2) fail("name", "Name must be at least 2 characters.");
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(emailInput.value.trim())) fail("email", "Enter a valid email address.");
        if (!/^09\d{9}$/.test(contactInput.value.trim())) fail("contact_number", "Phone number must be 11 digits starting with 09.");
        if (!dateInput.value) fail("date", "Please select a date.");
        if (!startInput.value) {
            fail("start_time", "Please enter a start time.");
        } else {
            const [h, m] = startInput.value.split(":").map(Number);
            const offset = (h * 60 + m - OPEN_MINUTE + 1440) % 1440;
            const hours = parseFloat(hoursInput.value);
            if (offset >= CLOSE_OFFSET) {
                fail("start_time", "Cafe opens at 1 PM and closes at 1 AM.");
            } else if (!(hours >= 0.5)) {
                fail("hours", "Please enter duration in hours.");
            } else if (offset + bookedHours(typeInput.value, hours) * 60 > CLOSE_OFFSET) {
                fail("hours", "Reservation must end by 1 AM.");
            }
        }
        return ok;
    }

    nameInput.addEventListener("input", () =>
        setFieldError("name", nameInput.value.trim().length < 2 ? "Name must be at least 2 characters." : ""));
    contactInput.addEventListener("input", () =>
        setFieldError("contact_number", /^09\d{9}$/.test(contactInput.value) ? "" : "Phone number must be 11 digits starting with 09."));

    [dateInput, startInput, hoursInput, guestsInput, projector, mic].forEach((el) => {
        el.addEventListener("input", refreshPreview);
        el.addEventListener("change", refreshPreview);
    });

    // Don't allow picking past dates in the date picker.
    const today = new Date();
    dateInput.min = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

    /* ---------------- API ---------------- */
    function buildPayload() {
        const isEvent = typeInput.value === "event";
        return {
            reservation_type: typeInput.value,
            name: nameInput.value.trim(),
            email: emailInput.value.trim(),
            contact_number: contactInput.value.trim(),
            number_of_guests: parseInt(guestsInput.value, 10),
            occasion: occasionInput.value || null,
            date: dateInput.value,
            start_time: startInput.value,
            hours: parseFloat(hoursInput.value),
            projector: isEvent && projector.checked,
            mic: isEvent && mic.checked,
        };
    }

    async function postJSON(url, body) {
        const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        let data = {};
        try {
            data = await res.json();
        } catch (_) {
            /* non-JSON response */
        }
        return { status: res.status, data };
    }

    function handleApiError(status, data) {
        if (status === 400 && data.errors) {
            Object.entries(data.errors).forEach(([field, msg]) => setFieldError(field, msg));
        }
        showError(data.message || "Something went wrong. Please try again.");
    }

    /* Step 1: submit form -> quote */
    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (!validateForm()) return;

        const payload = buildPayload();
        try {
            const { status, data } = await postJSON("/api/reservations/quote", payload);
            if (status !== 200) return handleApiError(status, data);

            currentPayload = payload;
            currentQuote = data;

            $("sumName").textContent = payload.name;
            $("sumContact").textContent = payload.contact_number;
            $("sumDate").textContent = niceDate(payload.date);
            $("sumGuests").textContent = payload.number_of_guests;
            $("sumStart").textContent = toAMPM(data.start_time);
            $("sumEnd").textContent = toAMPM(data.end_time);
            $("sumEquip").textContent = equipmentText(payload);
            $("sumPrice").textContent = peso(data.estimated_price);
            priceText.textContent = peso(data.estimated_price);
            showModal("summaryModal");
        } catch (err) {
            console.error(err);
            showError("Network error. Please try again.");
        }
    });

    $("summaryCancelBtn").addEventListener("click", () => showModal("reservationFormModal"));

    /* Step 2: payment details (breakdown comes from the server quote) */
    $("goToPaymentBtn").addEventListener("click", () => {
        if (!currentQuote) return showModal("reservationFormModal");

        $("pd_time").textContent = `${niceDate(currentPayload.date)}, ${toAMPM(currentQuote.start_time)} - ${toAMPM(currentQuote.end_time)}`;
        $("pd_guests").textContent = currentPayload.number_of_guests;
        $("pd_hours").textContent = currentQuote.hours;

        const list = $("pd_breakdown_list");
        list.replaceChildren();
        currentQuote.breakdown.forEach((item) => {
            const row = document.createElement("div");
            row.className = "pay-row";
            const label = document.createElement("span");
            label.textContent = item.label;
            const value = document.createElement("span");
            value.textContent = `${item.detail} = ${peso(item.amount)}`;
            row.append(label, value);
            list.appendChild(row);
        });
        $("pd_total").textContent = peso(currentQuote.estimated_price);
        showModal("paymentDetailsModal");
    });

    /* Step 3: "pay" and save the reservation */
    $("payContinueBtn").addEventListener("click", async () => {
        if (!currentPayload) return showModal("reservationFormModal");

        $("proc_name").textContent = currentPayload.name;
        $("proc_guests").textContent = currentPayload.number_of_guests;
        $("proc_when").textContent = `${niceDate(currentPayload.date)}, ${toAMPM(currentQuote.start_time)}`;
        showModal("reservationModal");

        const MIN_DISPLAY_MS = 1500;
        const started = Date.now();
        let result;
        try {
            result = await postJSON("/api/reservations", currentPayload);
        } catch (err) {
            console.error(err);
            result = { status: 0, data: { message: "Network error. Please try again." } };
        }
        await new Promise((r) => setTimeout(r, Math.max(0, MIN_DISPLAY_MS - (Date.now() - started))));

        if (result.status !== 201) return handleApiError(result.status, result.data);

        savedReservation = result.data.reservation;
        $("pc_amount").textContent = peso(savedReservation.estimated_price);
        $("pc_date").textContent = new Date(savedReservation.created_at).toLocaleString(undefined, {
            weekday: "long", year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit",
        });
        $("pc_trans_id").textContent = savedReservation.payment_id;
        showModal("paymentConfirmedModal");
    });

    /* Step 4: show the saved booking (data comes back from the database) */
    function showSuccess() {
        if (!savedReservation) return closeAllModals();
        const r = savedReservation;
        $("rs_token").textContent = r.reservation_token;
        $("rs_name").textContent = r.name;
        $("rs_date").textContent = niceDate(r.date);
        $("rs_guests").textContent = r.number_of_guests;
        $("rs_start").textContent = toAMPM(r.start_time);
        $("rs_end").textContent = toAMPM(r.end_time);
        $("rs_equip").textContent = equipmentText(r);
        $("rs_state").textContent = r.state;
        showModal("reservationSuccessModal");

        form.reset();
        setType("regular");
        clearErrors();
        currentQuote = currentPayload = null;
    }
    $("paymentConfirmedDone").addEventListener("click", showSuccess);
    $("paymentConfirmedClose").addEventListener("click", showSuccess);

    /* init */
    closeAllModals();
    setType("regular");
})();
