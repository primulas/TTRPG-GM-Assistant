class UnifiedEntityEditor {
    static configureFields(type, entity) {
        const body = document.getElementById("unified-entity-body");
        body.innerHTML = ""; // Clear existing

        const createInput = (id, label, value, placeholder = "") => {
            return `
                <div style="display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px;">
                    <label for="${id}" style="font-size: 0.75rem; color: var(--color-text-muted);">${label}</label>
                    <input type="text" id="${id}" value="${value || ''}" placeholder="${placeholder}" style="font-size: 0.8rem; padding: 6px 10px; background-color: var(--bg-darker); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px;">
                </div>
            `;
        };

        const createTextarea = (id, label, value, placeholder = "") => {
            return `
                <div style="display: flex; flex-direction: column; gap: 4px; margin-bottom: 8px;">
                    <label for="${id}" style="font-size: 0.75rem; color: var(--color-text-muted);">${label}</label>
                    <textarea id="${id}" rows="4" placeholder="${placeholder}" style="font-size: 0.8rem; padding: 6px 10px; background-color: var(--bg-darker); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; resize: vertical;">${value || ''}</textarea>
                </div>
            `;
        };

        if (type === "monster") {
            body.innerHTML += createInput("entity-name", "Monster / NPC Name", entity?.name, "e.g. Goblin");
            body.innerHTML += `<div style="display: flex; gap: 10px;">
                <div style="flex: 1">${createInput("entity-cr", "Challenge Rating", entity?.cr || entity?.stat_block?.cr || "1")}</div>
                <div style="flex: 1">${createInput("entity-status", "Status", entity?.status)}</div>
            </div>`;
            body.innerHTML += createTextarea("entity-desc", "Lore & Hidden Secrets", entity?.hidden_secrets);
            body.innerHTML += createTextarea("entity-vtt", "VTT Markdown Stat Block", entity?.vtt_markdown || (entity?.stat_block ? JSON.stringify(entity.stat_block, null, 2) : ""));
        } else if (type === "player") {
            body.innerHTML += createInput("entity-name", "Character Name", entity?.character_name);
            body.innerHTML += `<div style="display: flex; gap: 10px;">
                <div style="flex: 1">${createInput("entity-race", "Race", entity?.race)}</div>
                <div style="flex: 1">${createInput("entity-discord", "Discord Handle", entity?.discord_handle, "@User")}</div>
            </div>`;
            body.innerHTML += createInput("entity-class", "Class & Level", entity?.class_level);
            body.innerHTML += createTextarea("entity-desc", "Backstory & Notes", entity?.backstory);
        } else if (type === "companion") {
            body.innerHTML += createInput("entity-name", "Companion Name", entity?.name);
            body.innerHTML += createInput("entity-type", "Creature Type", entity?.creature_type);
            body.innerHTML += createInput("entity-bond", "Bonded To", entity?.bonded_to);
            body.innerHTML += createTextarea("entity-desc", "Mechanics & Personality", entity?.mechanics);
        } else if (type === "story") {
            body.innerHTML += createInput("entity-name", "Node Title", entity?.title);
            body.innerHTML += createInput("entity-status", "Status", entity?.status, "e.g. Active, Completed");
            body.innerHTML += createInput("entity-region", "Region", entity?.region);
            body.innerHTML += createTextarea("entity-desc", "Description", entity?.description);
        }

        document.getElementById("unified-entity-id").value = entity?.id || "";
        document.getElementById("unified-entity-type").value = type;
        
        const titleMap = { "monster": "Monster", "player": "Player", "companion": "Companion", "story": "Story Node" };
        document.getElementById("unified-entity-title").textContent = `${entity ? 'Edit' : 'Add'} ${titleMap[type]}`;
    }

    static async save() {
        if (!currentCampaignId) return;
        const type = document.getElementById("unified-entity-type").value;
        const id = document.getElementById("unified-entity-id").value;
        
        let payload = {};
        let endpoint = "";
        let method = id ? "PUT" : "POST";

        try {
            if (type === "monster") {
                payload = {
                    name: document.getElementById("entity-name").value,
                    status: document.getElementById("entity-status").value,
                    hidden_secrets: document.getElementById("entity-desc").value,
                    vtt_markdown: document.getElementById("entity-vtt").value,
                    cr: document.getElementById("entity-cr").value
                };
                endpoint = id ? `/api/mechanics/monsters/${id}` : `/api/mechanics/${currentCampaignId}/monsters`;
            } else if (type === "player") {
                payload = {
                    character_name: document.getElementById("entity-name").value,
                    race: document.getElementById("entity-race").value,
                    class_level: document.getElementById("entity-class").value,
                    discord_handle: document.getElementById("entity-discord").value,
                    backstory: document.getElementById("entity-desc").value
                };
                endpoint = id ? `/api/mechanics/players/${id}` : `/api/mechanics/${currentCampaignId}/players`;
            } else if (type === "companion") {
                payload = {
                    name: document.getElementById("entity-name").value,
                    creature_type: document.getElementById("entity-type").value,
                    bonded_to: document.getElementById("entity-bond").value,
                    mechanics: document.getElementById("entity-desc").value
                };
                endpoint = id ? `/api/mechanics/companions/${id}` : `/api/mechanics/${currentCampaignId}/companions`;
            } else if (type === "story") {
                payload = {
                    title: document.getElementById("entity-name").value,
                    status: document.getElementById("entity-status").value,
                    region: document.getElementById("entity-region").value,
                    description: document.getElementById("entity-desc").value
                };
                endpoint = id ? `/api/story/nodes/${id}` : `/api/story/${currentCampaignId}/nodes`;
            }

            await api.request(endpoint, { method, body: JSON.stringify(payload) });
            ModalManager.close("unified-entity-modal");
            
            // Reload the UI
            if (["monster", "player", "companion"].includes(type)) {
                if (typeof loadMechanicsData === "function") await loadMechanicsData(currentCampaignId);
                if (typeof loadBestiaryList === "function") await loadBestiaryList(currentCampaignId);
            } else {
                if (typeof loadStoryData === "function") await loadStoryData(currentCampaignId);
            }
        } catch (err) {
            alert(`Failed to save ${type}: ` + err.message);
        }
    }

    static async delete() {
        const id = document.getElementById("unified-entity-id").value;
        const type = document.getElementById("unified-entity-type").value;
        if (!id) return;
        
        if (!confirm(`Are you sure you want to permanently delete this ${type}?`)) return;

        let endpoint = "";
        if (type === "monster") endpoint = `/api/mechanics/monsters/${id}`;
        else if (type === "player") endpoint = `/api/mechanics/players/${id}`;
        else if (type === "companion") endpoint = `/api/mechanics/companions/${id}`;
        else if (type === "story") endpoint = `/api/story/nodes/${id}`;

        try {
            await api.delete(endpoint);
            ModalManager.close("unified-entity-modal");
            
            if (["monster", "player", "companion"].includes(type)) {
                if (typeof loadMechanicsData === "function") await loadMechanicsData(currentCampaignId);
                if (typeof loadBestiaryList === "function") await loadBestiaryList(currentCampaignId);
            } else {
                if (typeof loadStoryData === "function") await loadStoryData(currentCampaignId);
            }
        } catch (err) {
            alert(`Failed to delete ${type}: ` + err.message);
        }
    }
}

window.UnifiedEntityEditor = UnifiedEntityEditor;
