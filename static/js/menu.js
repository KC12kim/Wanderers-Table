// Menu page: highlight the category tab for the section on screen,
// and keep that tab visible in the scrolling tab bar on phones.
(function () {
    const tabs = Array.from(document.querySelectorAll(".m-tab"));
    if (!tabs.length) return;

    const sections = tabs
        .map((tab) => document.getElementById(tab.dataset.target))
        .filter(Boolean);

    function setActive(id) {
        tabs.forEach((tab) => {
            const on = tab.dataset.target === id;
            tab.classList.toggle("is-active", on);
            if (on) {
                tab.setAttribute("aria-current", "true");
                const bar = tab.parentElement;
                if (bar.scrollWidth > bar.clientWidth) {
                    bar.scrollTo({ left: tab.offsetLeft - 16, behavior: "smooth" });
                }
            } else {
                tab.removeAttribute("aria-current");
            }
        });
    }

    function update() {
        // The section whose top has passed the line just under the tab bar.
        const bar = document.querySelector(".m-tabs");
        const line = bar ? bar.getBoundingClientRect().bottom + 24 : 180;
        let current = sections[0];
        sections.forEach((section) => {
            if (section.getBoundingClientRect().top <= line) current = section;
        });
        // At the very bottom, the last section wins even if it is short.
        if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) {
            const last = sections[sections.length - 1];
            if (last.getBoundingClientRect().top < window.innerHeight) current = last;
        }
        if (current && !tabs.some((t) => t.classList.contains("is-active") && t.dataset.target === current.id)) {
            setActive(current.id);
        }
    }

    let ticking = false;
    window.addEventListener("scroll", () => {
        if (ticking) return;
        ticking = true;
        requestAnimationFrame(() => {
            update();
            ticking = false;
        });
    }, { passive: true });

    tabs.forEach((tab) => tab.addEventListener("click", () => setActive(tab.dataset.target)));

    // Arriving from a link like /menu#cat-desserts: jump to that section once
    // the page has laid out, so late-loading images don't push it off target.
    const target = location.hash && document.getElementById(location.hash.slice(1));
    if (target) {
        setActive(target.id);
        window.addEventListener("load", () => target.scrollIntoView({ block: "start" }));
    } else {
        update();
    }
})();
