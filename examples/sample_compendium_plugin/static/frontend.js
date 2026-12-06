(function () {
    "use strict";

    if (window.__sampleCompendiumPluginLoaded) return;
    window.__sampleCompendiumPluginLoaded = true;

    function mountBestiaryButton() {
        const slot = document.querySelector('[data-plugin-slot="bestiary-actions"]');
        if (!slot || document.getElementById("sample-compendium-peek-btn")) return;

        const btn = document.createElement("button");
        btn.id = "sample-compendium-peek-btn";
        btn.type = "button";
        btn.className = "secondary";
        btn.style.cssText = "font-size: 0.72rem; padding: 3px 8px; border-color: var(--accent-gold); color: var(--accent-gold);";
        btn.textContent = "📦 Sample Homebrew";
        btn.addEventListener("click", async () => {
            try {
                const res = await fetch("/api/plugins/sample-compendium/entries");
                const data = await res.json();
                const names = (data.entries || []).map((e) => `${e.name} (${e.category})`).join(", ");
                if (typeof window.showGlobalToast === "function") {
                    window.showGlobalToast(`Sample Compendium: ${names || "empty"}`, "info", 4000);
                } else {
                    alert(`Sample Compendium Entries:\n${names}`);
                }
            } catch (err) {
                console.error("Sample Compendium error:", err);
            }
        });
        slot.appendChild(btn);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", mountBestiaryButton);
    } else {
        mountBestiaryButton();
    }
})();
