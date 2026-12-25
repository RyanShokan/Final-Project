// Loaded in the <head> without defer, so a saved dark mode applies before the page is drawn.
// The choice lasts for the visit (sessionStorage); every new visit starts in light mode.
const THEME_KEY = "fittau-theme";

function readTheme() {
    try {
        return sessionStorage.getItem(THEME_KEY);
    } catch {
        return null;
    }
}

function applyTheme(isDark) {
    document.documentElement.classList.toggle("dark-mode", isDark);
    const toggle = document.querySelector(".theme-toggle");
    if (toggle) {
        toggle.title = isDark ? "Switch to light mode" : "Switch to dark mode";
        toggle.setAttribute("aria-label", toggle.title);
    }
}

applyTheme(readTheme() === "dark");

document.addEventListener("DOMContentLoaded", () => {
    applyTheme(readTheme() === "dark");
    document.querySelector(".theme-toggle")?.addEventListener("click", () => {
        const isDark = !document.documentElement.classList.contains("dark-mode");
        applyTheme(isDark);
        try {
            sessionStorage.setItem(THEME_KEY, isDark ? "dark" : "light");
        } catch {
            // Storage is blocked: dark mode still works until the page is left.
        }
    });
});

// Pages restored by the back button may hold an older choice.
window.addEventListener("pageshow", (event) => {
    if (event.persisted) {
        applyTheme(readTheme() === "dark");
    }
});
