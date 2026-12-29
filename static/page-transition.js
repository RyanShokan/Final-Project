const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const transitionDelay = reducedMotion ? 0 : 220;
let navigationStarted = false;

function startTransition(destination) {
    if (navigationStarted) {
        return;
    }

    navigationStarted = true;
    document.body.classList.add("page-leaving");
    window.setTimeout(() => window.location.assign(destination), transitionDelay);
}

document.addEventListener("click", (event) => {
    if (navigationStarted) {
        event.preventDefault();
        return;
    }

    if (
        event.defaultPrevented
        || event.button !== 0
        || event.metaKey
        || event.ctrlKey
        || event.shiftKey
        || event.altKey
    ) {
        return;
    }

    const link = event.target.closest("a[href]");
    if (!link || link.hasAttribute("download") || (link.target && link.target !== "_self")) {
        return;
    }

    // getAttribute also works for links inside an SVG, where link.href is not a string.
    const destination = new URL(link.getAttribute("href"), window.location.href);
    if (
        destination.origin !== window.location.origin
        || destination.href === window.location.href
        || (destination.pathname === window.location.pathname && destination.hash)
    ) {
        return;
    }

    event.preventDefault();
    startTransition(destination.href);
});

document.addEventListener("submit", (event) => {
    if (event.defaultPrevented) {
        return;
    }
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) {
        return;
    }
    // A dialog form only closes its pop-up, so the page must not fade out.
    if (form.method === "dialog") {
        return;
    }
    if (form.dataset.transitionSubmit === "true") {
        delete form.dataset.transitionSubmit;
        return;
    }
    if (navigationStarted) {
        event.preventDefault();
        return;
    }
    if (form.target && form.target !== "_self") {
        return;
    }

    const destination = new URL(form.action, window.location.href);
    if (destination.origin !== window.location.origin) {
        return;
    }

    event.preventDefault();
    const submitter = event.submitter;
    navigationStarted = true;
    document.body.classList.add("page-leaving");
    window.setTimeout(() => {
        form.dataset.transitionSubmit = "true";
        if (submitter) {
            form.requestSubmit(submitter);
        } else {
            form.requestSubmit();
        }
    }, transitionDelay);
});

window.addEventListener("pageshow", () => {
    navigationStarted = false;
    document.body.classList.remove("page-leaving");
});
