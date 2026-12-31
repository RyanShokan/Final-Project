// The home page, once each time the website is opened: the site lies in a light mist, one white horse canters across it, the mist
// clears behind the horse, and it turns into the crest. About 1.7 seconds.
// Loaded in the <head> of the home page, without defer, so the mist is there from the first moment.
(() => {
    const SEEN_KEY = "fittau-intro-seen"; // sessionStorage: a new tab or window plays it again, a reload does not
    const LOAD_LIMIT = 1500;              // slow network: the mist clears without waiting any longer
    const RUN = 1080;                     // milliseconds from the left edge to the crest
    const STRIDE = 540;                   // milliseconds for one stride (24 moments, 6 x 4 in the picture)
    const HORSE = new URL("images/intro-horse.webp", document.currentScript.src).href;
    const root = document.documentElement;

    const store = (action, value) => {
        try {
            return sessionStorage[`${action}Item`](SEEN_KEY, value);
        } catch {
            return "blocked"; // Without storage it would play on every page load, so it does not play at all.
        }
    };

    // For presenting: open /?intro=replay to see it again.
    const replay = new URLSearchParams(location.search).get("intro") === "replay";
    if ((store("get") !== null && !replay) || matchMedia("(prefers-reduced-motion: reduce)").matches) {
        return;
    }

    const make = (className, parent) => {
        const element = document.createElement("div");
        element.className = className;
        parent.append(element);
        return element;
    };

    const layer = document.createElement("div");
    layer.className = "intro-layer";
    layer.setAttribute("aria-hidden", "true");
    const style = document.createElement("style");
    style.textContent = `
        .intro-layer { --mist: 240,230,246; --glow: 255,250,255; position: fixed; inset: 0; z-index: 2147482000; overflow: hidden; pointer-events: none; }
        .dark-mode .intro-layer { --mist: 72,45,102; --glow: 214,190,240; }
        .dark-mode .intro-veil { --glow: 104,74,138; }
        .intro-layer div, .intro-layer img { position: absolute; }
        .intro-veil { inset: 0 auto 0 0; width: 260%; transform: translateX(-31%);
            background:
                radial-gradient(ellipse 16% 34% at 24% 22%, rgba(var(--glow),.55), transparent),
                radial-gradient(ellipse 18% 30% at 27% 74%, rgba(var(--glow),.5), transparent),
                radial-gradient(ellipse 22% 40% at 52% 45%, rgba(var(--glow),.35), transparent),
                linear-gradient(90deg, rgba(var(--mist),0) 0%, rgba(var(--mist),.12) 6%, rgba(var(--mist),.5) 15%, rgba(var(--mist),.85) 23%, rgba(var(--mist),.95) 31%); }
        .intro-horse, .intro-puff, .intro-glow { top: 0; left: 0; opacity: 0; }
        .intro-frame { inset: 0; overflow: hidden; }
        .intro-rows { top: 0; left: 0; width: 100%; height: 400%; }
        .intro-rows img { top: 0; left: 0; width: 600%; max-width: none; height: 100%; }
        .intro-puff, .intro-glow { border-radius: 50%; background: radial-gradient(closest-side, rgba(var(--glow),.9), rgba(var(--glow),.35) 45%, rgba(var(--glow),0)); }
        .intro-shine { overflow: hidden; }
        .intro-shine div { inset: -10% 0; background: linear-gradient(105deg, transparent 38%, rgba(255,236,190,.7) 50%, transparent 62%); transform: translateX(-100%); }`;
    layer.append(style);
    const veil = make("intro-veil", layer);
    root.append(layer); // On <html>, above the page: the page itself is not changed.

    const picture = new Image();
    picture.alt = "";
    picture.src = HORSE;

    const animations = [];
    let over = false;
    let started = false;
    function end() {
        if (over) {
            return;
        }
        over = true;
        if (started) { // Skipped before the horse came: it can still play next time.
            store("set", "1");
        }
        STOPPERS.forEach((name) => window.removeEventListener(name, skip, true));
        animations.forEach((animation) => animation.cancel()); // Everything returns to the page's own style.
        layer.remove();
    }
    // Any touch, key or scroll: the page is ready at once.
    function skip() {
        animations.filter((animation) => !layer.contains(animation.effect.target)).forEach((animation) => animation.finish());
        layer.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, fill: "forwards" }).finished.then(end, end);
    }
    const STOPPERS = ["pointerdown", "keydown", "wheel", "touchstart"];
    STOPPERS.forEach((name) => window.addEventListener(name, skip, { capture: true, passive: true }));

    // Only transform and opacity move, so the browser keeps it smooth while the page is still loading things.
    function move(element, frames, delay, duration, easing = "ease-out", more = {}) {
        const animation = element.animate(frames, { delay, duration, easing, fill: "both", ...more });
        animations.push(animation);
        return animation;
    }

    function play(hasHorse) {
        if (over) {
            return;
        }
        started = true;
        const W = window.innerWidth;
        const H = window.innerHeight;
        const crest = document.querySelector(".hero-art");
        const box = crest?.getBoundingClientRect(); // Measured before anything moves
        const logo = crest?.querySelector("img");
        const spot = logo?.getBoundingClientRect();
        // On a phone the crest is lower than the screen: there the horse simply runs through.
        const home = box && box.width && box.top + box.height / 2 < H * .85
            ? { x: box.left + box.width / 2, y: box.top + box.height * .45 } : null;

        move(veil, [{ transform: "translateX(-31%)" }, { transform: `translateX(${W}px)` }], 60, 1450, "cubic-bezier(.4,.15,.6,1)");
        const texts = document.querySelectorAll(".hero-copy > *");
        texts.forEach((text, i) => {
            move(text, [{ opacity: 0, translate: "-18px 0" }, { opacity: 1, translate: "0 0" }], 260 + i * 80, 560, "cubic-bezier(.2,.7,.3,1)");
        });
        if (crest) {
            move(crest, [{ opacity: 0, scale: .93 }, { opacity: 1, scale: 1 }], hasHorse && home ? RUN - 170 : 500, 520, "cubic-bezier(.2,.7,.3,1)");
        }

        if (hasHorse) {
            const w = Math.min(W * .62, H * .5, 430);
            const h = w * .6;
            const ground = home ? Math.min(H * .74, home.y + box.height * .62) : H * .7;
            const top = ground - h * .967;
            const from = -w * 1.02;
            const to = home ? home.x - w * .56 : W * 1.02;
            const time = home ? RUN : RUN * 1.05;

            // Mist thrown up by the hooves
            for (let i = 0; i < 9; i += 1) {
                const at = (i + .6) / 9.6;
                const size = w * (.34 + (i * 7 % 5) * .06);
                const x = from + (to - from) * at + w * (.2 + (i * 3 % 4) * .1) - size / 2;
                const y = ground - size * .5;
                const puff = make("intro-puff", layer);
                puff.style.cssText = `width:${size}px;height:${size}px`;
                move(puff, [
                    { opacity: 0, transform: `translate(${x}px,${y}px) scale(.3,.2)` },
                    { opacity: .6, transform: `translate(${x - w * .06}px,${y - size * .08}px) scale(.8,.45)`, offset: .3 },
                    { opacity: 0, transform: `translate(${x - w * .16}px,${y - size * .22}px) scale(1.5,.8)` },
                ], time * at, 620);
            }

            const glow = home && make("intro-glow", layer);
            const horse = make("intro-horse", layer);
            horse.style.cssText = `width:${w}px;height:${h}px`;
            const rows = make("intro-rows", make("intro-frame", horse));
            rows.append(picture);
            move(rows, [{ transform: "none" }, { transform: "translateY(-100%)" }], 0, STRIDE, "steps(4)", { iterations: Infinity });
            move(picture, [{ transform: "none" }, { transform: "translateX(-100%)" }], 0, STRIDE / 4, "steps(6)", { iterations: Infinity });

            const place = (x, y, size = 1) => `translate(${x}px,${y}px) scale(${size})`;
            if (home) { // The last strides rise into the light of the crest.
                const along = (t) => from + (to - from) * t;
                const up = home.y - h * .5;
                move(horse, [
                    { opacity: .92, transform: place(from, top) },
                    { opacity: .92, transform: place(along(.7), top), offset: .66 },
                    { opacity: .85, transform: place(along(.87), top + (up - top) * .35, .95), offset: .82 },
                    { opacity: 0, transform: place(to, up, .72) },
                ], 0, time, "linear");
                const size = box.width * 1.25;
                glow.style.cssText = `width:${size}px;height:${size}px`;
                const middle = `translate(${home.x - size / 2}px,${home.y - size / 2}px)`;
                move(glow, [
                    { opacity: 0, transform: `${middle} scale(.4)` },
                    { opacity: .8, transform: `${middle} scale(.8)`, offset: .4 },
                    { opacity: 0, transform: `${middle} scale(1.1)` },
                ], time * .74, 760);
            } else {
                move(horse, [{ opacity: .92, transform: place(from, top) }, { opacity: .92, transform: place(to, top) }], 0, time, "linear");
            }
        }

        // One thread of gold light over the crest, only inside its shape
        if (home && logo) {
            const night = /url\("([^"]+)"\)/.exec(getComputedStyle(logo).content);
            const shine = make("intro-shine", layer);
            const mask = `url("${night ? night[1] : logo.currentSrc}") center / 100% 100% no-repeat`;
            shine.style.cssText = `left:${spot.left}px;top:${spot.top}px;width:${spot.width}px;height:${spot.height}px;-webkit-mask:${mask};mask:${mask}`;
            move(make("", shine), [{ transform: "translateX(-60%)" }, { transform: "translateX(60%)" }], RUN + 60, 560, "ease-in-out");
        }

        // Leave when the last movement that has an end is over.
        const last = Math.max(...animations.map((animation) => animation.effect.getComputedTiming().endTime).filter(Number.isFinite));
        window.setTimeout(end, last + 40);
    }

    const visible = () => new Promise((done) => {
        const check = () => {
            if (!document.hidden) {
                document.removeEventListener("visibilitychange", check);
                done();
            }
        };
        document.addEventListener("visibilitychange", check);
        check();
    });
    const loaded = new Promise((done) => window.addEventListener("load", done, { once: true }));
    const drawn = new Promise((done) => document.addEventListener("DOMContentLoaded", done, { once: true }));
    let horseReady = false;
    const horse = picture.decode().then(() => { horseReady = true; }, () => {});
    const late = new Promise((done) => window.setTimeout(done, LOAD_LIMIT));
    // Opened in a background tab: it waits until the tab is seen.
    Promise.race([Promise.all([loaded, horse]), late]).then(() => drawn).then(visible).then(() => {
        requestAnimationFrame(() => play(horseReady));
    });
})();
