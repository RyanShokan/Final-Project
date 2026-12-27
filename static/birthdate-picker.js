/* Turns the native birthdate input into a DD/MM/YYYY field you can type in, with a
   calendar beside it. The form still submits YYYY-MM-DD, and without JavaScript the
   browser's own date input keeps working. */
(() => {
    const input = document.getElementById("birthdate");
    if (!input) {
        return;
    }

    const FIRST_YEAR = 1900;
    const MONTHS = ["January", "February", "March", "April", "May", "June", "July",
        "August", "September", "October", "November", "December"];
    const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const pad = (number) => String(number).padStart(2, "0");
    const toDisplay = (day) => `${pad(day.getDate())}/${pad(day.getMonth() + 1)}/${day.getFullYear()}`;
    const toIso = (day) => `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;

    /* The visible field */
    const submitted = document.createElement("input");
    submitted.type = "hidden";
    submitted.name = input.name;
    input.removeAttribute("name");
    const initialValue = input.value;
    input.type = "text";
    input.value = initialValue;
    input.inputMode = "numeric";
    input.placeholder = "DD/MM/YYYY";
    input.maxLength = 10;

    const wrap = document.createElement("div");
    wrap.className = "date-input-wrap";
    input.before(wrap);
    wrap.innerHTML = `
        <button class="date-toggle" type="button" aria-label="Open calendar" aria-haspopup="dialog" aria-expanded="false">
            <svg viewBox="0 0 24 24" aria-hidden="true">
                <rect x="3.5" y="5" width="17" height="15.5" rx="3"></rect>
                <path d="M3.5 10h17M8 2.8v4M16 2.8v4"></path>
            </svg>
        </button>
        <div class="date-popup" role="dialog" aria-label="Choose your birthdate" hidden>
            <div class="date-popup-header">
                <button class="date-step" type="button" data-step="-1" aria-label="Previous month">&#8249;</button>
                <select aria-label="Month"></select>
                <select aria-label="Year"></select>
                <button class="date-step" type="button" data-step="1" aria-label="Next month">&#8250;</button>
            </div>
            <div class="date-weekdays" aria-hidden="true"></div>
            <div class="date-days"></div>
        </div>`;
    wrap.prepend(input);

    const hint = document.createElement("span");
    hint.className = "field-hint date-error";
    hint.id = "birthdate-error";
    hint.setAttribute("role", "status");
    wrap.before(hint);
    wrap.after(submitted);
    input.setAttribute("aria-describedby", hint.id);

    const toggle = wrap.querySelector(".date-toggle");
    const popup = wrap.querySelector(".date-popup");
    const [monthSelect, yearSelect] = popup.querySelectorAll("select");
    const [previous, next] = popup.querySelectorAll(".date-step");
    const daysGrid = popup.querySelector(".date-days");

    MONTHS.forEach((name, index) => monthSelect.add(new Option(name, index)));
    for (let year = today.getFullYear(); year >= FIRST_YEAR; year -= 1) {
        yearSelect.add(new Option(year, year));
    }
    popup.querySelector(".date-weekdays").innerHTML = WEEKDAYS.map((name) => `<span>${name}</span>`).join("");

    /* Typing */
    function formatTyped(value) {
        const text = value
            .replace(/^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$/, "$3/$2/$1")
            .replace(/^(\d)\D+/, "0$1/")
            .replace(/^(\d\d)\D+(\d)\D+/, "$1/0$2/");
        let digits = text.replace(/\D/g, "");
        if (/^[4-9]/.test(digits)) {
            digits = `0${digits}`;
        }
        if (/^\d\d[2-9]/.test(digits)) {
            digits = `${digits.slice(0, 2)}0${digits.slice(2)}`;
        }
        digits = digits.slice(0, 8);
        if (digits.length < 2) {
            return digits;
        }
        if (digits.length < 4) {
            return `${digits.slice(0, 2)}/${digits.slice(2)}`;
        }
        return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(4)}`;
    }

    function readDate() {
        const match = /^(\d\d)\/(\d\d)\/(\d{4})$/.exec(input.value);
        if (!match) {
            return { error: "Use DD/MM/YYYY" };
        }
        const [day, month, year] = match.slice(1).map(Number);
        const parsed = new Date(year, month - 1, day);
        if (year < FIRST_YEAR || parsed.getMonth() !== month - 1 || parsed.getDate() !== day) {
            return { error: "Not a valid date" };
        }
        return parsed > today ? { error: "Date is in the future" } : { date: parsed };
    }

    function sync(showError) {
        const result = input.value ? readDate() : {};
        submitted.value = result.date ? toIso(result.date) : "";
        input.setCustomValidity(result.error || "");
        if (showError || !result.error) {
            hint.textContent = result.error || "";
            input.setAttribute("aria-invalid", String(Boolean(result.error)));
        }
        return result.date;
    }

    input.addEventListener("input", (event) => {
        const deleting = (event.inputType || "").startsWith("delete");
        const atEnd = input.selectionStart === input.value.length;
        if (!deleting && (atEnd || /^\d{4}-/.test(input.value))) {
            input.value = formatTyped(input.value);
        }
        sync(false);
        if (!popup.hidden) {
            showSelected();
        }
    });
    input.addEventListener("paste", (event) => {
        /* Handled here because maxlength could cut a longer paste short. */
        event.preventDefault();
        input.value = formatTyped(event.clipboardData.getData("text").trim());
        sync(true);
    });
    input.addEventListener("blur", () => {
        if (input.value) {
            input.value = formatTyped(input.value);
        }
        sync(true);
    });
    input.addEventListener("keydown", (event) => {
        if (event.key === "ArrowDown") {
            event.preventDefault();
            openPopup();
        }
    });

    /* Calendar */
    let focusDay = new Date(2000, 0, 1);

    function render() {
        const year = focusDay.getFullYear();
        const month = focusDay.getMonth();
        const selected = submitted.value;
        monthSelect.value = month;
        yearSelect.value = year;
        [...monthSelect.options].forEach((option, index) => {
            option.disabled = new Date(year, index, 1) > today;
        });
        previous.disabled = year === FIRST_YEAR && month === 0;
        next.disabled = new Date(year, month + 1, 1) > today;

        daysGrid.replaceChildren();
        const count = new Date(year, month + 1, 0).getDate();
        for (let number = 1; number <= count; number += 1) {
            const day = new Date(year, month, number);
            const button = document.createElement("button");
            button.type = "button";
            button.className = "date-day";
            button.textContent = number;
            button.dataset.day = number;
            button.disabled = day > today;
            button.tabIndex = number === focusDay.getDate() ? 0 : -1;
            button.setAttribute("aria-label", `${number} ${MONTHS[month]} ${year}`);
            button.setAttribute("aria-pressed", String(toIso(day) === selected));
            button.classList.toggle("is-today", day.getTime() === today.getTime());
            if (number === 1) {
                button.style.gridColumnStart = day.getDay() + 1;
            }
            daysGrid.append(button);
        }
    }

    function moveTo(day) {
        const first = new Date(FIRST_YEAR, 0, 1);
        focusDay = day > today ? today : day < first ? first : day;
        render();
    }

    /* Keeps the day when it exists in the new month, otherwise uses the month's last day. */
    function moveToMonth(year, month) {
        const lastDay = new Date(year, month + 1, 0).getDate();
        moveTo(new Date(year, month, Math.min(focusDay.getDate(), lastDay)));
    }

    function showSelected() {
        moveTo(sync(false) || focusDay);
    }

    function focusCurrentDay() {
        daysGrid.querySelector('[tabindex="0"]').focus();
    }

    function openPopup() {
        showSelected();
        popup.hidden = false;
        toggle.setAttribute("aria-expanded", "true");
        focusCurrentDay();
    }

    function closePopup() {
        popup.hidden = true;
        toggle.setAttribute("aria-expanded", "false");
    }

    toggle.addEventListener("click", () => (popup.hidden ? openPopup() : closePopup()));
    monthSelect.addEventListener("change", () => moveToMonth(focusDay.getFullYear(), Number(monthSelect.value)));
    yearSelect.addEventListener("change", () => moveToMonth(Number(yearSelect.value), focusDay.getMonth()));
    [previous, next].forEach((button) => button.addEventListener("click", () => {
        moveToMonth(focusDay.getFullYear(), focusDay.getMonth() + Number(button.dataset.step));
    }));
    daysGrid.addEventListener("click", (event) => {
        const button = event.target.closest(".date-day");
        if (button) {
            input.value = toDisplay(new Date(focusDay.getFullYear(), focusDay.getMonth(), Number(button.dataset.day)));
            sync(true);
            closePopup();
            toggle.focus();
        }
    });
    daysGrid.addEventListener("keydown", (event) => {
        const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
        if (step) {
            event.preventDefault();
            moveTo(new Date(focusDay.getFullYear(), focusDay.getMonth(), focusDay.getDate() + step));
            focusCurrentDay();
        }
    });
    wrap.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !popup.hidden) {
            closePopup();
            toggle.focus();
        }
    });
    wrap.addEventListener("focusout", (event) => {
        if (event.relatedTarget && !wrap.contains(event.relatedTarget)) {
            closePopup();
        }
    });
    document.addEventListener("pointerdown", (event) => {
        if (!wrap.contains(event.target)) {
            closePopup();
        }
    });

    /* Browsers can put an earlier value back when you return to the page. */
    window.addEventListener("pageshow", () => {
        input.value = input.value && formatTyped(input.value);
        sync(false);
    });
})();
