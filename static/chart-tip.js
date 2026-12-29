// Shows a detail box for the part of a report chart under the mouse and moves it with the mouse.
const TIP_GAP = 18;
const TIP_MARGIN = 8;

function placeTip(tip, x, y) {
    const { offsetWidth: width, offsetHeight: height } = tip;
    // Flip to the other side of the mouse when there is no room.
    const left = x + TIP_GAP + width + TIP_MARGIN > window.innerWidth ? x - TIP_GAP - width : x + TIP_GAP;
    const top = y + TIP_GAP + height + TIP_MARGIN > window.innerHeight ? y - TIP_GAP - height : y + TIP_GAP;
    tip.style.left = `${Math.max(TIP_MARGIN, left)}px`;
    tip.style.top = `${Math.max(TIP_MARGIN, top)}px`;
}

document.querySelectorAll("[data-tip]").forEach((link) => {
    const tip = document.getElementById(link.dataset.tip);
    const hide = () => {
        tip.hidden = true;
    };

    // A tap on a touch screen opens the report directly, so the box is only for a mouse or pen.
    link.addEventListener("pointermove", (event) => {
        if (event.pointerType === "touch") {
            return;
        }
        tip.hidden = false;
        placeTip(tip, event.clientX, event.clientY);
    });
    link.addEventListener("pointerleave", hide);

    // Keyboard users get the same box in the middle of the focused part.
    link.addEventListener("focus", () => {
        if (!link.matches(":focus-visible")) {
            return;
        }
        const box = link.getBoundingClientRect();
        tip.hidden = false;
        placeTip(tip, box.left + box.width / 2, box.top + box.height / 2);
    });
    link.addEventListener("blur", hide);

    // "capture" also catches scrolling inside a chart.
    window.addEventListener("scroll", hide, { passive: true, capture: true });
    window.addEventListener("pageshow", hide);
});
