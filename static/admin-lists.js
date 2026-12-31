// Admin Console: every list shows its first 5 rows, with a button that opens the rest.
// Lists with data-search also get a search box, which looks in the closed rows too.
// Loaded right after the lists, without defer, so the long lists are never seen first.
(() => {
    const LIMIT = 5;
    const STATE_KEY = "fittau-admin-list";
    const SEARCHED = "h3, h4, dd, .status-badge, .cert-pill"; // not the menus and forms inside a row

    // After a change inside a list the page reloads: that list returns as it was, once.
    let saved = null;
    try {
        saved = JSON.parse(sessionStorage.getItem(STATE_KEY));
        sessionStorage.removeItem(STATE_KEY);
    } catch {
        // Storage is blocked: the list just starts closed.
    }

    // Only letters and digits, with a space before every word: " jan 02 2027".
    const clean = (text) => ` ${text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim()}`;

    function makeSearch(list, name) {
        const form = document.createElement("form");
        form.className = "admin-search";
        form.setAttribute("role", "search");
        form.innerHTML = `
            <input type="search" autocomplete="off">
            <button class="button button-primary button-compact" type="submit">
                <svg class="search-btn-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                    <circle cx="11" cy="11" r="7"></circle><path d="m20 20-3.8-3.8"></path>
                </svg>
                <span>Search</span>
            </button>`;
        const input = form.querySelector("input");
        input.placeholder = list.dataset.search;
        input.setAttribute("aria-label", `Search: ${name}`);
        list.before(form);
        return { form, input };
    }

    document.querySelectorAll(".admin-list").forEach((list) => {
        const heading = list.parentElement.querySelector("h2, h3");
        const name = heading.textContent.trim();
        const id = clean(name);
        const rows = [...list.children].map((row) => ({
            row,
            text: clean([...row.querySelectorAll(SEARCHED)].map((part) => part.textContent).join(" ")),
        }));
        const search = list.dataset.search && rows.length > 1 ? makeSearch(list, name) : null;
        let open = false;

        const note = document.createElement("p");
        note.className = "empty-purchase-note";
        note.setAttribute("role", "status");
        const more = document.createElement("button");
        more.type = "button";
        more.className = "button button-secondary button-compact admin-more";
        list.after(note, more);

        function render() {
            // Every typed word must start a word of the row, so "02" finds Jan 02 and not 2027.
            const words = clean(search?.input.value ?? "").split(" ").filter(Boolean);
            const found = rows.filter(({ text }) => words.every((word) => text.includes(` ${word}`)));
            rows.forEach((item) => {
                const place = found.indexOf(item);
                item.row.hidden = place < 0 || (!open && place >= LIMIT);
            });
            note.textContent = found.length ? "" : `Nothing found for “${search.input.value.trim()}”.`;
            more.hidden = found.length <= LIMIT;
            more.textContent = open ? "Show less" : `Expand more (${found.length - LIMIT})`;
            more.setAttribute("aria-expanded", open);
            more.setAttribute("aria-label", `${more.textContent}: ${name}`);
        }

        more.addEventListener("click", () => {
            open = !open;
            render();
            if (!open && heading.getBoundingClientRect().top < 0) {
                heading.scrollIntoView({ block: "center" });
            }
        });
        search?.input.addEventListener("input", render);
        search?.form.addEventListener("submit", (event) => {
            event.preventDefault(); // The page's own list is searched, nothing is sent.
            event.stopPropagation();
            render();
            search.input.focus();
        });
        list.addEventListener("submit", () => {
            try {
                sessionStorage.setItem(STATE_KEY, JSON.stringify({ id, open, query: search?.input.value ?? "" }));
            } catch {
                // Storage is blocked: the list just starts closed.
            }
        });

        if (saved?.id === id) {
            open = saved.open;
            if (search) {
                search.input.value = saved.query;
            }
        }
        render();
    });
})();
