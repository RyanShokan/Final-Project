// Click on "Get started" or any other sign-up link: a herd gallops over the page itself, carries its content away and
// pulls the sign-up form in on two reins. No separate scene: the site stays behind the horses.
// Loaded in the <head> without defer, so the sign-up page can take over without a blink.
(() => {
    if (window.top !== window) {
        return; // This is the sign-up page that the horses are pulling in (see loadNextPage).
    }
    const ARRIVE_KEY = "fittau-gallop-arrive";   // sessionStorage: how the real sign-up page should open
    const RUN_TIME = 3600;                       // milliseconds from the click to the finished form
    const LOAD_LIMIT = 1500;                     // slow network: skip the herd, just open the page
    const FOLDER = new URL("gallop/", document.currentScript.src).href;
    const BREEDS = ["anglo", "trak", "irish", "appa", "lusi"];
    const root = document.documentElement;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const store = (area, action, key, value) => {
        try {
            return window[area][`${action}Item`](key, value);
        } catch {
            return null; // Storage is blocked: the site works as before, without the herd.
        }
    };

    const COLORS = {
        day: { mist: [247, 240, 250], haze: "rgba(222,206,234,.40)", rein: "#5a3a2a", shadow: "rgba(70,40,100,.40)" },
        night: { mist: [128, 100, 160], haze: "rgba(70,44,100,.50)", rein: "#c8a87c", shadow: "rgba(16,6,30,.6)" },
    };
    const palette = () => COLORS[root.classList.contains("dark-mode") ? "night" : "day"];

    const style = document.createElement("style");
    style.textContent = `
        .gallop-layer { position: fixed; inset: 0; width: 100%; height: 100%; border: 0; }
        canvas.gallop-layer { z-index: 2147483001; }
        iframe.gallop-layer { z-index: 2147483000; pointer-events: none; visibility: hidden; }
        .gallop-settled body { animation: none !important; }
        .gallop-carried main { animation: gallop-carried .8s cubic-bezier(.2,.75,.25,1) both; }
        @keyframes gallop-carried { from { transform: translateX(-105vw); } }`;
    root.append(style);

    // ---- The real sign-up page: it is already in place, or (slow network) slides in after the herd ----
    const arrival = store("sessionStorage", "get", ARRIVE_KEY);
    if (arrival) {
        store("sessionStorage", "remove", ARRIVE_KEY);
        root.classList.add(arrival === "settled" ? "gallop-settled" : "gallop-carried");
        return;
    }

    if (reducedMotion) {
        return;
    }

    // ---- Pictures: every file holds 24 moments of one stride, 6 in a row ----
    let sheets = null;
    let running = false;
    function loadSheets() {
        const small = Math.min(screen.width, screen.height) < 600;
        sheets ??= Promise.all(BREEDS.map(async (breed) => {
            const answer = await fetch(`${FOLDER}${breed}${small ? "-s" : ""}.webp`);
            if (!answer.ok) {
                throw new Error(`Missing picture: ${breed}`);
            }
            return createImageBitmap(await answer.blob()); // Unpacked in the background, not during the run
        }));
        return sheets;
    }

    // Every link that opens the sign-up page, except on the sign-up page itself.
    const isSignUp = (path) => /\/register(\.html)?$/.test(path);
    function getStartedLink(target) {
        const link = target instanceof Element ? target.closest("a[href]") : null;
        return link instanceof HTMLAnchorElement && isSignUp(link.pathname) && !isSignUp(location.pathname) ? link : null;
    }

    const idle = window.requestIdleCallback ?? ((work) => window.setTimeout(work, 30));

    // The sign-up page waits, hidden, in a frame. The horses pull its form in, and only then the browser
    // opens the page itself, which looks exactly the same.
    let nextPage = null;
    function loadNextPage(address) {
        if (!nextPage) {
            nextPage = document.createElement("iframe");
            nextPage.className = "gallop-layer";
            nextPage.tabIndex = -1;
            nextPage.setAttribute("aria-hidden", "true");
            nextPage.addEventListener("load", () => { nextPage.dataset.loaded = "yes"; });
            nextPage.src = address;
            root.append(nextPage); // On <html>: the page's own fade on <body> must not fade it.
        }
        return nextPage;
    }
    function getForm() {
        try {
            const page = nextPage?.dataset.loaded ? nextPage.contentDocument : null;
            return page?.querySelector(".auth-panel") ?? page?.querySelector("main form")?.closest("section, main") ?? null;
        } catch {
            return null; // The server does not allow frames: the form slides in after the page change.
        }
    }

    // The scene is painted before the click, one small part at a time, so the herd starts without a pause.
    let scene = null;
    const sceneKey = () => [window.innerWidth, window.innerHeight, root.classList.contains("dark-mode")].join();
    function getScene(images) {
        if (scene?.key !== sceneKey()) {
            scene = { key: sceneKey(), steps: buildScene(images), ready: null };
        }
        return scene;
    }
    function advance(current) {
        const step = current.steps.next();
        if (step.done) {
            current.ready = step.value;
        }
        return step.done;
    }
    function warmUp(images) {
        const current = getScene(images);
        if (!running && !current.ready && !advance(current)) {
            idle(() => warmUp(images));
        }
    }
    function rewarm() { // Day / night was switched, or the window changed size
        if (sheets && !running) {
            sheets.then((images) => idle(() => warmUp(images)), () => {});
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const link = [...document.links].find(getStartedLink);
        if (!link) {
            return;
        }
        window.addEventListener("load", () => idle(() => {
            loadSheets().then(warmUp, () => { sheets = null; });
            loadNextPage(link.href);
        }));
    });

    new MutationObserver(rewarm).observe(root, { attributes: true, attributeFilter: ["class"] });
    let resizing = 0;
    window.addEventListener("resize", () => {
        window.clearTimeout(resizing);
        resizing = window.setTimeout(rewarm, 300);
    });

    // Capture on window: runs before page-transition.js, which would fade the page out.
    window.addEventListener("click", (event) => {
        const link = getStartedLink(event.target);
        if (running) {
            event.preventDefault();
            event.stopPropagation();
            return;
        }
        if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
        running = true;
        const late = new Promise((_, reject) => window.setTimeout(reject, LOAD_LIMIT));
        Promise.race([loadSheets(), late]).then(
            (images) => run(images, link.href),
            () => window.location.assign(link.href),
        );
    }, true);

    window.addEventListener("pageshow", (event) => {
        if (event.persisted && running) { // Back button
            running = false;
            window.location.reload(); // The content was carried away: draw the page again
        }
    });

    // ---- The herd ----
    const clamp = (v) => Math.min(1, Math.max(0, v));
    const ease = (v) => { v = clamp(v); return v * v * (3 - 2 * v); };

    function makeCanvas(w, h, draw) {
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(w);
        canvas.height = Math.ceil(h);
        draw(canvas.getContext("2d"), canvas.width, canvas.height);
        return canvas;
    }

    // Same numbers every time, so the herd is always arranged well.
    function seeded(seed) {
        return () => {
            seed = (seed * 16807) % 2147483647;
            return seed / 2147483647;
        };
    }

    function* buildScene(images) {
        const colors = palette();
        const night = colors === COLORS.night;
        const W = window.innerWidth;
        const H = window.innerHeight;
        const random = seeded(77);
        const portrait = H > W;
        const unit = portrait ? Math.min(W * 1.1, H * .56) : Math.min(W * .5, H * .95); // front row horse
        const horizon = H * .6; // where the hills of the site's meadow end

        // Rows from far to near. size: share of a front horse; deep: hoof line between the horizon (0) and the
        // bottom (1); gap: between two horses, in horse widths; from / to: seconds in which the row crosses.
        const rows = [
            { size: .17, deep: .10, count: 8, gap: 1.15, from: .0, to: 3.3, haze: true },
            { size: .25, deep: .22, count: 7, gap: 1.05, from: .08, to: 3.2, haze: true },
            { size: .38, deep: .40, count: 5, gap: .95, from: .16, to: 3.0, haze: false },
            { size: .60, deep: .66, count: 4, gap: .80, from: .30, to: 2.9, haze: false },
            { size: 1, deep: .95, count: 5, gap: .66, from: .50, to: 3.05, haze: false },
        ];

        const frameW = images[0].width / 6;
        const frameH = images[0].height / 4;
        const tint = (image, scale, color) => makeCanvas(image.width * scale, image.height * scale, (c, w, h) => {
            c.drawImage(image, 0, 0, w, h);
            c.globalCompositeOperation = "source-atop";
            c.fillStyle = color;
            c.fillRect(0, 0, w, h);
        });
        const nearSheets = [];
        const farSheets = [];
        for (const image of images) {
            nearSheets.push(night ? tint(image, 1, "rgba(52,28,84,.24)") : image);
            yield;
            farSheets.push(tint(image, .5, colors.haze));
            yield;
        }

        const order = [[0, 1, 2, 3, 4, 1, 0, 2], [2, 3, 0, 4, 1, 2, 0], [1, 0, 3, 2, 4], [4, 1, 0, 2], [0, 2, 1, 3, 2]];
        const horses = [];
        rows.forEach((row, r) => {
            const width = unit * row.size;
            const front = r === rows.length - 1;
            for (let i = 0; i < row.count; i += 1) {
                // The last two of the front row are a team: side by side, they pull the form.
                const team = front && i < 2;
                const place = front ? [0, .17, 1, 1.72, 2.4][i] : i * row.gap + (random() - .5) * .16;
                const length = front ? 2.4 : (row.count - 1) * row.gap;
                const speed = (W + width * (length + 1.1)) / (row.to - row.from);
                horses.push({
                    r, team,
                    sheet: (row.haze ? farSheets : nearSheets)[order[r][i]],
                    width: width * (team ? 1 : .95 + random() * .1),
                    x: -width * (length + 1 - place) - speed * row.from,
                    y: horizon + (H - horizon) * (row.deep + (team ? [.035, -.05][i] : (random() - .5) * .06 * (front ? .4 : 1))),
                    speed,
                    phase: random() * 24,
                    pace: 45 + random() * 4, // moments per second: about two strides
                    lastHoof: 0,
                });
            }
        });
        horses.sort((a, b) => a.r - b.r || a.y - b.y);

        yield;
        const [mr, mg, mb] = colors.mist;
        const puff = makeCanvas(128, 128, (c) => {
            const g = c.createRadialGradient(64, 64, 0, 64, 64, 64);
            g.addColorStop(0, `rgba(${mr},${mg},${mb},.55)`);
            g.addColorStop(.3, `rgba(${mr},${mg},${mb},.38)`);
            g.addColorStop(.65, `rgba(${mr},${mg},${mb},.11)`);
            g.addColorStop(1, `rgba(${mr},${mg},${mb},0)`);
            c.fillStyle = g;
            c.fillRect(0, 0, 128, 128);
        });
        const shadow = makeCanvas(128, 24, (c) => {
            c.scale(1, 24 / 128);
            const g = c.createRadialGradient(64, 64, 0, 64, 64, 64);
            g.addColorStop(0, colors.shadow);
            g.addColorStop(1, "rgba(70,40,100,0)");
            c.fillStyle = g;
            c.fillRect(0, 0, 128, 128);
        });

        return { W, H, colors, random, rows, horses, puff, shadow, frameW, frameH };
    }

    // What is on the page is swept along when the leading horse reaches it.
    function carryAway(leader) {
        const blocks = [];
        const collect = (element) => {
            const box = element.getBoundingClientRect();
            if (!box.width || box.bottom < 0 || box.top > window.innerHeight) {
                return;
            }
            const scenery = getComputedStyle(element, "::before").backgroundImage !== "none"; // stays behind the horses
            const hasText = [...element.childNodes].some((node) => node.nodeType === 3 && node.data.trim());
            if (element.children.length && !hasText && (scenery || box.width > window.innerWidth * .6)) {
                [...element.children].forEach(collect);
            } else {
                blocks.push({ element, box });
            }
        };
        document.querySelectorAll("main").forEach(collect);
        return blocks.map(({ element, box }, i) => {
            const nose = leader.x + leader.width * 1.15; // the wind comes a little before the horse
            const delay = Math.max(0, (box.left + box.width * .2 - nose) / leader.speed) * 1000 + (i % 4) * 35;
            const animation = element.animate([
                { transform: "none", opacity: 1 },
                { transform: `translate(${window.innerWidth * .12}px, -4px) rotate(.6deg)`, opacity: .75, offset: .35 },
                { transform: `translate(${window.innerWidth * .5}px, -14px) rotate(2deg)`, opacity: 0 },
            ], { delay, duration: 620, easing: "ease-in", fill: "both" });
            animation.pause();
            return animation;
        });
    }

    function run(images, destination) {
        const current = getScene(images);
        while (!current.ready) { // Clicked before the painting was finished: finish it now
            advance(current);
        }
        scene = null; // The horses move, so a scene is used once
        const { W, H, colors, random, rows, horses, puff, shadow, frameW, frameH } = current.ready;
        // The page's scroll bar steps aside for the one of the sign-up page. Measured before anything
        // moves: the moving content can cause a scroll bar that was not there, and the page would jump.
        const bar = window.innerWidth - root.clientWidth;
        root.style.overflow = "hidden";
        root.style.paddingRight = bar ? `${bar}px` : "";

        const canvas = document.createElement("canvas");
        canvas.className = "gallop-layer";
        canvas.setAttribute("aria-hidden", "true");
        root.append(canvas);
        const ctx = canvas.getContext("2d");
        function setSharpness(ratio) {
            canvas.width = Math.round(W * ratio);
            canvas.height = Math.round(H * ratio);
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        }
        let sharpness = Math.min(window.devicePixelRatio || 1, W * H > 1500000 ? 1 : 1.5);
        setSharpness(sharpness);

        const frame = loadNextPage(destination);
        const carried = carryAway(horses.filter((horse) => horse.r === rows.length - 1).reduce((a, b) => (a.x > b.x ? a : b)));
        const team = horses.filter((horse) => horse.team);
        let form = null;
        let dust = [];

        // The sign-up page appears behind the team, and the form follows on the reins.
        function pull(time) {
            if (!form) {
                const element = time < 1.1 ? getForm() : null;
                if (!element) {
                    return null;
                }
                const page = frame.contentDocument.documentElement;
                page.classList.toggle("dark-mode", root.classList.contains("dark-mode"));
                const box = element.getBoundingClientRect();
                form = { element, box, radius: parseFloat(frame.contentWindow.getComputedStyle(element).borderTopLeftRadius) || 0 };
                element.style.willChange = "transform";
            }
            const rear = Math.min(...team.map((horse) => horse.x)) + team[0].speed * time;
            const wish = rear - unitGap - form.box.right;       // where the reins want the form
            const soft = W * .07;                               // it glides to a stop, no bump
            const shift = Math.min(0, -soft * Math.log1p(Math.exp(-wish / soft)));
            const rest = ease((time - 2.75) / .55);
            form.shift = shift * (1 - rest);
            form.free = clamp((wish + soft * .2) / (W * .22));  // the reins let go
            if (form.shift > -.3) {
                form.element.style.willChange = "";
            }
            form.element.style.transform = form.shift > -.3 ? "none" : `translate3d(${form.shift}px,0,0)`;
            const edge = rear + team[0].width * .9;
            const reveal = edge > W * 1.45 ? "none"
                : `linear-gradient(90deg, #000 ${edge - W * .45}px, transparent ${edge}px)`;
            frame.style.maskImage = reveal;
            frame.style.webkitMaskImage = reveal;
            frame.style.visibility = edge > 0 ? "visible" : "hidden";
            return form;
        }
        const unitGap = team[0].width * .12;

        function drawReins(time) {
            if (!form || form.free >= 1) {
                return;
            }
            const right = form.box.right + form.shift;
            const top = Math.max(form.box.top, H * .12);
            const bottom = Math.min(form.box.bottom, H * .97);
            team.forEach((horse, i) => {
                const h = horse.width * frameH / frameW;
                const x = horse.x + horse.speed * time;
                const fromX = x + horse.width * .62;
                const fromY = horse.y - h * .53;
                const toY = top + (bottom - top) * [.72, .42][i];
                const toX = right + (x + horse.width * .1 - right) * ease(form.free);
                const sway = Math.sin(time * 13 + i) * H * .006 + H * (.01 + .06 * form.free);
                ctx.globalAlpha = 1 - ease(form.free);
                ctx.strokeStyle = colors.rein;
                ctx.lineWidth = Math.max(2, horse.width * .0065);
                ctx.lineCap = "round";
                ctx.beginPath();
                ctx.moveTo(toX, toY);
                ctx.quadraticCurveTo((toX + fromX) / 2, (toY + fromY) / 2 + sway, fromX, fromY);
                ctx.stroke();
                ctx.strokeStyle = "#D4AF37";
                ctx.lineWidth = Math.max(2, horse.width * .006);
                ctx.beginPath();
                ctx.arc(toX, toY, horse.width * .014, 0, Math.PI * 2);
                ctx.stroke();
            });
        }

        // Rows behind the front one run behind the form.
        function hideBehindForm() {
            if (!form) {
                return;
            }
            const { left, top, width, height } = form.box;
            ctx.globalAlpha = 1;
            ctx.globalCompositeOperation = "destination-out";
            ctx.beginPath();
            ctx.roundRect(left + form.shift, top, width, height, form.radius);
            ctx.fill();
            ctx.globalCompositeOperation = "source-over";
        }
        const seconds = RUN_TIME / 1000;

        function draw(time) { // seconds since the click
            ctx.globalAlpha = 1;
            ctx.clearRect(0, 0, W, H);
            pull(time);
            carried.forEach((animation) => { animation.currentTime = time * 1000; });

            let row = 0;
            const drawDust = (r) => dust.forEach((d) => {
                if (d.r !== r) {
                    return;
                }
                const age = (time - d.born) / d.life;
                if (age < 0 || age > 1) {
                    return;
                }
                const size = d.size * (.35 + 1.1 * Math.sqrt(age));
                ctx.globalAlpha = d.alpha * Math.sin(Math.PI * Math.min(1, age * 1.15 + .12)) ** 1.2 || 0;
                ctx.drawImage(puff, d.x + d.vx * age - size / 2, d.y - d.rise * age - size / 2, size, size * .6);
            });
            horses.forEach((horse) => {
                while (row < horse.r) {
                    drawDust(row);
                    row += 1;
                    if (row === rows.length - 1) {
                        hideBehindForm();
                        drawReins(time);
                    }
                }
                const x = horse.x + horse.speed * time;
                const w = horse.width;
                if (x > W + w * .2 || x < -w * 1.1) {
                    return;
                }
                const h = w * frameH / frameW;
                const moment = Math.floor(horse.phase + time * horse.pace) % 24;
                const sheet = horse.sheet;
                const cw = sheet.width / 6;
                const ch = sheet.height / 4;
                ctx.globalAlpha = horse.r ? 1 : .92;
                ctx.drawImage(shadow, x + w * .1, horse.y - w * .035, w * .84, w * .075);
                ctx.drawImage(sheet, moment % 6 * cw, Math.floor(moment / 6) * ch, cw, ch, x, horse.y - h * .967, w, h);
                if (time - horse.lastHoof > .03) { // Hooves throw up soft dust
                    horse.lastHoof = time;
                    dust.push({
                        r: horse.r, x: x + w * (.12 + random() * .5), y: horse.y - w * .02,
                        vx: -w * (.05 + random() * .25), rise: w * (.03 + random() * .12),
                        size: w * (.26 + random() * .3), alpha: .3 + random() * .25, born: time, life: .7 + random() * .6,
                    });
                }
            });
            while (row < rows.length) {
                drawDust(row);
                row += 1;
            }
            dust = dust.filter((d) => time - d.born < d.life);

        }

        let done = false;
        function leave() {
            if (done) {
                return;
            }
            done = true;
            window.removeEventListener("keydown", skip, true);
            store("sessionStorage", "set", ARRIVE_KEY, form ? "settled" : "carried");
            if (form) { // Skipped or finished: the form is in its place when the page changes
                form.element.style.transform = "none";
                frame.style.maskImage = "none";
                frame.style.webkitMaskImage = "none";
                frame.style.visibility = "visible";
            }
            window.location.assign(destination);
        }
        function skip(event) {
            if (event.type === "keydown" && event.key !== "Escape") {
                return;
            }
            leave();
        }
        canvas.addEventListener("pointerdown", skip);
        window.addEventListener("keydown", skip, true);

        draw(0);
        let start = null;
        let last = 0;
        let frames = 0;
        let since = 0;
        let time = 0;
        function tick(now) {
            if (done) {
                return;
            }
            start ??= now;
            const step = Math.min(.05, (now - (last || now)) / 1000); // A busy moment never makes the herd jump.
            last = now;
            time += step;
            frames += 1;
            if (frames % 10 === 0) { // A slow computer: a softer picture keeps the movement smooth
                if (since && now - since > 10 * 22 && sharpness > .5) {
                    sharpness = Math.max(.5, sharpness * .72);
                    setSharpness(sharpness);
                }
                since = now;
            }
            draw(Math.min(time, seconds));
            if (time >= seconds || now - start > RUN_TIME * 2) {
                leave();
            } else {
                requestAnimationFrame(tick);
            }
        }
        requestAnimationFrame(tick);
    }
})();
