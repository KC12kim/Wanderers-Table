document.addEventListener("DOMContentLoaded", () => {

    const nav = document.querySelector('.nav');
    const links = document.querySelectorAll('.nav a');

    if (!nav) return;

    // Create underline div
    const underline = document.createElement('div');
    underline.classList.add('nav-underline');
    nav.appendChild(underline);

    function moveUnderline(link) {
        underline.style.width = `${link.offsetWidth}px`;
        underline.style.left = `${link.offsetLeft}px`;
    }

    let activeLink = document.querySelector('.nav a.active');
    if (!activeLink) activeLink = links[0];

    moveUnderline(activeLink);

    links.forEach(link => {
        link.addEventListener('mouseenter', () => moveUnderline(link));
        link.addEventListener('mouseleave', () => moveUnderline(activeLink));
    });

});
