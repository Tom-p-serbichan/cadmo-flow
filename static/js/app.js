(() => {
    const sidebar = document.getElementById("app-sidebar");
    const toggle = document.querySelector(".menu-toggle");

    if (!sidebar || !toggle) {
        return;
    }

    const setOpen = (isOpen) => {
        sidebar.classList.toggle("is-open", isOpen);
        toggle.setAttribute("aria-expanded", String(isOpen));
    };

    toggle.addEventListener("click", () => {
        setOpen(!sidebar.classList.contains("is-open"));
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            setOpen(false);
        }
    });

    document.addEventListener("click", (event) => {
        if (!sidebar.contains(event.target) && !toggle.contains(event.target)) {
            setOpen(false);
        }
    });
})();
