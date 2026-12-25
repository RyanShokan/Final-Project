const accountMenu = document.querySelector(".account-menu");

document.addEventListener("click", (event) => {
    if (!accountMenu.contains(event.target)) {
        accountMenu.open = false;
    }
});

document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && accountMenu.open) {
        accountMenu.open = false;
        accountMenu.querySelector("summary").focus();
    }
});

window.addEventListener("pageshow", () => {
    accountMenu.open = false;
});
