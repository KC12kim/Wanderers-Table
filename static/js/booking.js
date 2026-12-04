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

    // Same rules as cafe/booking.py (the server has the final say).
    const RATES = { table: 200, tableHourly: 100, extraChair: 50 };
    const OPEN_MINUTE = 10 * 60;   // 10:00 AM
    const CLOSE_OFFSET = 13 * 60;  // 11:00 PM = 780 minutes after opening
    const MAX_HOURS = { regular: 2, event: 6 };
    const MAX_TABLES = { regular: 2, event: 10 };
    const SLOT_MINUTES = { regular: 30, event: 60 };  // start-time step, length step, overtime allowance
    const INCLUDED_CHAIRS = 4;
    const EXTRA_CHAIRS_PER_TABLE = 2;
    const EVENT_MAX_GUESTS = 60;
    const EVENT_MIN_DAYS_AHEAD = 7;

    const $ = (id) => document.getElementById(id);
    const form = $("reservationForm");
    if (!form) return;

    const typeInput = $("type");
    const regularBtn = $("regularTab");
    const eventBtn = $("eventTab");
    const slider = $("slider");
    const nameInput = $("name");
    const emailInput = $("email");
    const contactInput = $("contact_number");
    const guestsInput = $("guests");
    const occasionInput = $("occasion");
    const dateInput = $("date");
    const startInput = $("start");
    const hoursInput = $("hours");
    const endInput = $("end");
    const tablesInput = $("tables");
    const addChairs = $("addChairs");
    const chairsInput = $("extra_chairs");
    const priceText = $("priceText");

    const fieldErrors = {
        name: $("nameError"),
        email: $("emailError"),
        contact_number: $("contactError"),
        date: $("dateError"),
        start_time: $("startTimeError"),
        hours: $("endTimeError"),
        tables: $("tablesError"),
        number_of_guests: $("guestsError"),
        extra_chairs: $("chairsError"),
    };

    let currentQuote = null;     // last successful quote from the server
    let currentPayload = null;   // the form data that produced it
    let savedReservation = null; // reservation returned by POST /api/reservations

    /* ---------------- modal helpers ---------------- */
    const bookingModals = () => document.querySelectorAll(".bk-modal");
    function lockPage(on) {
        document.documentElement.classList.toggle("bk-locked", on);
    }
    function closeAllModals() {
        bookingModals().forEach((m) => (m.style.display = "none"));
        lockPage(false);
    }
    function showModal(id) {
        closeAllModals();
        const modal = $(id);
        modal.style.display = "flex";
        lockPage(true);
        const body = modal.querySelector(".bk-body");
        if (body) body.scrollTop = 0;
        const box = modal.querySelector(".bk-dialog");
        if (box) {
            box.tabIndex = -1;
            box.focus({ preventScroll: true });
        }
    }
    function closeModal(id) {
        $(id).style.display = "none";
        if (![...bookingModals()].some((m) => m.style.display === "flex")) lockPage(false);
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
        btn.addEventListener("click", () => {
            showModal("reservationFormModal");
            nameInput.focus({ preventScroll: true });
        })
    );

    // Esc closes the open dialog (not while a payment is processing).
    document.addEventListener("keydown", (e) => {
        if (e.key !== "Escape") return;
        const open = [...bookingModals()].find((m) => m.style.display === "flex");
        if (!open || open.id === "reservationModal") return;
        if (open.id === "errorModal") return $("errorOkBtn").click();
        if (open.id === "paymentConfirmedModal") return showSuccess();
        closeModal(open.id);
    });

    /* ---------------- formatting ---------------- */
    function peso(n) {
        return "PHP " + Number(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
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
    function plural(n, word) {
        return `${n} ${word}${n === 1 ? "" : "s"}`;
    }
    function tablesText(r) {
        const tables = r.tables || 1;
        const extra = r.extra_chairs || 0;
        return plural(tables, "table") + (extra ? `, ${plural(extra, "added chair")}` : "") +
            ` (${tables * INCLUDED_CHAIRS + extra} seats)`;
    }
    function hoursLabel(h) {
        return h === 0.5 ? "30 min" : `${h} ${h === 1 ? "hour" : "hours"}`;
    }
    function overtimeText(type, tables) {
        const minutes = SLOT_MINUTES[type];
        const fee = RATES.tableHourly * tables * minutes / 60;
        return `Need more time? You can stay up to ${minutes === 60 ? "1 more hour" : "30 more minutes"} ` +
            `for ${peso(fee)} (${peso(RATES.tableHourly * minutes / 60)} per table), paid at the restaurant.`;
    }

    /* ---------------- business-rule preview ---------------- */
    const tableCount = () => parseInt(tablesInput.value, 10) || 1;
    const guestCount = () => parseInt(guestsInput.value, 10) || 0;
    // Chairs the guests need beyond the 4 included per table (added automatically).
    const neededChairs = () => Math.max(0, guestCount() - tableCount() * INCLUDED_CHAIRS);
    const extraChairCount = () =>
        Math.max(neededChairs(), addChairs.checked ? parseInt(chairsInput.value, 10) || 0 : 0);

    function previewPrice() {
        // The fee depends on tables, guests (chairs) and length, so show it as
        // soon as the guests are entered; date and start time don't change it.
        if (!(guestCount() >= 1)) {
            priceText.textContent = peso(0);
            return;
        }
        const tables = tableCount();
        const hours = parseFloat(hoursInput.value) || 0;     // no length chosen yet = 0 hours
        const total = RATES.table * tables + RATES.tableHourly * tables * hours + RATES.extraChair * extraChairCount();
        priceText.textContent = peso(total);
    }
    function previewEndTime() {
        if (!startInput.value || !hoursInput.value) {
            endInput.value = "";
            return;
        }
        const [h, m] = startInput.value.split(":").map(Number);
        const minutes = h * 60 + m + Math.round(parseFloat(hoursInput.value) * 60);
        endInput.value = toAMPM(`${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`);
    }
    // Chairs the customer picked themselves (null = none). Chairs added only
    // because of the guest count follow the guests up and down.
    let chosenChairs = null;
    function refreshSeats() {
        const tables = tableCount();
        const maxExtra = tables * EXTRA_CHAIRS_PER_TABLE;
        const needed = Math.min(neededChairs(), maxExtra);
        chairsInput.max = maxExtra;
        chairsInput.min = Math.max(1, needed);
        if (parseInt(chairsInput.value, 10) > maxExtra) chairsInput.value = maxExtra;
        // Chairs = what the guests need, or more if the customer asked for more.
        const chairs = Math.min(Math.max(needed, chosenChairs || 0), maxExtra);
        addChairs.checked = chairs > 0 || (chosenChairs !== null && addChairs.checked);
        const typed = parseInt(chairsInput.value, 10) || 0;
        // don't overwrite the number while the customer is typing it (unless it's below what's needed)
        if (chairs > 0 && (document.activeElement !== chairsInput || typed < needed)) chairsInput.value = chairs;
        addChairs.disabled = needed > 0;
        $("chairCountField").hidden = !addChairs.checked;
        const extra = extraChairCount();
        $("seatsText").textContent = `Seats: ${tables * INCLUDED_CHAIRS + extra} ` +
            `(${tables * INCLUDED_CHAIRS} included${extra ? ` + ${extra} additional` : ""}). Each table holds up to 6 chairs.` +
            (needed > 0 ? ` ${needed} additional chair${needed === 1 ? " was" : "s were"} added for your ${guestCount()} guests.` : "");
        $("guestsHint").textContent = `1–${maxGuests()} guests` +
            (typeInput.value === "event" ? " for an event." : ` (${plural(MAX_TABLES.regular, "table")} max).`);
        document.querySelectorAll(".overtimeNote").forEach((el) => (el.textContent = overtimeText(typeInput.value, tables)));
    }
    /* Guests and chairs accept digits only, within the allowed range.
       Too many guests for the chosen tables is reported on submit ("Please add tables"). */
    const seatsPerTable = INCLUDED_CHAIRS + EXTRA_CHAIRS_PER_TABLE;
    function maxGuests() {
        const type = typeInput.value;
        return type === "event" ? Math.min(EVENT_MAX_GUESTS, MAX_TABLES.event * seatsPerTable)
                                : MAX_TABLES.regular * seatsPerTable;
    }
    function digitsOnly(input) {
        const clean = input.value.replace(/\D/g, "").replace(/^0+(?=\d)/, "");
        if (clean !== input.value) input.value = clean;
        return clean === "" ? null : parseInt(clean, 10);
    }
    function limitGuests() {
        const guests = digitsOnly(guestsInput);
        if (guests === null) return;                 // still typing; checked on blur / submit
        const most = maxGuests();
        if (guests > most) guestsInput.value = most;
    }
    guestsInput.addEventListener("input", limitGuests);
    guestsInput.addEventListener("blur", () => {
        if (!(parseInt(guestsInput.value, 10) >= 1)) guestsInput.value = 1;
        refreshPreview();
    });
    addChairs.addEventListener("change", () => {
        chosenChairs = addChairs.checked ? Math.max(1, parseInt(chairsInput.value, 10) || 1) : null;
    });
    function rememberChosenChairs() {
        const chairs = parseInt(chairsInput.value, 10) || 0;
        if (chairs > 0) chosenChairs = chairs > neededChairs() ? chairs : null;  // only extras beyond what's needed
    }
    chairsInput.addEventListener("input", rememberChosenChairs);
    chairsInput.addEventListener("change", rememberChosenChairs);
    chairsInput.addEventListener("input", () => {
        const chairs = digitsOnly(chairsInput);
        const most = tableCount() * EXTRA_CHAIRS_PER_TABLE;
        if (chairs !== null && chairs > most) chairsInput.value = most;
    });
    chairsInput.addEventListener("blur", () => {
        const least = Math.max(1, neededChairs());
        if (!(parseInt(chairsInput.value, 10) >= least)) chairsInput.value = Math.min(least, tableCount() * EXTRA_CHAIRS_PER_TABLE);
        refreshPreview();
    });

    function refreshPreview() {
        refreshSeats();
        previewEndTime();
        previewPrice();
    }

    /* Dropdown choices for the selected type: tables, start times, lengths. */
    function fillSelect(select, options, keep) {
        select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
        const values = options.map(([v]) => String(v));
        select.value = values.includes(String(keep)) ? String(keep) : values[0];
    }
    function fillChoices(type) {
        fillSelect(tablesInput, Array.from({ length: MAX_TABLES[type] }, (_, i) => [i + 1, plural(i + 1, "table")]),
                   tablesInput.value || 1);
        const step = SLOT_MINUTES[type];
        const starts = [["", "Choose a time"]];
        for (let offset = 0; offset + step <= CLOSE_OFFSET; offset += step) {
            const minute = OPEN_MINUTE + offset;
            const hhmm = `${String(Math.floor(minute / 60)).padStart(2, "0")}:${String(minute % 60).padStart(2, "0")}`;
            starts.push([hhmm, toAMPM(hhmm)]);
        }
        fillSelect(startInput, starts, startInput.value);
        const lengths = [["", "0 hours"]];
        for (let h = step / 60; h <= MAX_HOURS[type]; h += step / 60) lengths.push([h, hoursLabel(h)]);
        fillSelect(hoursInput, lengths, hoursInput.value);
    }
    function isoDate(d) {
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    }
    function setDateLimit(type) {
        const first = new Date();
        if (type === "event") first.setDate(first.getDate() + EVENT_MIN_DAYS_AHEAD);
        dateInput.min = isoDate(first);
        if (dateInput.value && dateInput.value < dateInput.min) dateInput.value = "";
        $("eventDateHint").hidden = type !== "event";
    }

    /* ---------------- tabs ---------------- */
    function setType(type) {
        typeInput.value = type;
        const isEvent = type === "event";
        slider.classList.toggle("is-right", isEvent);
        eventBtn.classList.toggle("active", isEvent);
        regularBtn.classList.toggle("active", !isEvent);
        eventBtn.setAttribute("aria-pressed", String(isEvent));
        regularBtn.setAttribute("aria-pressed", String(!isEvent));
        $("typeHint").textContent = isEvent
            ? `The whole restaurant: up to ${MAX_TABLES.event} tables and ${EVENT_MAX_GUESTS} guests, ${MAX_HOURS.event} hours max. ` +
              `PHP ${RATES.table} per table + PHP ${RATES.tableHourly} per table per hour.`
            : `1–${MAX_TABLES.regular} tables, ${MAX_HOURS.regular} hours max. ` +
              `PHP ${RATES.table} per table + PHP ${RATES.tableHourly} per table per hour.`;
        fillChoices(type);
        limitGuests();
        setDateLimit(type);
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
        const type = typeInput.value;
        const tables = tableCount();
        const extra = extraChairCount();
        const guests = parseInt(guestsInput.value, 10);

        if (nameInput.value.trim().length < 2) fail("name", "Name must be at least 2 characters.");
        if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(emailInput.value.trim())) fail("email", "Enter a valid email address.");
        if (!/^09\d{9}$/.test(contactInput.value.trim())) fail("contact_number", "Phone number must be 11 digits starting with 09.");
        if (!dateInput.value) fail("date", "Please select a date.");
        else if (dateInput.value < dateInput.min) {
            fail("date", type === "event" ? "Events must be booked at least 1 week in advance." : "Please pick a future date.");
        }

        const tooManyGuests = guests > tables * (INCLUDED_CHAIRS + EXTRA_CHAIRS_PER_TABLE);
        if (addChairs.checked && !tooManyGuests && !(extra >= 1 && extra <= tables * EXTRA_CHAIRS_PER_TABLE)) {
            fail("extra_chairs", `Add 1 to ${tables * EXTRA_CHAIRS_PER_TABLE} chairs (up to 2 per table).`);
        }
        if (!(guests >= 1)) {
            fail("number_of_guests", "Enter the number of guests.");
        } else if (type === "event" && guests > EVENT_MAX_GUESTS) {
            fail("number_of_guests", `Events are limited to ${EVENT_MAX_GUESTS} guests.`);
        } else if (guests > tables * (INCLUDED_CHAIRS + EXTRA_CHAIRS_PER_TABLE)) {
            fail("number_of_guests", `${plural(tables, "table")} seat at most ${tables * (INCLUDED_CHAIRS + EXTRA_CHAIRS_PER_TABLE)} guests (6 chairs per table). Please add tables.`);
        }

        if (!hoursInput.value) fail("hours", "Please choose how long you'll stay.");
        if (!startInput.value) {
            fail("start_time", "Please choose a start time.");
        } else if (hoursInput.value) {
            const [h, m] = startInput.value.split(":").map(Number);
            const offset = h * 60 + m - OPEN_MINUTE;
            if (offset + parseFloat(hoursInput.value) * 60 > CLOSE_OFFSET) {
                fail("hours", "Reservation must end by 11:00 PM (closing time).");
            }
        }
        return ok;
    }

    nameInput.addEventListener("input", () =>
        setFieldError("name", nameInput.value.trim().length < 2 ? "Name must be at least 2 characters." : ""));
    contactInput.addEventListener("input", () =>
        setFieldError("contact_number", /^09\d{9}$/.test(contactInput.value) ? "" : "Phone number must be 11 digits starting with 09."));

    [dateInput, startInput, hoursInput, guestsInput, tablesInput, addChairs, chairsInput].forEach((el) => {
        el.addEventListener("input", refreshPreview);
        el.addEventListener("change", refreshPreview);
    });

    // Clear a field's old error message as soon as the customer changes it.
    [[dateInput, ["date"]], [startInput, ["start_time", "hours"]], [hoursInput, ["hours"]],
     [tablesInput, ["tables", "number_of_guests"]], [guestsInput, ["number_of_guests"]],
     [addChairs, ["extra_chairs", "number_of_guests"]], [chairsInput, ["extra_chairs", "number_of_guests"]],
     [emailInput, ["email"]]].forEach(([el, fields]) =>
        el.addEventListener("change", () => fields.forEach((f) => setFieldError(f, "")))
    );

    /* ---------------- API ---------------- */
    function buildPayload() {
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
            tables: tableCount(),
            extra_chairs: extraChairCount(),
        };
    }

    /* Price breakdown rows (from the server quote): label + detail, amount */
    function renderBreakdown(list, breakdown) {
        if (!list) return;
        list.replaceChildren(...(breakdown || []).map((item) => {
            const row = document.createElement("div");
            row.className = "pay-row";
            const text = document.createElement("span");
            const label = document.createElement("strong");
            label.textContent = item.label;
            const detail = document.createElement("small");
            detail.textContent = item.detail.replace(/Php /g, "PHP ");
            text.append(label, detail);
            const value = document.createElement("span");
            value.className = "pay-amount";
            value.textContent = peso(item.amount);
            row.append(text, value);
            return row;
        }));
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
        if (!validateForm()) {
            const bad = form.querySelector(".bk-field:has(.error:not(:empty)) :is(input, select)")
                || ($("endTimeError").textContent ? hoursInput : null);
            if (bad) {
                bad.focus({ preventScroll: true });
                bad.scrollIntoView({ block: "center", behavior: "smooth" });
            }
            return;
        }

        const payload = buildPayload();
        try {
            const { status, data } = await postJSON("/api/reservations/quote", payload);
            if (status !== 200) return handleApiError(status, data);

            currentPayload = payload;
            currentQuote = data;

            $("sumType").textContent = payload.reservation_type === "event" ? "Event reservation" : "Regular reservation";
            $("sumName").textContent = payload.name;
            $("sumEmail").textContent = payload.email;
            $("sumContact").textContent = payload.contact_number;
            $("sumDate").textContent = niceDate(payload.date);
            $("sumGuests").textContent = payload.number_of_guests;
            $("sumStart").textContent = toAMPM(data.start_time);
            $("sumEnd").textContent = toAMPM(data.end_time);
            $("sumEquip").textContent = tablesText(payload);
            renderBreakdown($("sumBreakdown"), data.breakdown);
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

        renderBreakdown($("pd_breakdown_list"), currentQuote.breakdown);
        $("pd_total").textContent = peso(currentQuote.estimated_price);
        $("pd_balance").textContent = peso(currentQuote.balance);
        $("pd_downpayment").textContent = peso(currentQuote.downpayment);
        $("pd_qr_amount").textContent = peso(currentQuote.downpayment);
        $("referenceError").textContent = "";
        showModal("paymentDetailsModal");
    });

    /* GCash QR: show a placeholder until static/images/gcash-qr.png exists */
    function showQrPlaceholder() {
        $("gcashQrImg").hidden = true;
        $("gcashQrMissing").hidden = false;
    }
    $("gcashQrImg").addEventListener("error", showQrPlaceholder);
    if ($("gcashQrImg").complete && $("gcashQrImg").naturalWidth === 0) showQrPlaceholder();

    const referenceInput = $("payment_reference");
    const cleanReference = () => referenceInput.value.replace(/\D/g, "");
    // GCash Ref No. is 13 digits, shown as "1234 567 890123" while typing.
    function formatReference(digits) {
        return [digits.slice(0, 4), digits.slice(4, 7), digits.slice(7, 13)].filter(Boolean).join(" ");
    }
    referenceInput.addEventListener("input", () => {
        $("referenceError").textContent = "";
        const caret = referenceInput.selectionStart;
        const digitsBeforeCaret = referenceInput.value.slice(0, caret).replace(/\D/g, "").length;
        const formatted = formatReference(cleanReference().slice(0, 13));
        if (formatted === referenceInput.value) return;
        referenceInput.value = formatted;
        // keep the cursor after the same digit it was after
        let pos = 0;
        for (let seen = 0; pos < formatted.length && seen < digitsBeforeCaret; pos++) {
            if (/\d/.test(formatted[pos])) seen++;
        }
        referenceInput.setSelectionRange(pos, pos);
    });

    /* Step 3: customer paid by QR -> save the reservation with the GCash reference number */
    $("payContinueBtn").addEventListener("click", async () => {
        if (!currentPayload) return showModal("reservationFormModal");
        if (!/^\d{13}$/.test(cleanReference())) {
            $("referenceError").textContent = "Enter the 13-digit reference number from your GCash receipt.";
            referenceInput.focus();
            return;
        }

        $("proc_name").textContent = currentPayload.name;
        $("proc_guests").textContent = currentPayload.number_of_guests;
        $("proc_when").textContent = `${niceDate(currentPayload.date)}, ${toAMPM(currentQuote.start_time)}`;
        showModal("reservationModal");

        const MIN_DISPLAY_MS = 1500;
        const started = Date.now();
        let result;
        try {
            result = await postJSON("/api/reservations", { ...currentPayload, payment_reference: cleanReference() });
        } catch (err) {
            console.error(err);
            result = { status: 0, data: { message: "Network error. Please try again." } };
        }
        await new Promise((r) => setTimeout(r, Math.max(0, MIN_DISPLAY_MS - (Date.now() - started))));

        if (result.status === 400 && result.data.errors && result.data.errors.payment_reference) {
            showModal("paymentDetailsModal");
            $("referenceError").textContent = result.data.errors.payment_reference;
            return;
        }
        if (result.status !== 201) return handleApiError(result.status, result.data);
        showPaymentConfirmed(result.data.reservation);
    });

    function showPaymentConfirmed(reservation) {
        savedReservation = reservation;
        $("pc_amount").textContent = peso(savedReservation.downpayment);
        $("pc_balance").textContent = peso(savedReservation.balance);
        $("pc_date").textContent = new Date(savedReservation.created_at).toLocaleString(undefined, {
            weekday: "long", year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit",
        });
        $("pc_trans_id").textContent = formatReference(String(savedReservation.payment_id || ""));
        showModal("paymentConfirmedModal");
    }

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
        $("rs_equip").textContent = tablesText(r);
        const status = statusInfo(r);
        $("rs_state").textContent = status.label;
        $("rs_state").className = "bk-state bk-state--" + status.kind;
        $("rs_balance").textContent = peso(r.balance);
        showModal("reservationSuccessModal");

        form.reset();
        chosenChairs = null;
        referenceInput.value = "";
        setType("regular");
        clearErrors();
        currentQuote = currentPayload = null;
    }
    $("paymentConfirmedDone").addEventListener("click", showSuccess);

    $("rsCopyBtn").addEventListener("click", async () => {
        const label = $("rsCopyBtn").querySelector("span");
        try {
            await navigator.clipboard.writeText($("rs_token").textContent);
            label.textContent = "Copied";
        } catch (_) {
            label.textContent = "Copy failed";
        }
        setTimeout(() => (label.textContent = "Copy"), 2000);
    });
    $("paymentConfirmedClose").addEventListener("click", showSuccess);

    /* ---------------- downloadable receipt (PNG drawn on a canvas) ---------------- */
    async function downloadReceipt() {
        const r = savedReservation;
        if (!r) return;
        if (document.fonts && document.fonts.ready) await document.fonts.ready;

        const W = 720, PAD = 56, SCALE = 2;
        const css = getComputedStyle(document.documentElement);
        const body = (css.getPropertyValue("--wt-font-body") || "Arial, sans-serif").trim();
        const display = (css.getPropertyValue("--wt-font-display") || "Georgia, serif").trim();
        const ink = "#1f3a32", gold = "#9a7632", muted = "#6b7a73", line = "#e3dccb";

        const when = new Date(r.created_at).toLocaleString(undefined, {
            year: "numeric", month: "long", day: "numeric", hour: "2-digit", minute: "2-digit",
        });
        const details = [
            ["Name", r.name],
            ["Email", r.email],
            ["Contact", r.contact_number],
            ["Type", r.reservation_type === "event" ? "Event reservation" : "Regular reservation"],
            ["Date", niceDate(r.date)],
            ["Time", `${toAMPM(r.start_time)} – ${toAMPM(r.end_time)}`],
            ["Guests", String(r.number_of_guests)],
            ["Tables & chairs", tablesText(r)],
        ];
        const items = (r.breakdown || []).map((b) => [b.label, peso(b.amount)]);
        const payment = [
            ["Total amount", peso(r.estimated_price)],
            ["Downpayment sent (GCash, to be confirmed)", peso(r.downpayment)],
            ["Balance due at the restaurant", peso(r.balance)],
        ];
        const H = 330 + (details.length + items.length + payment.length) * 34 + 3 * 70 + 170;

        const canvas = document.createElement("canvas");
        canvas.width = W * SCALE;
        canvas.height = H * SCALE;
        const ctx = canvas.getContext("2d");
        ctx.scale(SCALE, SCALE);
        ctx.fillStyle = "#fbf9f4";
        ctx.fillRect(0, 0, W, H);
        ctx.fillStyle = ink;
        ctx.fillRect(0, 0, W, 8);

        let y = 70;
        ctx.textAlign = "center";
        ctx.fillStyle = gold;
        ctx.font = `600 13px ${body}`;
        ctx.fillText("THE", W / 2, y);
        ctx.fillStyle = ink;
        ctx.font = `600 38px ${display}`;
        ctx.fillText("Wanderer's Table", W / 2, (y += 40));
        ctx.fillStyle = muted;
        ctx.font = `500 15px ${body}`;
        ctx.fillText("Reservation Receipt", W / 2, (y += 30));

        // reservation ID box
        y += 26;
        ctx.fillStyle = "#f1ece0";
        ctx.fillRect(PAD, y, W - 2 * PAD, 64);
        ctx.fillStyle = muted;
        ctx.font = `600 12px ${body}`;
        ctx.fillText("RESERVATION ID", W / 2, y + 24);
        ctx.fillStyle = ink;
        ctx.font = `700 22px Consolas, "Courier New", monospace`;
        ctx.fillText(r.reservation_token, W / 2, y + 50);
        y += 64;

        const rule = () => {
            ctx.strokeStyle = line;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(PAD, y);
            ctx.lineTo(W - PAD, y);
            ctx.stroke();
        };
        const heading = (text) => {
            y += 46;
            ctx.textAlign = "left";
            ctx.fillStyle = gold;
            ctx.font = `600 12px ${body}`;
            ctx.fillText(text.toUpperCase(), PAD, y);
            y += 12;
            rule();
        };
        const row = (label, value, strong = false) => {
            y += 34;
            ctx.textAlign = "left";
            ctx.fillStyle = strong ? ink : muted;
            ctx.font = `${strong ? 600 : 400} 15px ${body}`;
            ctx.fillText(label, PAD, y);
            ctx.textAlign = "right";
            ctx.fillStyle = ink;
            ctx.font = `${strong ? 700 : 500} 15px ${body}`;
            let text = String(value);
            while (ctx.measureText(text).width > W - 2 * PAD - 230 && text.length > 4) text = text.slice(0, -2);
            ctx.fillText(text === String(value) ? text : text + "…", W - PAD, y);
        };

        heading("Booking details");
        details.forEach(([l, v]) => row(l, v));
        heading("Price breakdown");
        items.forEach(([l, v]) => row(l, v));
        heading("Payment");
        payment.forEach(([l, v], i) => row(l, v, i > 0));
        row("GCash Ref No.", formatReference(String(r.payment_id || "")));
        row("Submitted on", when);

        y += 50;
        ctx.textAlign = "center";
        ctx.fillStyle = muted;
        ctx.font = `400 13px ${body}`;
        ctx.fillText("Your downpayment will be checked against our GCash records.", W / 2, y);
        ctx.fillText("Please show this receipt or your reservation ID when you arrive.", W / 2, (y += 20));
        ctx.fillText(`Staying longer? Up to ${r.overtime_minutes === 60 ? "1 hour" : "30 minutes"} more for ` +
                     `${peso(r.overtime_fee)}, paid at the restaurant.`, W / 2, (y += 20));
        ctx.fillText(`Check your booking status: ${window.location.origin}/?booking=${r.reservation_token}`, W / 2, (y += 20));

        const link = document.createElement("a");
        link.download = `receipt-${r.reservation_token}.png`;
        link.href = canvas.toDataURL("image/png");
        document.body.appendChild(link);
        link.click();
        link.remove();
    }
    document.querySelectorAll(".receiptBtn").forEach((btn) =>
        btn.addEventListener("click", () => downloadReceipt().catch((err) => {
            console.error(err);
            showError("Could not create the receipt. Please take a screenshot instead.", false);
        }))
    );

    /* ---------------- My Booking: status lookup by reservation ID ---------------- */
    function statusInfo(r) {
        if (r.state === "CANCELLED") {
            return { label: "Cancelled", kind: "cancelled",
                     note: "This reservation was cancelled. Please contact the restaurant if you have questions." };
        }
        if (r.state === "COMPLETED") {
            return { label: "Completed", kind: "completed", note: "Thank you for dining with us!" };
        }
        if (r.payment_verified) {
            return { label: "Confirmed", kind: "confirmed",
                     note: "We received your GCash downpayment. Please pay the balance at the restaurant." };
        }
        return { label: "Checking payment", kind: "pending",
                 note: "You're booked. We're checking your GCash payment; this will show Confirmed once it's done." };
    }

    const lookupInput = $("lookup_id");
    const lookupError = $("lookupError");

    function openLookup(id = "") {
        lookupInput.value = id;
        lookupError.textContent = "";
        $("lookupResult").hidden = true;
        showModal("lookupModal");
        if (id) lookupReservation();
        else lookupInput.focus();
    }

    async function lookupReservation() {
        const id = lookupInput.value.trim().toUpperCase();
        lookupError.textContent = "";
        $("lookupResult").hidden = true;
        if (!/^RSV-[0-9A-F]{10}$/.test(id)) {
            lookupError.textContent = "Enter your reservation ID, e.g. RSV-1A2B3C4D5E.";
            return;
        }
        $("lookupBtn").disabled = true;
        try {
            const res = await fetch(`/api/reservations/${encodeURIComponent(id)}`);
            if (res.status === 404) {
                lookupError.textContent = "No reservation found with that ID.";
                return;
            }
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const r = await res.json();
            const status = statusInfo(r);
            const icons = { pending: "fa-hourglass-half", confirmed: "fa-circle-check",
                            completed: "fa-flag-checkered", cancelled: "fa-circle-xmark" };
            const icon = document.createElement("i");
            icon.className = "fa-solid " + (icons[status.kind] || "fa-circle-info");
            icon.setAttribute("aria-hidden", "true");
            $("lk_state").replaceChildren(icon, document.createTextNode(" " + status.label));
            $("lk_state").className = "bk-state bk-state--big bk-state--" + status.kind;
            $("lk_status_box").className = "bk-lookup-status bk-lookup-status--" + status.kind;
            $("lk_note").textContent = status.note;
            $("lk_token").textContent = r.reservation_token;
            $("lk_name").textContent = r.name;
            $("lk_date").textContent = niceDate(r.date);
            $("lk_time").textContent = `${toAMPM(r.start_time)} – ${toAMPM(r.end_time)}`;
            $("lk_guests").textContent = r.number_of_guests;
            $("lk_tables").textContent = tablesText(r);
            $("lk_total").textContent = peso(r.estimated_price);
            $("lk_paid").textContent = r.payment_verified
                ? `${peso(r.amount_paid)} received`
                : `${peso(r.downpayment)} (being checked)`;
            $("lk_balance").textContent = r.state === "CANCELLED" ? "—" : peso(r.balance);
            $("lookupResult").hidden = false;
        } catch (err) {
            console.error(err);
            lookupError.textContent = "Could not check right now. Please try again.";
        } finally {
            $("lookupBtn").disabled = false;
        }
    }

    $("lookupForm").addEventListener("submit", (e) => {
        e.preventDefault();
        lookupReservation();
    });
    document.querySelectorAll(".myBookingBtn").forEach((el) =>
        el.addEventListener("click", (e) => {
            e.preventDefault();
            openLookup();
        })
    );

    /* init */
    closeAllModals();
    setType("regular");

    // /?booking=RSV-XXXX (link on the receipt) opens the status lookup
    const bookingParam = new URLSearchParams(window.location.search).get("booking");
    if (bookingParam !== null) openLookup(bookingParam.trim());
})();
