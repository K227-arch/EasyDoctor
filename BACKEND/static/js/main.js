/*
 * EasyDoctor site interactions.
 * Small progressive enhancements only: every page works without this file.
 */
(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', function () {
        initHeaderShadow();
        initMobileNavClose();
        initActiveSectionLinks();
        initComingSoonLinks();
        initPasswordToggles();
        initConfirmButtons();
    });

    /* Show or hide the password typed in a field (button next to the input). */
    function initPasswordToggles() {
        document.querySelectorAll('[data-password-toggle]').forEach(function (button) {
            var input = button.parentElement.querySelector('input');
            var icon = button.querySelector('i');
            if (!input) return;

            button.addEventListener('click', function () {
                var show = input.type === 'password';
                input.type = show ? 'text' : 'password';
                button.setAttribute('aria-pressed', show ? 'true' : 'false');
                button.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
                icon.className = show ? 'bi bi-eye-slash' : 'bi bi-eye';
            });
        });
    }

    /* Give the sticky header a border and shadow once the page scrolls. */
    function initHeaderShadow() {
        var header = document.querySelector('.site-header');
        if (!header) return;

        function update() {
            header.classList.toggle('is-scrolled', window.scrollY > 8);
        }
        update();
        window.addEventListener('scroll', update, { passive: true });
    }

    /* Close the collapsed mobile menu after a link in it is chosen. */
    function initMobileNavClose() {
        var menu = document.getElementById('mainNav');
        if (!menu || !window.bootstrap) return;

        menu.addEventListener('click', function (event) {
            var link = event.target.closest('a');
            if (!link || !menu.classList.contains('show')) return;
            window.bootstrap.Collapse.getOrCreateInstance(menu).hide();
        });
    }

    /* Highlight the navigation link of the section currently in view. */
    function initActiveSectionLinks() {
        var links = document.querySelectorAll('.site-header [data-section]');
        if (!links.length || !('IntersectionObserver' in window)) return;

        var sections = [];
        links.forEach(function (link) {
            var section = document.getElementById(link.dataset.section);
            if (section) sections.push(section);
        });
        if (!sections.length) return;  // not on the landing page

        function setActive(id) {
            links.forEach(function (link) {
                var isActive = link.dataset.section === id;
                link.classList.toggle('active', isActive);
                if (isActive) {
                    link.setAttribute('aria-current', 'location');
                } else {
                    link.removeAttribute('aria-current');
                }
            });
        }

        var observer = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) setActive(entry.target.id);
            });
        }, { rootMargin: '-45% 0px -50% 0px' });

        sections.forEach(function (section) { observer.observe(section); });
    }

    /*
     * Links to pages that do not exist yet carry data-coming-soon="<feature>".
     * Instead of jumping to the top of the page, tell the visitor it is coming.
     */
    function initComingSoonLinks() {
        var toastElement = document.getElementById('comingSoonToast');
        if (!toastElement || !window.bootstrap) return;

        var message = toastElement.querySelector('[data-toast-message]');
        var toast = window.bootstrap.Toast.getOrCreateInstance(toastElement, { delay: 4000 });

        document.addEventListener('click', function (event) {
            var link = event.target.closest('[data-coming-soon]');
            if (!link) return;
            event.preventDefault();
            message.textContent = link.dataset.comingSoon + ' will be available soon.';
            toast.show();
        });
    }

    /* Ask before a destructive submit (buttons with data-confirm="question"). */
    function initConfirmButtons() {
        document.querySelectorAll('[data-confirm]').forEach(function (button) {
            button.addEventListener('click', function (event) {
                if (!window.confirm(button.dataset.confirm)) event.preventDefault();
            });
        });
    }
})();
