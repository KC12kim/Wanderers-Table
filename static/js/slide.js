document.addEventListener("DOMContentLoaded", () => {

    const header = document.querySelector('.site-header');
    const nav = document.querySelector('.nav');
    const links = document.querySelectorAll('.nav a');

    if (!nav) return;

    // ---------- Sliding underline (desktop) ----------
    const underline = document.createElement('div');
    underline.classList.add('nav-underline');
    nav.appendChild(underline);

    let activeLink = document.querySelector('.nav a.active') || links[0];

    function moveUnderline(link) {
        if (!link) return;
        underline.style.width = `${link.offsetWidth}px`;
        underline.style.left = `${link.offsetLeft}px`;
    }

    moveUnderline(activeLink);
    window.addEventListener('resize', () => moveUnderline(activeLink));
    if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(() => moveUnderline(activeLink));
    }

    links.forEach(link => {
        link.addEventListener('mouseenter', () => moveUnderline(link));
        link.addEventListener('mouseleave', () => moveUnderline(activeLink));
    });

    // ---------- Hamburger menu (768px and below) ----------
    const toggle = header && header.querySelector('.nav-toggle');
    if (!toggle) return;
    const icon = toggle.querySelector('i');
    const mobile = window.matchMedia('(max-width: 768px)');

    function setOpen(open) {
        header.classList.toggle('is-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        toggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
        if (icon) {
            icon.classList.toggle('fa-bars', !open);
            icon.classList.toggle('fa-xmark', open);
        }
    }

    toggle.addEventListener('click', (e) => {
        e.stopPropagation();
        setOpen(!header.classList.contains('is-open'));
    });

    links.forEach(link => link.addEventListener('click', () => setOpen(false)));

    document.addEventListener('click', (e) => {
        if (header.classList.contains('is-open') && !header.contains(e.target)) setOpen(false);
    });

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && header.classList.contains('is-open')) {
            setOpen(false);
            toggle.focus();
        }
    });

    mobile.addEventListener('change', (e) => {
        if (!e.matches) {
            setOpen(false);
            moveUnderline(activeLink);
        }
    });

});
