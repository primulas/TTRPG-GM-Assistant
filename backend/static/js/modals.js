const ModalManager = {
    open(modalId) {
        const modal = document.getElementById(modalId);
        if (modal) modal.classList.add("active");
    },
    close(modalId) {
        const modal = document.getElementById(modalId);
        if (modal) modal.classList.remove("active");
    },
    closeAll() {
        document.querySelectorAll(".modal.active").forEach(m => m.classList.remove("active"));
    },
    closeTopmost() {
        const activeModals = document.querySelectorAll(".modal.active");
        if (activeModals.length > 0) {
            const topmost = activeModals[activeModals.length - 1];
            topmost.dispatchEvent(new CustomEvent("modal:closed", { bubbles: true }));
            if (topmost.id === "delete-creature-modal" && typeof window.closeDeleteCreatureModal === "function") {
                window.closeDeleteCreatureModal();
            } else {
                topmost.classList.remove("active");
            }
        }
    }
};

window.ModalManager = ModalManager;
