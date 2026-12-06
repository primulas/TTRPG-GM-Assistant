// TTRPG GM Assistant - Front-end Application Logic
let currentCampaignId = null;
let selectedConcept = null;
let pendingAttachments = { loremaster: [], the_smith: [], the_artist: [] };
let hasJustUploadedMap = false;

window.AppPluginHost = {
    getCurrentCampaignId: () => currentCampaignId,
    loadCampaignMemory: (id) => loadCampaignMemory(id),
    loadCampaignRulebooks: (id, skipPoll = false) => loadCampaignRulebooks(id, skipPoll),
    escapeHtml: (str) => escapeHtml(str),
};

async function loadInstalledPlugins() {
    try {
        const res = await fetch("/api/plugins");
        if (!res.ok) return;
        const data = await res.json();
        if (data.disabled || !Array.isArray(data.plugins)) return;
        for (const plugin of data.plugins) {
            if (!plugin || !plugin.frontend_script_url) continue;
            await new Promise((resolve) => {
                const script = document.createElement("script");
                script.src = `${plugin.frontend_script_url}?v=${encodeURIComponent(plugin.version || "1.0.0")}`;
                script.async = false;
                script.onload = () => resolve();
                script.onerror = (err) => {
                    console.warn(`[Plugins] Failed to load plugin script ${plugin.frontend_script_url}:`, err);
                    resolve();
                };
                document.body.appendChild(script);
            });
        }
    } catch (err) {
        console.warn("[Plugins] Plugin discovery skipped:", err);
    }
}

async function loadSettingsPluginsList() {
    const listEl = document.getElementById("installed-plugins-list");
    const noteEl = document.getElementById("installed-plugins-dir-note");
    if (!listEl) return;

    try {
        const res = await fetch("/api/plugins");
        if (!res.ok) return;
        const data = await res.json();
        if (noteEl && data.plugins_dir) {
            noteEl.innerHTML = `Install optional third-party <code>.zip</code> plugins into <code>${escapeHtml(data.plugins_dir)}</code> (preserved across upgrades).`;
        }
        if (data.disabled) {
            listEl.innerHTML = `<div style="font-size: 0.72rem; color: #fbbf24;">Core-only mode active (<code>GM_ASSISTANT_DISABLE_PLUGINS=1</code>). Local plugins are disabled.</div>`;
            return;
        }
        const plugins = Array.isArray(data.plugins) ? data.plugins : [];
        if (plugins.length === 0) {
            listEl.innerHTML = `<div style="font-size: 0.72rem; color: var(--color-text-muted); font-style: italic;">No local plugins installed.</div>`;
            return;
        }
        listEl.innerHTML = "";
        plugins.forEach((p) => {
            const row = document.createElement("div");
            row.style.cssText = "display: flex; justify-content: space-between; align-items: center; gap: 8px; background: var(--bg-darker); border: 1px solid var(--border-color); border-radius: 4px; padding: 6px 9px;";
            row.innerHTML = `
                <div style="flex: 1; min-width: 0;">
                    <div style="font-size: 0.76rem; font-weight: 600; color: var(--color-text);">${escapeHtml(p.name || p.id)} <span style="font-size: 0.68rem; color: var(--accent-gold);">v${escapeHtml(p.version || "1.0.0")}</span></div>
                    ${p.description ? `<div style="font-size: 0.68rem; color: var(--color-text-muted);">${escapeHtml(p.description)}</div>` : ""}
                </div>
                ${p.removable ? `<button type="button" class="remove-plugin-btn secondary" data-plugin-id="${escapeHtml(p.id)}" style="font-size: 0.68rem; padding: 2px 8px; border-color: rgba(248, 113, 113, 0.45); color: #f87171;">Remove</button>` : `<span style="font-size: 0.66rem; color: var(--color-text-muted);">Local folder</span>`}
            `;
            const remBtn = row.querySelector(".remove-plugin-btn");
            if (remBtn) {
                remBtn.addEventListener("click", async () => {
                    const pid = remBtn.getAttribute("data-plugin-id");
                    if (!pid || !confirm(`Remove plugin '${pid}'? Restart the app afterward to finish unloading it.`)) return;
                    remBtn.disabled = true;
                    try {
                        const delRes = await fetch(`/api/plugins/${encodeURIComponent(pid)}`, { method: "DELETE" });
                        if (delRes.ok) {
                            alert(`Removed '${pid}'. Restart TTRPG GM Assistant to unload it.`);
                            await loadSettingsPluginsList();
                        } else {
                            const err = await delRes.json().catch(() => ({}));
                            alert(err.detail || "Failed to remove plugin.");
                            remBtn.disabled = false;
                        }
                    } catch (e) {
                        alert("Error removing plugin: " + e.message);
                        remBtn.disabled = false;
                    }
                });
            }
            listEl.appendChild(row);
        });
    } catch (err) {
        console.warn("[Plugins] Failed to load Settings plugin list:", err);
    }
}

// Initialize Dashboard
document.addEventListener("DOMContentLoaded", () => {
    try { setupGlobalErrorCapture(); } catch (err) { console.error("Error setting up error capture:", err); }
    try { setupTabs(); } catch (err) { console.error("Error setting up tabs:", err); }
    try { loadCampaigns(); } catch (err) { console.error("Error loading campaigns:", err); }
    try { setupEventListeners(); } catch (err) { console.error("Error setting up listeners:", err); }
    try { checkApiKeyStatus(); } catch (err) { console.error("Error checking API key status:", err); }
    try { checkSystemSecurityStatus(); } catch (err) { console.error("Error checking system security status:", err); }
    try { loadInstalledPlugins(); } catch (err) { console.error("Error loading plugins:", err); }
    try { loadSettingsPluginsList(); } catch (err) { console.error("Error rendering settings plugins list:", err); }
});


// 1. Load Campaigns Dropdown
async function loadCampaigns(selectCampaignId = null) {
    const select = document.getElementById("campaign-select");
    if (!select) return;
    try {
        const res = await fetch("/api/campaigns");
        if (!res.ok) throw new Error("HTTP error " + res.status);
        const campaigns = await res.json();
        
        select.innerHTML = "";
        if (campaigns.length === 0) {
            select.innerHTML = '<option value="">No campaigns available. Start a new one!</option>';
            return;
        }

        campaigns.forEach(c => {
            const option = document.createElement("option");
            option.value = c.id;
            if (c.file_name) {
                option.textContent = `${c.name} [${c.file_name} - ${c.file_size_kb} KB]`;
            } else {
                option.textContent = c.name;
            }
            option.setAttribute("data-ruleset", c.active_ruleset || "5e (2024 — SRD 5.2)");
            option.setAttribute("data-level", c.party_level || "Level 8");
            option.setAttribute("data-map", c.world_map_url || "");
            option.setAttribute("data-extracted-map", JSON.stringify(c.extracted_map_data || {}));
            select.appendChild(option);
        });

        // Set default selection
        if (selectCampaignId) {
            select.value = selectCampaignId;
        } else {
            const lastCampName = localStorage.getItem("lastCampaignName");
            let autoSelected = false;
            if (lastCampName) {
                const opt = Array.from(select.options).find(o => o.textContent.startsWith(lastCampName));
                if (opt) {
                    select.value = opt.value;
                    autoSelected = true;
                }
            }
            if (!autoSelected && campaigns.length > 0) {
                select.value = campaigns[0].id;
            }
        }
        
        try {
            handleCampaignChange();
        } catch (hErr) {
            console.error("Error in handleCampaignChange:", hErr);
        }

    } catch (err) {
        console.error("Error loading campaigns:", err);
        select.innerHTML = '<option value="">Error loading campaigns</option>';
    }
}

// 2. Handle Campaign Change (update badges & reload directives)
function handleCampaignChange() {
    const select = document.getElementById("campaign-select");
    if (!select) return;
    
    let option = select.selectedIndex >= 0 ? select.options[select.selectedIndex] : null;
    if (!option && select.value) {
        option = select.querySelector(`option[value="${select.value}"]`);
    }
    if (!option || !option.value) return;

    currentCampaignId = option.value;
    window.currentCampaignId = currentCampaignId;
    if (window.BattleMapBuilder && typeof window.BattleMapBuilder.updateSavedMapsCount === "function") {
        window.BattleMapBuilder.updateSavedMapsCount();
    }
    
    const optionText = option.textContent || "";
    const campName = optionText.includes(" [") ? optionText.split(" [")[0] : optionText;
    localStorage.setItem("lastCampaignName", campName);
    
    const rulesBadge = document.getElementById("campaign-rules-badge");
    if (rulesBadge) rulesBadge.textContent = option.getAttribute("data-ruleset") || "5e (2024 — SRD 5.2)";
    
    const levelBadge = document.getElementById("campaign-level-badge");
    if (levelBadge) levelBadge.textContent = option.getAttribute("data-level") || "Level 8";

    let extractedMapData = {};
    try {
        extractedMapData = JSON.parse(option.getAttribute("data-extracted-map") || "{}");
    } catch (e) {
        extractedMapData = {};
    }
    renderWorldMapPreview(option.getAttribute("data-map") || "", extractedMapData);

    try { loadDirectives(currentCampaignId); } catch (e) { console.error("loadDirectives error:", e); }
    try { loadAllChatHistories(currentCampaignId); } catch (e) { console.error("loadAllChatHistories error:", e); }
    try { loadCampaignMemory(currentCampaignId); } catch (e) { console.error("loadCampaignMemory error:", e); }
    try { populateSessionEditorDropdown(currentCampaignId); } catch (e) { console.error("populateSessionEditorDropdown error:", e); }
    try { loadBestiaryList(currentCampaignId); } catch (e) { console.error("loadBestiaryList error:", e); }
    try { loadVttAssetsList(currentCampaignId); } catch (e) { console.error("loadVttAssetsList error:", e); }
    try { populateSpeakerMappingRows(); } catch (e) { console.error("populateSpeakerMappingRows error:", e); }
    try { checkApiKeyStatus(); } catch (e) { console.error("checkApiKeyStatus error:", e); }
    try { loadCampaignRulebooks(currentCampaignId); } catch (e) { console.error("loadCampaignRulebooks error:", e); }
    try { loadCampaignCloudStorage(currentCampaignId); } catch (e) { console.error("loadCampaignCloudStorage error:", e); }
    
    const nameInput = document.getElementById("edit-campaign-name");
    const rulesetInput = document.getElementById("edit-campaign-ruleset");
    const levelInput = document.getElementById("edit-campaign-level");
    if (nameInput) nameInput.value = campName;
    if (rulesetInput) rulesetInput.value = option.getAttribute("data-ruleset") || "5e (2024 — SRD 5.2)";
    if (levelInput) levelInput.value = option.getAttribute("data-level") || "Level 8";

    const recapInputEl = document.getElementById("recap-directive") || document.getElementById("title-directive");
    if (recapInputEl) {
        const savedCampRecap = localStorage.getItem(`lastRecapDirective_${currentCampaignId}`) || localStorage.getItem("lastRecapDirective");
        if (savedCampRecap) {
            recapInputEl.value = savedCampRecap;
        } else {
            recapInputEl.value = "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 strong titles capturing pivotal events.";
        }
        const regenDirEl = document.getElementById("regenerate-recap-directive-input");
        if (regenDirEl) regenDirEl.value = recapInputEl.value;
        updateTitlePresetChipState();
    }
    try { loadCampaignRecapDirective(currentCampaignId); } catch (e) { console.error("loadCampaignRecapDirective error:", e); }

    try { restoreCampaignArtStyle(); } catch (e) { console.error("restoreCampaignArtStyle error:", e); }

    resetPanels();
    try { loadBrainstormState(currentCampaignId); } catch (e) { console.error("loadBrainstormState error:", e); }
}

function resetPanels() {
    const narrativeOutput = document.getElementById("narrative-recap-output");
    if (narrativeOutput) {
        narrativeOutput.textContent = "Session recaps will appear here after transcript ingestion.";
    }
    const sbOutput = document.getElementById("storyboard-output");
    if (sbOutput) sbOutput.textContent = "Brainstorming seeds and story arc ideas will appear here.";
    
    const vtOutput = document.getElementById("variance-table-output");
    if (vtOutput) vtOutput.textContent = "Scaling settings based on player count adjustments (MPL Ratios) will appear here.";
    
    const vttOutput = document.getElementById("vtt-markdown-output");
    if (vttOutput) vttOutput.textContent = "Stat blocks formatted for VTT import will appear here.";
    
    const conceptsContainer = document.getElementById("concepts-list-container");
    if (conceptsContainer) conceptsContainer.innerHTML = "";
    
    const assetBox = document.getElementById("asset-result-box");
    if (assetBox) assetBox.style.display = "none";
    
    const optionsCard = document.getElementById("options-generation-card");
    if (optionsCard) optionsCard.style.display = "none";
    const tokenCard = document.getElementById("token-derivation-card");
    if (tokenCard) tokenCard.style.display = "none";
    const finalBox = document.getElementById("final-preview-box");
    if (finalBox) finalBox.style.display = "none";
    const generateOptionsBtn = document.getElementById("generate-options-btn");
    if (generateOptionsBtn) generateOptionsBtn.disabled = true;
    
    selectedConcept = null;
}

// 3. Load Agent Directives & Badges
let currentDirectiveBadges = [];
let currentStudioAgent = "loremaster";
let currentDirectiveFilter = "all";
let currentEditingBadgeId = null;

async function loadDirectives(campaignId) {
    if (!campaignId) return;
    try {
        const res = await fetch(`/api/campaigns/${campaignId}/directive-badges`);
        if (res.ok) {
            currentDirectiveBadges = await res.json();
            renderDirectiveStudio(currentStudioAgent);
            updateRecapGeneratorBadgeStatus();

            const reviewModal = document.getElementById("directive-modal");
            if (reviewModal && reviewModal.classList.contains("active")) {
                await renderChatReviewModalContent(currentEditingAgentName || currentStudioAgent);
            }
        }
    } catch (err) {
        console.error("Error loading directive badges:", err);
    }
}

function countRecapWords(text) {
    if (!text || !text.trim()) return { bodyWords: 0, totalWords: 0 };
    const rawTrimmed = text.trim();
    const totalWords = rawTrimmed.split(/\s+/).filter(Boolean).length;
    const lines = rawTrimmed.split("\n");
    let bodyLines = lines;
    if (lines.length > 1 && (/^Session\s*\d+[:\-]/i.test(lines[0].trim()) || /^#+\s*/i.test(lines[0].trim()))) {
        bodyLines = lines.slice(1);
    }
    const bodyText = bodyLines.join("\n").trim();
    const bodyWords = bodyText ? bodyText.split(/\s+/).filter(Boolean).length : totalWords;
    return { bodyWords, totalWords };
}

function updateRecapWordCountBadge(badgeId, text) {
    const el = document.getElementById(badgeId);
    if (!el) return;
    const { bodyWords, totalWords } = countRecapWords(text || "");
    if (bodyWords !== totalWords && bodyWords > 0) {
        el.textContent = `Words: ${bodyWords} body (${totalWords} total)`;
    } else {
        el.textContent = `Words: ${totalWords}`;
    }
}

function updateRecapGeneratorBadgeStatus() {
    const statusEl = document.getElementById("active-recap-badge-status");
    const toggleBtn = document.getElementById("toggle-pithy-recap-badge-btn");
    if (!statusEl) return;

    const recapBadges = (currentDirectiveBadges || []).filter(
        b => b.agent_name === "loremaster" && (b.conflict_group === "recap_length" || (b.title || "").toLowerCase().includes("recap"))
    );
    const activeBadge = recapBadges.find(b => b.is_active) || recapBadges[0] || null;

    if (!activeBadge) {
        statusEl.innerHTML = `📏 Length Directive: <strong style="color: var(--color-text-muted);">No Recap Badge Found</strong>`;
        if (toggleBtn) toggleBtn.style.display = "none";
        return;
    }

    let lengthHint = "";
    const content = activeBadge.content || "";
    const rangeMatch = content.match(/(\d{2,4})\s*(?:-|–|—|to)\s*(\d{2,4})\s*words/i);
    const approxMatch = content.match(/(?:(?:shoot|aim)\s+for\s+(?:about|around|roughly|approximately|~)?\s*|roughly|around|approximately|about|~|under|max|maximum)\s*(\d{2,4})\s*words/i);
    if (rangeMatch) {
        lengthHint = ` (${rangeMatch[1]}–${rangeMatch[2]} words)`;
    } else if (approxMatch) {
        lengthHint = ` (~${approxMatch[1]} words)`;
    }

    if (activeBadge.is_active) {
        statusEl.innerHTML = `📏 Active Badge: <strong style="color: var(--accent-green);">✓ ${escapeHtml(activeBadge.title)}${escapeHtml(lengthHint)}</strong>`;
        if (toggleBtn) {
            toggleBtn.style.display = "inline-block";
            toggleBtn.textContent = "Disable Badge";
            toggleBtn.onclick = () => toggleDirectiveBadge(activeBadge.id, false);
        }
    } else {
        statusEl.innerHTML = `📏 Length Badge: <strong style="color: var(--color-text-muted);">○ ${escapeHtml(activeBadge.title)}${escapeHtml(lengthHint)} (Inactive)</strong>`;
        if (toggleBtn) {
            toggleBtn.style.display = "inline-block";
            toggleBtn.textContent = "Enable Badge";
            toggleBtn.onclick = () => toggleDirectiveBadge(activeBadge.id, true);
        }
    }
}


// 4. Setup Tabs
function setupTabs() {
    const tabBtns = document.querySelectorAll(".tab-btn");
    const tabPanes = document.querySelectorAll(".tab-pane");

    tabBtns.forEach(btn => {
        btn.addEventListener("click", () => {
            const tabName = btn.getAttribute("data-tab");
            
            // Toggle active state on buttons
            tabBtns.forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            
            // Toggle active state on panes
            tabPanes.forEach(pane => {
                if (pane.id === `tab-${tabName}`) {
                    pane.classList.add("active");
                    // Scroll active chat container to bottom after tab render
                    const activeAgent = ["loremaster", "the_smith", "the_artist"].includes(tabName) ? tabName : null;
                    if (activeAgent) {
                        setTimeout(() => {
                            const chatContainer = document.getElementById(`chat-messages-${activeAgent}`);
                            if (chatContainer) chatContainer.scrollTop = chatContainer.scrollHeight;
                        }, 50);
                    }
                } else {
                    pane.classList.remove("active");
                }
            });
        });
    });
}

// 5. Setup Event Listeners
function setupEventListeners() {
    const forgeSelect = document.getElementById("forge-monster-select");
    if (forgeSelect) {
        forgeSelect.addEventListener("change", handleForgeMonsterSelect);
    }

    const campaignSelect = document.getElementById("campaign-select");
    if (campaignSelect) campaignSelect.addEventListener("change", handleCampaignChange);

    const rulesBadge = document.getElementById("campaign-rules-badge");
    const levelBadge = document.getElementById("campaign-level-badge");
    const switchToMemoryTab = (view = "settings") => {
        const memoryTabBtn = document.querySelector('.tab-btn[data-tab="memory"]');
        if (memoryTabBtn) memoryTabBtn.click();
        if (view === "settings") {
            const setSubBtn = document.getElementById("memory-subnav-settings-btn");
            if (setSubBtn) setSubBtn.click();
        } else {
            const memSubBtn = document.getElementById("memory-subnav-memory-btn");
            if (memSubBtn) memSubBtn.click();
        }
    };
    if (rulesBadge) rulesBadge.addEventListener("click", () => switchToMemoryTab("settings"));
    if (levelBadge) levelBadge.addEventListener("click", () => switchToMemoryTab("settings"));

    // Create Campaign

    const createCampBtn = document.getElementById("create-campaign-btn");
    if (createCampBtn) createCampBtn.addEventListener("click", handleCreateCampaign);

    // Recap & Title Tone Directive Preset Chips & Persistence
    const recapInputEl = document.getElementById("recap-directive") || document.getElementById("title-directive");
    const regenInputEl = document.getElementById("regenerate-recap-directive-input");
    const savedRecapDir = (currentCampaignId ? localStorage.getItem(`lastRecapDirective_${currentCampaignId}`) : null) || localStorage.getItem("lastRecapDirective") || localStorage.getItem("lastTitleDirective");
    if (recapInputEl) {
        if (savedRecapDir) {
            recapInputEl.value = savedRecapDir;
            if (regenInputEl) regenInputEl.value = savedRecapDir;
        }
        recapInputEl.addEventListener("input", () => {
            const val = recapInputEl.value.trim();
            if (regenInputEl) regenInputEl.value = val;
            localStorage.setItem("lastRecapDirective", val);
            if (currentCampaignId) {
                localStorage.setItem(`lastRecapDirective_${currentCampaignId}`, val);
                syncRecapDirectiveToBackend(currentCampaignId, val);
            }
            updateTitlePresetChipState();
        });
    }
    if (regenInputEl) {
        regenInputEl.addEventListener("input", () => {
            const val = regenInputEl.value.trim();
            if (recapInputEl) recapInputEl.value = val;
            localStorage.setItem("lastRecapDirective", val);
            if (currentCampaignId) {
                localStorage.setItem(`lastRecapDirective_${currentCampaignId}`, val);
                syncRecapDirectiveToBackend(currentCampaignId, val);
            }
            updateTitlePresetChipState();
        });
    }

    document.querySelectorAll(".title-preset-chip, .recap-preset-chip").forEach(chip => {
        chip.addEventListener("click", (e) => {
            const presetVal = e.currentTarget.getAttribute("data-preset");
            const input = document.getElementById("recap-directive") || document.getElementById("title-directive");
            const regenEl = document.getElementById("regenerate-recap-directive-input");
            if (presetVal) {
                if (input) input.value = presetVal;
                if (regenEl) regenEl.value = presetVal;
                localStorage.setItem("lastRecapDirective", presetVal);
                if (currentCampaignId) {
                    localStorage.setItem(`lastRecapDirective_${currentCampaignId}`, presetVal);
                    syncRecapDirectiveToBackend(currentCampaignId, presetVal, true);
                }
                updateTitlePresetChipState();
            }
        });
    });

    updateTitlePresetChipState();

    // Art Style Preset Chips & Persistence (Tool-specific for Art Studio)
    document.querySelectorAll(".art-style-chip").forEach(chip => {
        chip.addEventListener("click", (e) => {
            const style = e.currentTarget.getAttribute("data-style");
            const label = e.currentTarget.getAttribute("data-label") || e.currentTarget.textContent.trim();
            document.querySelectorAll(".art-style-chip").forEach(c => c.classList.remove("active"));
            e.currentTarget.classList.add("active");
            const labelEl = document.getElementById("current-art-style-label");
            if (labelEl) labelEl.textContent = label;
            localStorage.setItem("lastArtStylePreset", style);
            if (currentCampaignId) {
                localStorage.setItem(`lastArtStylePreset_${currentCampaignId}`, style);
            }
        });
    });
    try { restoreCampaignArtStyle(); } catch (e) { console.error("restoreCampaignArtStyle error:", e); }

    const newCampRuleset = document.getElementById("new-campaign-ruleset");

    const newCampCustomRuleset = document.getElementById("new-campaign-custom-ruleset");
    if (newCampRuleset && newCampCustomRuleset) {
        newCampRuleset.addEventListener("change", () => {
            if (newCampRuleset.value === "Custom") {
                newCampCustomRuleset.style.display = "inline-block";
                newCampCustomRuleset.focus();
            } else {
                newCampCustomRuleset.style.display = "none";
            }
        });
    }

    // Directive Studio & Modals Event Listeners
    setupDirectiveStudioEventListeners();



    // World Map Upload Handler
    const btnUploadMap = document.getElementById("upload-world-map-btn");
    const mapFileInput = document.getElementById("world-map-file-input");
    if (btnUploadMap && mapFileInput) {
        btnUploadMap.addEventListener("click", () => mapFileInput.click());
        mapFileInput.addEventListener("change", handleWorldMapUpload);
    }



    // About Modal & Update Notification Handlers
    const aboutBtn = document.getElementById("about-app-btn");
    if (aboutBtn) {
        aboutBtn.addEventListener("click", () => {
            openAboutModal();
        });
    }
    const closeAboutBtn = document.getElementById("close-about-modal-btn");
    if (closeAboutBtn) {
        closeAboutBtn.addEventListener("click", () => {
            closeAboutModal();
        });
    }
    const closeAboutX = document.getElementById("close-about-modal-x");
    if (closeAboutX) {
        closeAboutX.addEventListener("click", () => {
            closeAboutModal();
        });
    }
    document.querySelectorAll(".about-tab-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const tab = btn.getAttribute("data-about-tab") || "overview";
            switchAboutModalTab(tab);
        });
    });
    const checkUpdatesBtn = document.getElementById("about-check-updates-btn");
    if (checkUpdatesBtn) {
        checkUpdatesBtn.addEventListener("click", () => {
            loadRuntimeStatusIntoAboutModal(true);
        });
    }
    document.querySelectorAll(".changelog-filter-pill").forEach((pill) => {
        pill.addEventListener("click", () => {
            document.querySelectorAll(".changelog-filter-pill").forEach((p) => p.classList.remove("active"));
            pill.classList.add("active");
            const filterCat = pill.getAttribute("data-changelog-filter") || "all";
            renderChangelogTimeline(filterCat);
        });
    });
    const markReadBtn = document.getElementById("about-mark-read-btn");
    if (markReadBtn) {
        markReadBtn.addEventListener("click", () => {
            markUpdatesAsSeen();
        });
    }
    initVersionAndUpdateCheck();

    // Bug Report Modal Handlers
    const reportBtn = document.getElementById("report-issue-btn");
    if (reportBtn) {
        reportBtn.addEventListener("click", openBugReportModal);
    }
    const closeBugBtn = document.getElementById("close-bug-report-modal-btn");
    if (closeBugBtn) {
        closeBugBtn.addEventListener("click", closeBugReportModal);
    }
    const closeBugX = document.getElementById("close-bug-report-modal-x");
    if (closeBugX) {
        closeBugX.addEventListener("click", closeBugReportModal);
    }
    const copyBugBtn = document.getElementById("copy-bug-report-btn");
    if (copyBugBtn) {
        copyBugBtn.addEventListener("click", handleCopyBugReport);
    }
    const submitBugBtn = document.getElementById("submit-bug-report-btn");
    if (submitBugBtn) {
        submitBugBtn.addEventListener("click", handleSubmitBugReport);
    }

    // Ingest Recap Generator
    const generateRecapBtn = document.getElementById("generate-recap-btn");
    if (generateRecapBtn) {
        generateRecapBtn.addEventListener("click", handleGenerateRecap);
    }
    const saveRecapBtn = document.getElementById("save-recap-btn");
    if (saveRecapBtn) {
        saveRecapBtn.addEventListener("click", handleSaveRecap);
    }
    const cancelRecapBtn = document.getElementById("cancel-recap-btn");
    if (cancelRecapBtn) {
        cancelRecapBtn.addEventListener("click", handleCancelRecap);
    }
    const generatedRecapEdit = document.getElementById("generated-recap-edit");
    if (generatedRecapEdit) {
        generatedRecapEdit.addEventListener("input", () => {
            updateRecapWordCountBadge("generated-recap-word-count", generatedRecapEdit.value);
        });
    }

    // Session Recaps Editor
    const editRecapSelect = document.getElementById("edit-recap-session-select");
    if (editRecapSelect) {
        editRecapSelect.addEventListener("change", handleSessionSelectChange);
    }
    const regenerateRecapBtn = document.getElementById("regenerate-session-recap-btn");
    if (regenerateRecapBtn) {
        regenerateRecapBtn.addEventListener("click", handleRegenerateSessionRecap);
    }
    const saveRecapEditBtn = document.getElementById("save-recap-edit-btn");
    if (saveRecapEditBtn) {
        saveRecapEditBtn.addEventListener("click", handleSaveRecapEdit);
    }
    const deleteRecapBtn = document.getElementById("delete-recap-btn");
    if (deleteRecapBtn) {
        deleteRecapBtn.addEventListener("click", handleDeleteRecap);
    }

    // Loremaster Right Panel Sub-tab Toggle
    const btnRecapsSubtab = document.getElementById("subtab-btn-recaps");
    const btnPrepSubtab = document.getElementById("subtab-btn-prep");
    if (btnRecapsSubtab) {
        btnRecapsSubtab.addEventListener("click", () => switchLoremasterSubtab("recaps"));
    }
    if (btnPrepSubtab) {
        btnPrepSubtab.addEventListener("click", () => switchLoremasterSubtab("prep"));
    }
    const savedLoremasterSubtab = localStorage.getItem("loremaster_subtab") || "prep";
    switchLoremasterSubtab(savedLoremasterSubtab);

    // Storyboard / Session Prep Scratchpad buttons
    const generateStoryboardBtn = document.getElementById("generate-storyboard-btn");
    if (generateStoryboardBtn) generateStoryboardBtn.addEventListener("click", handleGenerateStoryboard);

    const addCardBtn = document.getElementById("add-card-btn") || document.getElementById("add-manual-card-btn");
    if (addCardBtn) addCardBtn.addEventListener("click", handleAddCard);

    const compileOnePagerBtn = document.getElementById("compile-one-pager-btn");
    if (compileOnePagerBtn) compileOnePagerBtn.addEventListener("click", handleCompileOnePager);

    const copyOnePagerBtn = document.getElementById("copy-one-pager-btn");
    if (copyOnePagerBtn) copyOnePagerBtn.addEventListener("click", handleCopyOnePager);

    const hideOnePagerBtn = document.getElementById("hide-one-pager-btn");
    if (hideOnePagerBtn) hideOnePagerBtn.addEventListener("click", () => {
        const box = document.getElementById("session-one-pager-box");
        if (box) box.style.display = "none";
    });

    const notesInput = document.getElementById("storyboard-notes");
    if (notesInput) {
        notesInput.addEventListener("input", () => {
            autoResizeTextarea(notesInput, 120);
            debounceSaveBrainstormState();
        });
        autoResizeTextarea(notesInput, 120);
    }

    const clearNotesBtn = document.getElementById("clear-storyboard-notes-btn");
    if (clearNotesBtn) {
        clearNotesBtn.addEventListener("click", () => {
            const input = document.getElementById("storyboard-notes");
            if (input) {
                input.value = "";
                autoResizeTextarea(input, 120);
                saveCurrentBrainstormState();
                if (typeof showGlobalToast === "function") {
                    showGlobalToast("Notes cleared. Sample ideas placeholder visible.", "info", 3000);
                }
            }
        });
    }

    // Board archive banner actions
    const reopenArchivedBtn = document.getElementById("reopen-archived-board-btn");
    if (reopenArchivedBtn) reopenArchivedBtn.addEventListener("click", handleReopenArchivedBoard);

    const dismissArchiveBtn = document.getElementById("dismiss-archive-banner-btn");
    if (dismissArchiveBtn) dismissArchiveBtn.addEventListener("click", handleDismissArchiveBanner);

    // Saved Prep Boards & Markdown Import listeners
    const saveBoardBtn = document.getElementById("save-board-btn");
    if (saveBoardBtn) saveBoardBtn.addEventListener("click", handleSaveCurrentBoard);

    const pastBoardsBtn = document.getElementById("past-boards-btn");
    if (pastBoardsBtn) pastBoardsBtn.addEventListener("click", openPastBoardsModal);

    const closePastBoardsX = document.getElementById("close-past-boards-modal-x");
    if (closePastBoardsX) closePastBoardsX.addEventListener("click", closePastBoardsModal);

    const closePastBoardsBtn = document.getElementById("close-past-boards-modal-btn");
    if (closePastBoardsBtn) closePastBoardsBtn.addEventListener("click", closePastBoardsModal);

    const importMarkdownBtn = document.getElementById("import-markdown-btn");
    if (importMarkdownBtn) importMarkdownBtn.addEventListener("click", openImportMarkdownModal);

    const closeImportMarkdownX = document.getElementById("close-import-markdown-modal-x");
    if (closeImportMarkdownX) closeImportMarkdownX.addEventListener("click", closeImportMarkdownModal);

    const cancelImportMarkdownBtn = document.getElementById("cancel-import-markdown-btn");
    if (cancelImportMarkdownBtn) cancelImportMarkdownBtn.addEventListener("click", closeImportMarkdownModal);

    const confirmImportMarkdownBtn = document.getElementById("confirm-import-markdown-btn");
    if (confirmImportMarkdownBtn) confirmImportMarkdownBtn.addEventListener("click", handleConfirmImportMarkdown);

    const browseMarkdownFileBtn = document.getElementById("browse-markdown-file-btn");
    const markdownFileInput = document.getElementById("import-markdown-file-input");
    if (browseMarkdownFileBtn && markdownFileInput) {
        browseMarkdownFileBtn.addEventListener("click", () => markdownFileInput.click());
        markdownFileInput.addEventListener("change", (e) => {
            const file = e.target.files && e.target.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = (event) => {
                const text = event.target.result;
                const textEl = document.getElementById("import-markdown-text");
                if (textEl) textEl.value = text;
                const titleEl = document.getElementById("import-markdown-title");
                if (titleEl && !titleEl.value) {
                    const cleanName = file.name.replace(/\.[^/.]+$/, "");
                    titleEl.value = cleanName;
                }
            };
            reader.readAsText(file);
        });
    }

    // Pop-Out 8-Step One-Pager Modal controls
    const closeOnePagerX = document.getElementById("close-one-pager-modal-x");
    if (closeOnePagerX) {
        closeOnePagerX.addEventListener("click", () => {
            const modal = document.getElementById("one-pager-modal");
            if (modal) modal.classList.remove("active");
        });
    }

    const closeOnePagerBtn = document.getElementById("close-one-pager-modal-btn");
    if (closeOnePagerBtn) {
        closeOnePagerBtn.addEventListener("click", () => {
            const modal = document.getElementById("one-pager-modal");
            if (modal) modal.classList.remove("active");
        });
    }

    const modalCopyOnePagerBtn = document.getElementById("modal-copy-one-pager-btn");
    if (modalCopyOnePagerBtn) {
        modalCopyOnePagerBtn.addEventListener("click", () => {
            if (!currentOnePagerText) return alert("No compiled one-pager text to copy.");
            navigator.clipboard.writeText(currentOnePagerText).then(() => {
                const orig = modalCopyOnePagerBtn.textContent;
                modalCopyOnePagerBtn.textContent = "✓ Copied to Clipboard!";
                modalCopyOnePagerBtn.style.background = "var(--accent-gold)";
                modalCopyOnePagerBtn.style.color = "#000";
                setTimeout(() => {
                    modalCopyOnePagerBtn.textContent = orig;
                    modalCopyOnePagerBtn.style.background = "var(--accent-green)";
                    modalCopyOnePagerBtn.style.color = "white";
                }, 2000);
            }).catch(err => {
                console.error("Clipboard copy failed:", err);
                alert("Failed to copy to clipboard.");
            });
        });
    }

    const clearStoryboardBtn = document.getElementById("clear-storyboard-btn");
    if (clearStoryboardBtn) clearStoryboardBtn.addEventListener("click", handleClearStoryboard);

    // Dedicated Prep Card Editor Modal listeners
    const saveCardModalBtn = document.getElementById("save-card-editor-btn");
    if (saveCardModalBtn) saveCardModalBtn.addEventListener("click", handleSaveCardModal);

    const toggleLayoutBtn = document.getElementById("toggle-card-editor-layout");
    if (toggleLayoutBtn) toggleLayoutBtn.addEventListener("click", toggleCardEditorLayout);

    const toggleMaximizeBtn = document.getElementById("toggle-card-editor-maximize");
    if (toggleMaximizeBtn) toggleMaximizeBtn.addEventListener("click", toggleCardEditorFullscreen);

    const cardEditorModal = document.getElementById("card-editor-modal");
    if (cardEditorModal) {
        cardEditorModal.addEventListener("keydown", (e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                handleSaveCardModal();
            }
        });
    }

    const modalAiRefineBtn = document.getElementById("edit-card-ai-refine-btn");
    if (modalAiRefineBtn) modalAiRefineBtn.addEventListener("click", handleModalAiRefine);

    const closeCardModalX = document.getElementById("close-card-editor-modal-x");
    if (closeCardModalX) closeCardModalX.addEventListener("click", () => closeEditCardModal(false));

    const cancelCardModalBtn = document.getElementById("cancel-card-editor-btn");
    if (cancelCardModalBtn) cancelCardModalBtn.addEventListener("click", () => closeEditCardModal(false));

    const modalMoveUpBtn = document.getElementById("edit-card-move-up-btn");
    if (modalMoveUpBtn) modalMoveUpBtn.addEventListener("click", () => {
        if (activeEditingCardId) moveCardUp(activeEditingCardId);
    });

    const modalMoveDownBtn = document.getElementById("edit-card-move-down-btn");
    if (modalMoveDownBtn) modalMoveDownBtn.addEventListener("click", () => {
        if (activeEditingCardId) moveCardDown(activeEditingCardId);
    });

    const modalDeleteCardBtn = document.getElementById("edit-card-delete-btn");
    if (modalDeleteCardBtn) modalDeleteCardBtn.addEventListener("click", () => {
        if (activeEditingCardId && confirm("Delete this prep card?")) {
            currentPrepCards = currentPrepCards.filter(c => (c.id || '') !== activeEditingCardId);
            closeEditCardModal(true);
            renderPrepCards(currentPrepCards);
            saveCurrentBrainstormState();
        }
    });

    // Smith VTT Monster Generator
    const genMonBtn = document.getElementById("generate-monster-btn");
    if (genMonBtn) genMonBtn.addEventListener("click", handleGenerateMonster);

    // Copy to Clipboard
    const copyVttBtn = document.getElementById("copy-vtt-btn");
    if (copyVttBtn) copyVttBtn.addEventListener("click", handleCopyToClipboard);

    // Concept Art generator & Option Picker
    const genConceptBtn = document.getElementById("generate-concepts-btn");
    if (genConceptBtn) genConceptBtn.addEventListener("click", handleGenerateConcepts);
    
    const genOptBtn = document.getElementById("generate-options-btn");
    if (genOptBtn) genOptBtn.addEventListener("click", () => handleGenerateOptions());

    const dismissArtBillingBtn = document.getElementById("dismiss-art-billing-notice-btn");
    if (dismissArtBillingBtn) {
        dismissArtBillingBtn.addEventListener("click", () => {
            const notice = document.getElementById("art-studio-billing-notice");
            if (notice) notice.style.display = "none";
        });
    }
    
    const genMoreBtn = document.getElementById("options-generate-more-btn");
    if (genMoreBtn) genMoreBtn.addEventListener("click", handleGenerateMore);
    
    const cropTokBtn = document.getElementById("crop-token-btn");
    if (cropTokBtn) cropTokBtn.addEventListener("click", handleCropToken);
    
    const saveBestBtn = document.getElementById("save-bestiary-assets-btn");
    if (saveBestBtn) saveBestBtn.addEventListener("click", () => handleSaveBestiaryAssets({ pruneUnsaved: false }));

    const savePruneBestBtn = document.getElementById("save-prune-bestiary-assets-btn");
    if (savePruneBestBtn) savePruneBestBtn.addEventListener("click", () => handleSaveBestiaryAssets({ pruneUnsaved: true }));
    
    const cancelBtn = document.getElementById("cancel-assets-btn");
    if (cancelBtn) {
        cancelBtn.addEventListener("click", handleCancelAssets);
    }
    
    try {
        initArtistAssetControls();
    } catch (e) {
        console.error("initArtistAssetControls setup error:", e);
    }
    
    // Modal asset buttons
    const modalVisualizeBtn = document.getElementById("modal-visualize-btn");
    if (modalVisualizeBtn) {
        modalVisualizeBtn.addEventListener("click", modalVisualizeBtnClicked);
    }
    const modalRecropBtn = document.getElementById("modal-recrop-btn");
    if (modalRecropBtn) {
        modalRecropBtn.addEventListener("click", modalRecropBtnClicked);
    }

    const exportBtn = document.getElementById("export-campaign-btn");
    if (exportBtn) exportBtn.addEventListener("click", handleExportCampaign);
    
    const importTrigBtn = document.getElementById("import-campaign-trigger-btn");
    const fileInput = document.getElementById("import-campaign-file");
    if (importTrigBtn && fileInput) {
        importTrigBtn.addEventListener("click", () => fileInput.click());
        fileInput.addEventListener("change", handleImportCampaign);
    }

    // Interview buttons
    document.querySelectorAll(".interview-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const agentName = e.currentTarget.getAttribute("data-agent");
            handleAgentInterview(agentName);
        });
    });

    // Close Interview Modal
    const closeModalBtn = document.getElementById("close-modal-btn");
    const closeInterviewModalX = document.getElementById("close-interview-modal-x");
    const handleCloseInterviewModal = () => {
        const modal = document.getElementById("interview-modal");
        if (modal) modal.classList.remove("active");
    };
    if (closeModalBtn) closeModalBtn.addEventListener("click", handleCloseInterviewModal);
    if (closeInterviewModalX) closeInterviewModalX.addEventListener("click", handleCloseInterviewModal);

    // Chat Send buttons
    document.querySelectorAll(".chat-send-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const agentName = e.currentTarget.getAttribute("data-agent");
            sendChatMessage(agentName);
        });
    });

    // Chat Inputs enter keypress
    ["loremaster", "the_smith", "the_artist"].forEach(agentName => {
        const input = document.getElementById(`chat-input-${agentName}`);
        if (input) {
            input.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                    if (e.shiftKey) {
                        return; // Allow Shift+Enter newline
                    }
                    e.preventDefault(); // Prevent default Enter key newline
                    sendChatMessage(agentName);
                }
            });
        }
    });

    // Auto-expand chatbot input textareas
    document.querySelectorAll(".chat-input-bar textarea").forEach(textarea => {
        textarea.addEventListener("input", () => {
            textarea.style.height = "auto";
            textarea.style.height = textarea.scrollHeight + "px";
        });
    });

    // Save / Swap / Clear / Delete API Key listeners
    const saveApiKeyBtn = document.getElementById("save-api-key-btn");
    if (saveApiKeyBtn) saveApiKeyBtn.addEventListener("click", handleSaveApiKey);

    const clearApiKeyBtn = document.getElementById("clear-api-key-btn");
    if (clearApiKeyBtn) clearApiKeyBtn.addEventListener("click", handleClearApiKey);

    const vaultKeySelect = document.getElementById("campaign-vault-key-select");
    if (vaultKeySelect) vaultKeySelect.addEventListener("change", handleSelectVaultKey);

    const deleteVaultKeyBtn = document.getElementById("delete-vault-key-btn");
    if (deleteVaultKeyBtn) deleteVaultKeyBtn.addEventListener("click", handleDeleteVaultKey);

    const quitServerBtn = document.getElementById("quit-server-btn");
    if (quitServerBtn) quitServerBtn.addEventListener("click", handleQuitServer);

    // Save Campaign Settings button listener
    const saveSettingsBtn = document.getElementById("save-campaign-settings-btn");
    if (saveSettingsBtn) {
        saveSettingsBtn.addEventListener("click", handleSaveCampaignSettings);
    }

    // Toggle collapsible panels for chat tabs
    document.querySelectorAll(".toggle-tools-btn, .toggle-outputs-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const target = e.currentTarget.getAttribute("data-target");
            const grid = document.querySelector(`#tab-${target} .grid-2-col`);
            if (grid) {
                const isCollapsed = grid.classList.toggle("right-collapsed");
                e.currentTarget.textContent = isCollapsed ? "Expand Tools" : "Collapse Tools";
            }
        });
    });

    // Session Recaps Editor Modal Open/Close
    const sessionEditorModal = document.getElementById("session-editor-modal");
    const openRecapEditorBtn = document.getElementById("open-recap-editor-modal-btn");
    if (openRecapEditorBtn && sessionEditorModal) {
        openRecapEditorBtn.addEventListener("click", () => {
            sessionEditorModal.classList.add("active");
            if (currentCampaignId) {
                populateSessionEditorDropdown(currentCampaignId);
            }
        });
    }
    const memoryOpenRecapModalBtn = document.getElementById("memory-open-recap-modal-btn");
    if (memoryOpenRecapModalBtn && sessionEditorModal) {
        memoryOpenRecapModalBtn.addEventListener("click", () => {
            sessionEditorModal.classList.add("active");
            if (currentCampaignId) {
                populateSessionEditorDropdown(currentCampaignId);
            }
        });
    }
    const closeRecapEditorBtn = document.getElementById("close-session-editor-modal-btn");
    if (closeRecapEditorBtn && sessionEditorModal) {
        closeRecapEditorBtn.addEventListener("click", () => {
            sessionEditorModal.classList.remove("active");
        });
    }
    const cancelRecapEditorBtn = document.getElementById("cancel-session-editor-modal-btn");
    if (cancelRecapEditorBtn && sessionEditorModal) {
        cancelRecapEditorBtn.addEventListener("click", () => {
            sessionEditorModal.classList.remove("active");
        });
    }
    // session-editor-modal Escape dismissal handled by global ModalManager.closeTopmost()
    const openSessionLoreReviewBtn = document.getElementById("open-session-lore-review-btn");
    if (openSessionLoreReviewBtn) {
        openSessionLoreReviewBtn.addEventListener("click", async () => {
            if (currentCampaignId) {
                await checkPendingLoreProposals(currentCampaignId);
            }
            openLoreProposalsModal();
        });
    }
    const rescanSessionLoreBtn = document.getElementById("rescan-session-lore-btn");
    if (rescanSessionLoreBtn) {
        rescanSessionLoreBtn.addEventListener("click", handleRescanSessionLore);
    }

    // Bestiary Modal & Filter Listeners
    const openAddMonsterBtn = document.getElementById("open-add-monster-modal-btn");
    if (openAddMonsterBtn) {
        openAddMonsterBtn.addEventListener("click", openAddMonsterModal);
    }
    const closeMonsterModalBtn = document.getElementById("close-monster-editor-modal-btn");
    if (closeMonsterModalBtn) {
        closeMonsterModalBtn.addEventListener("click", () => {
            document.getElementById("monster-editor-modal").classList.remove("active");
        });
    }
    const cancelMonsterBtn = document.getElementById("cancel-monster-edit-btn");
    if (cancelMonsterBtn) {
        cancelMonsterBtn.addEventListener("click", () => {
            document.getElementById("monster-editor-modal").classList.remove("active");
        });
    }
    const saveMonsterBtn = document.getElementById("save-monster-edit-btn");
    if (saveMonsterBtn) {
        saveMonsterBtn.addEventListener("click", saveMonsterFromModal);
    }
    const deleteMonsterBtn = document.getElementById("delete-monster-btn");
    if (deleteMonsterBtn) {
        deleteMonsterBtn.addEventListener("click", () => {
            const entityId = document.getElementById("edit-monster-id")?.value;
            const name = document.getElementById("edit-monster-name")?.value;
            if (entityId) {
                openDeleteCreatureModal(entityId, name);
            }
        });
    }

    const closeDelCreatureBtn = document.getElementById("close-delete-creature-modal");
    if (closeDelCreatureBtn) closeDelCreatureBtn.addEventListener("click", closeDeleteCreatureModal);
    const cancelDelCreatureBtn = document.getElementById("cancel-delete-creature-btn");
    if (cancelDelCreatureBtn) cancelDelCreatureBtn.addEventListener("click", closeDeleteCreatureModal);
    const confirmDelCreatureBtn = document.getElementById("confirm-delete-creature-btn");
    if (confirmDelCreatureBtn) confirmDelCreatureBtn.addEventListener("click", handleConfirmDeleteCreature);
    // delete-creature-modal dismissals handled via close/cancel buttons and Escape key

    const testCloudBtn = document.getElementById("test-cloud-storage-btn");
    if (testCloudBtn) testCloudBtn.addEventListener("click", handleTestCloudStorage);

    const saveCloudBtn = document.getElementById("save-cloud-storage-btn");
    if (saveCloudBtn) saveCloudBtn.addEventListener("click", handleSaveCloudStorage);

    const cloudProviderSelect = document.getElementById("cloud-provider-select");
    if (cloudProviderSelect) cloudProviderSelect.addEventListener("change", handleCloudProviderChange);

    document.querySelectorAll('input[name="cloud-auth-mode"]').forEach(radio => {
        radio.addEventListener("change", () => {
            const customContainer = document.getElementById("cloud-custom-keys-container");
            if (customContainer) {
                customContainer.style.display = radio.value === "custom" && radio.checked ? "flex" : "none";
            }
        });
    });

    const convertMonsterBtn = document.getElementById("convert-monster-btn");
    if (convertMonsterBtn) {
        convertMonsterBtn.addEventListener("click", convertMonsterCategory);
    }

    const openRecapLoreBtn = document.getElementById("open-recap-lore-proposals-btn");
    if (openRecapLoreBtn) {
        openRecapLoreBtn.addEventListener("click", openLoreProposalsModal);
    }
    const openMemoryLoreBtn = document.getElementById("open-memory-lore-proposals-btn");
    if (openMemoryLoreBtn) {
        openMemoryLoreBtn.addEventListener("click", openLoreProposalsModal);
    }
    const closeLoreModalBtn = document.getElementById("close-lore-proposal-modal-btn");
    if (closeLoreModalBtn) {
        closeLoreModalBtn.addEventListener("click", () => {
            if (typeof syncFullReviewToSessionEditor === "function") syncFullReviewToSessionEditor();
            activeScannedDocContext = null;
            document.getElementById("lore-proposal-modal").classList.remove("active");
        });
    }
    const cancelLoreBtn = document.getElementById("cancel-lore-proposal-btn");
    if (cancelLoreBtn) {
        cancelLoreBtn.addEventListener("click", () => {
            if (typeof syncFullReviewToSessionEditor === "function") syncFullReviewToSessionEditor();
            activeScannedDocContext = null;
            document.getElementById("lore-proposal-modal").classList.remove("active");
        });
    }
    const applyLoreBtn = document.getElementById("apply-selected-lore-proposals-btn");
    if (applyLoreBtn) {
        applyLoreBtn.addEventListener("click", applySelectedLoreProposals);
    }
    const dismissLoreBtn = document.getElementById("dismiss-all-lore-proposals-btn");
    if (dismissLoreBtn) {
        dismissLoreBtn.addEventListener("click", dismissAllLoreProposals);
    }

    setupMemoryDashboardControls();

    const bestiarySearch = document.getElementById("bestiary-search-input");
    if (bestiarySearch) {
        bestiarySearch.addEventListener("input", () => {
            if (currentCampaignId) renderCachedBestiary();
        });
    }
    const bestiaryCrFilter = document.getElementById("bestiary-cr-filter");
    if (bestiaryCrFilter) {
        bestiaryCrFilter.addEventListener("change", () => {
            if (currentCampaignId) renderCachedBestiary();
        });
    }

    const artistMonsterSelect = document.getElementById("artist-monster-select");
    if (artistMonsterSelect) {
        artistMonsterSelect.addEventListener("change", handleArtistMonsterSelect);
    }

    const artistSubjectType = document.getElementById("artist-subject-type");
    if (artistSubjectType) {
        artistSubjectType.addEventListener("change", () => {
            populateArtistMonsterDropdown();
            const select = document.getElementById("artist-monster-select");
            if (select) {
                select.value = "";
                handleArtistMonsterSelect({ target: select });
            }
        });
    }

    const vttSearchInput = document.getElementById("vtt-assets-search-input");
    if (vttSearchInput) {
        vttSearchInput.addEventListener("input", () => {
            renderCachedVttAssets();
        });
    }

    const vttTypeFilter = document.getElementById("vtt-assets-type-filter");
    if (vttTypeFilter) {
        vttTypeFilter.addEventListener("change", () => {
            renderCachedVttAssets();
        });
    }

    // Player Party Characters Modal Listeners
    const addPlayerBtn = document.getElementById("add-player-btn");
    if (addPlayerBtn) addPlayerBtn.addEventListener("click", openAddPlayerModal);

    // Import / Update Player Character Sheet Modal Listeners
    const importSheetBtn = document.getElementById("import-player-sheet-btn");
    const importSheetModal = document.getElementById("import-player-sheet-modal");
    const closeImportSheetX = document.getElementById("close-import-player-sheet-x");
    const cancelImportSheetBtn = document.getElementById("cancel-import-player-sheet-btn");
    const importSheetFileInput = document.getElementById("import-player-sheet-file");
    const importSheetStatus = document.getElementById("import-player-sheet-status");
    const importSheetPreview = document.getElementById("import-player-sheet-preview");
    const importSheetConfirmBtn = document.getElementById("import-player-sheet-confirm-btn");
    let pendingImportedPlayers = [];

    const resetImportSheetModal = () => {
        pendingImportedPlayers = [];
        if (importSheetFileInput) importSheetFileInput.value = "";
        if (importSheetPreview) importSheetPreview.innerHTML = "";
        if (importSheetStatus) {
            importSheetStatus.style.display = "none";
            importSheetStatus.textContent = "";
        }
        if (importSheetConfirmBtn) importSheetConfirmBtn.disabled = true;
    };

    const renderImportSheetPreview = (players) => {
        if (!importSheetPreview) return;
        importSheetPreview.innerHTML = "";
        players.forEach((p, idx) => {
            const isUpdate = p.match_action === "update";
            const badgeColor = isUpdate ? "#60a5fa" : "#81c784";
            const badgeBg = isUpdate ? "rgba(59, 130, 246, 0.15)" : "rgba(76, 175, 80, 0.15)";
            const badgeText = isUpdate ? "UPDATE EXISTING" : "NEW PC";
            const card = document.createElement("div");
            card.className = "import-sheet-preview-card";
            card.dataset.index = String(idx);
            card.style.cssText = "background: var(--bg-darker); border: 1px solid var(--border-color); border-radius: 5px; padding: 8px 10px; display: flex; flex-direction: column; gap: 6px;";
            card.innerHTML = `
                <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px;">
                    <strong style="font-size: 0.82rem; color: var(--accent-gold);">${escapeHtml(p.character_name || "Character")}</strong>
                    <span style="font-size: 0.65rem; padding: 2px 6px; border-radius: 3px; background: ${badgeBg}; color: ${badgeColor}; border: 1px solid ${badgeColor}; font-weight: 700;">${badgeText}</span>
                </div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 6px;">
                    <input type="text" class="import-pc-name" value="${escapeHtml(p.character_name || "")}" placeholder="Character Name" style="font-size: 0.76rem; padding: 4px 7px; background: var(--bg-card); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;" />
                    <input type="text" class="import-pc-race" value="${escapeHtml(p.race || "")}" placeholder="Race / Ancestry" style="font-size: 0.76rem; padding: 4px 7px; background: var(--bg-card); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;" />
                    <input type="text" class="import-pc-class" value="${escapeHtml(p.class_level || "Level 1")}" placeholder="Class & Level" style="font-size: 0.76rem; padding: 4px 7px; background: var(--bg-card); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;" />
                    <input type="text" class="import-pc-subclass" value="${escapeHtml(p.subclasses || "")}" placeholder="Subclass" style="font-size: 0.76rem; padding: 4px 7px; background: var(--bg-card); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;" />
                </div>
                <div style="display: flex; gap: 6px; align-items: center;">
                    <label style="font-size: 0.72rem; color: var(--color-text-muted);">Gold (gp):</label>
                    <input type="number" step="0.01" class="import-pc-gold" value="${Number(p.gold || 0)}" style="width: 90px; font-size: 0.76rem; padding: 4px 7px; background: var(--bg-card); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;" />
                    <span style="font-size: 0.7rem; color: var(--color-text-muted); margin-left: auto;">${(p.inventory || []).length} inventory item(s)</span>
                </div>
            `;
            importSheetPreview.appendChild(card);
        });
    };

    if (importSheetBtn && importSheetModal) {
        importSheetBtn.addEventListener("click", () => {
            if (!currentCampaignId) {
                alert("Please select or create a campaign first.");
                return;
            }
            resetImportSheetModal();
            importSheetModal.classList.add("active");
        });
    }
    if (closeImportSheetX && importSheetModal) {
        closeImportSheetX.addEventListener("click", () => importSheetModal.classList.remove("active"));
    }
    if (cancelImportSheetBtn && importSheetModal) {
        cancelImportSheetBtn.addEventListener("click", () => importSheetModal.classList.remove("active"));
    }
    if (importSheetFileInput) {
        importSheetFileInput.addEventListener("change", async () => {
            const file = importSheetFileInput.files?.[0];
            if (!file || !currentCampaignId) return;
            pendingImportedPlayers = [];
            if (importSheetPreview) importSheetPreview.innerHTML = "";
            if (importSheetConfirmBtn) importSheetConfirmBtn.disabled = true;
            if (importSheetStatus) {
                importSheetStatus.style.display = "block";
                importSheetStatus.style.color = "var(--accent-gold)";
                importSheetStatus.textContent = `⏳ Parsing '${file.name}'...`;
            }
            const formData = new FormData();
            formData.append("file", file);
            formData.append("dry_run", "true");
            formData.append("update_existing", "true");
            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/players/import-sheet`, {
                    method: "POST",
                    body: formData
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    if (importSheetStatus) {
                        importSheetStatus.style.color = "#f87171";
                        importSheetStatus.textContent = `❌ ${data.detail || "Failed to parse character sheet."}`;
                    }
                    return;
                }
                pendingImportedPlayers = data.players || [];
                renderImportSheetPreview(pendingImportedPlayers);
                if (importSheetStatus) {
                    importSheetStatus.style.color = "#81c784";
                    importSheetStatus.textContent = `✅ Ready to import ${pendingImportedPlayers.length} character(s). Review fields below and confirm.`;
                }
                if (importSheetConfirmBtn) importSheetConfirmBtn.disabled = pendingImportedPlayers.length === 0;
            } catch (err) {
                if (importSheetStatus) {
                    importSheetStatus.style.color = "#f87171";
                    importSheetStatus.textContent = `❌ Error: ${err.message}`;
                }
            }
        });
    }
    if (importSheetConfirmBtn) {
        importSheetConfirmBtn.addEventListener("click", async () => {
            if (!currentCampaignId || pendingImportedPlayers.length === 0) return;
            const cards = importSheetPreview ? Array.from(importSheetPreview.querySelectorAll(".import-sheet-preview-card")) : [];
            const payloadPlayers = pendingImportedPlayers.map((orig, idx) => {
                const card = cards[idx];
                if (!card) return orig;
                return {
                    character_name: card.querySelector(".import-pc-name")?.value?.trim() || orig.character_name,
                    race: card.querySelector(".import-pc-race")?.value?.trim() ?? orig.race ?? "",
                    class_level: card.querySelector(".import-pc-class")?.value?.trim() || orig.class_level || "Level 1",
                    subclasses: card.querySelector(".import-pc-subclass")?.value?.trim() ?? orig.subclasses ?? "",
                    discord_handle: orig.discord_handle || "",
                    gold: parseFloat(card.querySelector(".import-pc-gold")?.value || orig.gold || 0) || 0,
                    inventory: orig.inventory || [],
                    dossier_notes: orig.dossier_notes || ""
                };
            });
            importSheetConfirmBtn.disabled = true;
            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/players/import-json`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ players: payloadPlayers, update_existing: true })
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) {
                    if (importSheetStatus) {
                        importSheetStatus.style.color = "#f87171";
                        importSheetStatus.textContent = `❌ ${data.detail || "Failed to save characters."}`;
                    }
                    importSheetConfirmBtn.disabled = false;
                    return;
                }
                showGlobalToast(`Imported characters: ${data.created || 0} added, ${data.updated || 0} updated.`, "success", 3500);
                if (importSheetModal) importSheetModal.classList.remove("active");
                resetImportSheetModal();
                await loadCampaignMemory(currentCampaignId);
            } catch (err) {
                if (importSheetStatus) {
                    importSheetStatus.style.color = "#f87171";
                    importSheetStatus.textContent = `❌ Network error: ${err.message}`;
                }
                importSheetConfirmBtn.disabled = false;
            }
        });
    }

    // Major Campaign Info Modal Listeners
    const addMajorInfoBtn = document.getElementById("add-major-info-btn");
    if (addMajorInfoBtn) addMajorInfoBtn.addEventListener("click", openAddMajorInfoModal);
    const closeMajorInfoX = document.getElementById("close-major-info-modal-x");
    if (closeMajorInfoX) closeMajorInfoX.addEventListener("click", () => document.getElementById("major-info-modal").classList.remove("active"));
    const cancelMajorInfoBtn = document.getElementById("cancel-major-info-modal-btn");
    if (cancelMajorInfoBtn) cancelMajorInfoBtn.addEventListener("click", () => document.getElementById("major-info-modal").classList.remove("active"));
    const saveMajorInfoBtn = document.getElementById("save-major-info-modal-btn");
    if (saveMajorInfoBtn) saveMajorInfoBtn.addEventListener("click", saveMajorInfoFromModal);
    const deleteMajorInfoBtn = document.getElementById("delete-major-info-btn");
    if (deleteMajorInfoBtn) deleteMajorInfoBtn.addEventListener("click", deleteMajorInfoFromModal);

    // Local Plugin (.zip) Installer Modal Listeners
    const openInstallPluginBtn = document.getElementById("open-install-plugin-modal-btn");
    const installPluginModal = document.getElementById("install-plugin-modal");
    const closeInstallPluginX = document.getElementById("close-install-plugin-x");
    const cancelInstallPluginBtn = document.getElementById("cancel-install-plugin-btn");
    const installPluginFileInput = document.getElementById("install-plugin-file-input");
    const installPluginAckCheckbox = document.getElementById("install-plugin-ack-checkbox");
    const submitInstallPluginBtn = document.getElementById("submit-install-plugin-btn");
    const installPluginStatus = document.getElementById("install-plugin-status");

    if (openInstallPluginBtn && installPluginModal) {
        openInstallPluginBtn.addEventListener("click", () => {
            if (installPluginFileInput) installPluginFileInput.value = "";
            if (installPluginAckCheckbox) installPluginAckCheckbox.checked = false;
            if (submitInstallPluginBtn) submitInstallPluginBtn.disabled = true;
            if (installPluginStatus) {
                installPluginStatus.style.display = "none";
                installPluginStatus.textContent = "";
            }
            installPluginModal.classList.add("active");
        });
    }
    if (closeInstallPluginX && installPluginModal) {
        closeInstallPluginX.addEventListener("click", () => installPluginModal.classList.remove("active"));
    }
    if (cancelInstallPluginBtn && installPluginModal) {
        cancelInstallPluginBtn.addEventListener("click", () => installPluginModal.classList.remove("active"));
    }
    if (installPluginAckCheckbox && submitInstallPluginBtn) {
        installPluginAckCheckbox.addEventListener("change", (e) => {
            submitInstallPluginBtn.disabled = !e.target.checked;
        });
    }
    if (submitInstallPluginBtn) {
        submitInstallPluginBtn.addEventListener("click", async () => {
            const file = installPluginFileInput?.files?.[0];
            if (!file) {
                alert("Please select a .zip plugin archive first.");
                return;
            }
            if (!installPluginAckCheckbox?.checked) {
                alert("Please acknowledge the third-party code warning first.");
                return;
            }
            submitInstallPluginBtn.disabled = true;
            if (installPluginStatus) {
                installPluginStatus.style.display = "block";
                installPluginStatus.style.color = "var(--accent-gold)";
                installPluginStatus.textContent = "⏳ Validating archive and installing plugin...";
            }
            const formData = new FormData();
            formData.append("file", file);
            formData.append("acknowledged_warning", "true");
            try {
                const res = await fetch("/api/plugins/install", { method: "POST", body: formData });
                const data = await res.json().catch(() => ({}));
                if (res.ok) {
                    if (installPluginStatus) {
                        installPluginStatus.style.color = "var(--accent-green)";
                        const disabledHint = data.plugins_disabled ? " (Note: plugins are currently disabled via GM_ASSISTANT_DISABLE_PLUGINS=1.)" : "";
                        installPluginStatus.textContent = `✅ Installed '${data.plugin_id}'. Restart TTRPG GM Assistant to activate it.${disabledHint}`;
                    }
                    await loadSettingsPluginsList();
                } else {
                    if (installPluginStatus) {
                        installPluginStatus.style.color = "#f87171";
                        installPluginStatus.textContent = `❌ ${data.detail || "Plugin install failed."}`;
                    }
                }
            } catch (err) {
                if (installPluginStatus) {
                    installPluginStatus.style.color = "#f87171";
                    installPluginStatus.textContent = `❌ Network error: ${err.message}`;
                }
            } finally {
                submitInstallPluginBtn.disabled = !(installPluginAckCheckbox && installPluginAckCheckbox.checked);
            }
        });
    }

    // Campaign Document Modal Listeners
    const addDocBtn = document.getElementById("add-campaign-doc-btn");
    if (addDocBtn) addDocBtn.addEventListener("click", openAddCampaignDocModal);
    const closeDocX = document.getElementById("close-add-doc-x");
    if (closeDocX) closeDocX.addEventListener("click", () => document.getElementById("add-campaign-doc-modal").classList.remove("active"));
    const cancelDocBtn = document.getElementById("cancel-add-doc-btn");
    if (cancelDocBtn) cancelDocBtn.addEventListener("click", () => document.getElementById("add-campaign-doc-modal").classList.remove("active"));
    const saveDocBtn = document.getElementById("save-add-doc-btn");
    if (saveDocBtn) saveDocBtn.addEventListener("click", saveCampaignDocFromModal);

    // Location / Story Node & Party Asset Modal Listeners
    const addStoryNodeBtn = document.getElementById("add-story-node-btn");
    if (addStoryNodeBtn) addStoryNodeBtn.addEventListener("click", openAddStoryNodeModal);
    const addPartyAssetBtn = document.getElementById("add-party-asset-btn");
    if (addPartyAssetBtn) addPartyAssetBtn.addEventListener("click", openAddPartyAssetModal);
    const addPartyStashBtn = document.getElementById("add-party-stash-btn");
    if (addPartyStashBtn) addPartyStashBtn.addEventListener("click", openPartyStashModal);
    const closeStoryNodeX = document.getElementById("close-story-node-modal-x");
    if (closeStoryNodeX) closeStoryNodeX.addEventListener("click", () => document.getElementById("story-node-modal").classList.remove("active"));
    const cancelStoryNodeBtn = document.getElementById("cancel-story-node-modal-btn");
    if (cancelStoryNodeBtn) cancelStoryNodeBtn.addEventListener("click", () => document.getElementById("story-node-modal").classList.remove("active"));
    const saveStoryNodeBtn = document.getElementById("save-story-node-modal-btn");
    if (saveStoryNodeBtn) saveStoryNodeBtn.addEventListener("click", saveStoryNodeFromModal);
    const deleteStoryNodeBtn = document.getElementById("delete-story-node-btn");
    if (deleteStoryNodeBtn) deleteStoryNodeBtn.addEventListener("click", deleteStoryNodeFromModal);

    const closePlayerX = document.getElementById("close-player-modal-x");
    if (closePlayerX) {
        closePlayerX.addEventListener("click", () => {
            document.getElementById("player-edit-modal").classList.remove("active");
        });
    }
    const cancelPlayerBtn = document.getElementById("cancel-player-edit-btn");
    if (cancelPlayerBtn) {
        cancelPlayerBtn.addEventListener("click", () => {
            document.getElementById("player-edit-modal").classList.remove("active");
        });
    }
    const savePlayerBtn = document.getElementById("save-player-edit-btn");
    if (savePlayerBtn) savePlayerBtn.addEventListener("click", savePlayerFromModal);
    
    const deletePlayerBtn = document.getElementById("delete-player-btn");
    if (deletePlayerBtn) deletePlayerBtn.addEventListener("click", deletePlayerFromModal);

    const addCompanionBtn = document.getElementById("add-companion-btn");
    if (addCompanionBtn) addCompanionBtn.addEventListener("click", openAddCompanionModal);

    const closeCompanionX = document.getElementById("close-companion-modal-x");
    if (closeCompanionX) {
        closeCompanionX.addEventListener("click", () => {
            document.getElementById("companion-edit-modal").classList.remove("active");
        });
    }
    const cancelCompanionBtn = document.getElementById("cancel-companion-edit-btn");
    if (cancelCompanionBtn) {
        cancelCompanionBtn.addEventListener("click", () => {
            document.getElementById("companion-edit-modal").classList.remove("active");
        });
    }
    const saveCompanionBtn = document.getElementById("save-companion-edit-btn");
    if (saveCompanionBtn) saveCompanionBtn.addEventListener("click", saveCompanionFromModal);
    
    const deleteCompanionBtn = document.getElementById("delete-companion-btn");
    if (deleteCompanionBtn) deleteCompanionBtn.addEventListener("click", deleteCompanionFromModal);

    // Attach button click listeners to trigger hidden inputs
    document.querySelectorAll(".chat-attach-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const agent = e.currentTarget.getAttribute("data-agent");
            document.getElementById(`chat-file-input-${agent}`).click();
        });
    });

    // File input change listeners
    document.querySelectorAll(".chat-container input[type='file']").forEach(input => {
        input.addEventListener("change", async (e) => {
            const agent = e.target.id.replace("chat-file-input-", "");
            if (e.target.files && e.target.files.length > 0) {
                for (const file of Array.from(e.target.files)) {
                    await uploadChatFile(file, agent);
                }
            }
            e.target.value = "";
        });
    });

    // Drag-and-drop & paste event listeners on chatbot textareas
    ["loremaster", "the_smith", "the_artist"].forEach(agentName => {
        const textarea = document.getElementById(`chat-input-${agentName}`);
        if (textarea) {
            // Paste (Ctrl+V)
            textarea.addEventListener("paste", async (e) => {
                const items = e.clipboardData ? e.clipboardData.items : null;
                if (!items) return;
                let hasFiles = false;
                for (let i = 0; i < items.length; i++) {
                    if (items[i].kind === "file") {
                        const file = items[i].getAsFile();
                        if (file) {
                            hasFiles = true;
                            await uploadChatFile(file, agentName);
                        }
                    }
                }
                if (hasFiles) {
                    e.preventDefault();
                }
            });

            // Drag & Drop
            textarea.addEventListener("dragover", (e) => {
                e.preventDefault();
                textarea.parentElement.style.borderColor = "var(--accent-red)";
            });
            textarea.addEventListener("dragleave", () => {
                textarea.parentElement.style.borderColor = "";
            });
            textarea.addEventListener("drop", async (e) => {
                e.preventDefault();
                textarea.parentElement.style.borderColor = "";
                if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                    for (const file of Array.from(e.dataTransfer.files)) {
                        await uploadChatFile(file, agentName);
                    }
                }
            });
        }
    });

    // Chat message deletion click delegation
    ["loremaster", "the_smith", "the_artist"].forEach(agentName => {
        const container = document.getElementById(`chat-messages-${agentName}`);
        if (container) {
            container.addEventListener("click", async (e) => {
                if (e.target.classList.contains("delete-msg-btn")) {
                    const msgId = e.target.getAttribute("data-msg-id");
                    if (!msgId) {
                        // If it's a transient error bubble (no ID), just remove it from screen
                        e.target.closest(".chat-bubble").remove();
                        return;
                    }
                    if (confirm("Delete this message? This will permanently remove it from the campaign records.")) {
                        try {
                            const res = await fetch(`/api/chat/message/${msgId}`, { method: "DELETE" });
                            if (res.ok) {
                                loadChatHistory(currentCampaignId, agentName);
                                loadCampaignMemory(currentCampaignId);
                            } else {
                                alert("Failed to delete message.");
                            }
                        } catch (err) {
                            console.error("Error deleting message:", err);
                        }
                    }
                }
            });
        }
    });

    // Register Forge input listeners for auto-save syncing
    const monsterName = document.getElementById("monster-name");
    const monsterCr = document.getElementById("monster-cr");
    const monsterDesc = document.getElementById("monster-description");
    
    if (monsterName) monsterName.addEventListener("input", syncForgeWorkspaceState);
    if (monsterCr) monsterCr.addEventListener("change", syncForgeWorkspaceState);
    if (monsterDesc) monsterDesc.addEventListener("input", syncForgeWorkspaceState);

    // Delegated Listener for Campaign Memory Major Star Toggles
    document.addEventListener("click", async (e) => {
        const star = e.target.closest(".major-toggle-star");
        if (!star) return;

        e.preventDefault();
        e.stopPropagation();

        const id = star.getAttribute("data-id");
        const type = star.getAttribute("data-type");
        const isMajor = star.getAttribute("data-val") === "true";

        if (!id || !type) return;

        // Prevent duplicate clicks while request is in flight
        star.style.pointerEvents = "none";

        try {
            const res = await fetch(`/api/${type}/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ is_major: !isMajor })
            });

            if (res.ok) {
                if (currentCampaignId) {
                    await loadCampaignMemory(currentCampaignId);
                    if (typeof loadCachedBestiary === "function") {
                        await loadCachedBestiary(currentCampaignId);
                    }
                }
            } else {
                console.error("Failed to toggle major status. Status:", res.status);
                star.style.pointerEvents = "auto";
            }
        } catch (err) {
            console.error("Error toggling major status:", err);
            star.style.pointerEvents = "auto";
        }
    });
}

// Global debounced forge workspace state syncing
let syncTimeout = null;
function syncForgeWorkspaceState() {
    if (!currentCampaignId) return;
    if (syncTimeout) clearTimeout(syncTimeout);
    
    syncTimeout = setTimeout(async () => {
        const name = document.getElementById("monster-name").value.trim();
        const cr = document.getElementById("monster-cr").value;
        const desc = document.getElementById("monster-description").value.trim();
        const vtt = document.getElementById("vtt-markdown-output").textContent;
        
        try {
            await fetch("/api/mechanics/monsters/sync", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    campaign_id: currentCampaignId,
                    name: name,
                    cr: cr,
                    description: desc,
                    vtt_markdown: vtt
                })
            });
        } catch (err) {
            console.error("Error syncing forge workspace:", err);
        }
    }, 800);
}

// 6. Action Handlers

// A. Create Campaign
async function handleCreateCampaign() {
    const input = document.getElementById("new-campaign-name");
    const name = input ? input.value.trim() : "";
    if (!name) return alert("Please enter a campaign name.");

    const btn = document.getElementById("create-campaign-btn");
    const originalText = btn ? btn.innerHTML : "➕ Create Campaign";

    const rulesetSelect = document.getElementById("new-campaign-ruleset");
    const customRulesetInput = document.getElementById("new-campaign-custom-ruleset");

    let ruleset = "5e (2024 — SRD 5.2)";
    if (rulesetSelect) {
        if (rulesetSelect.value === "Custom") {
            ruleset = customRulesetInput ? customRulesetInput.value.trim() : "";
            if (!ruleset) return alert("Please enter a custom game system name.");
        } else {
            ruleset = rulesetSelect.value;
        }
    }

    const levelSelect = document.getElementById("new-campaign-level");
    const partyLevel = levelSelect ? levelSelect.value : "Tier 1 (Level 1)";

    try {
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = "⏳ Creating...";
        }

        const res = await fetch("/api/campaigns", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: name, party_level: partyLevel, active_ruleset: ruleset })
        });

        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Failed to create campaign.");
        }
        
        const data = await res.json();
        if (input) input.value = "";
        if (customRulesetInput) customRulesetInput.value = "";
        await loadCampaigns(data.id);
    } catch (err) {
        console.error("Error creating campaign:", err);
        alert(`Failed to create campaign: ${err.message || err}`);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = originalText;
        }
    }
}



// // ============================================================================
// MODULAR AGENT DIRECTIVE STUDIO & BADGE MANAGEMENT
function formatDirectiveContent(text) {
    if (!text) return "";
    let safe = escapeHtml(text);

    // 1. Safe URL auto-linking
    safe = safe.replace(/((?:https?:\/\/|\/static\/)[^\s<]+?)([.,\);]*)(?=\s|$|<)/g, (match, url, punct) => {
        return `<a href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>${punct || ""}`;
    });

    // 2. Bold text formatting
    safe = safe.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

    // 3. Markdown table detection and parsing
    const lines = safe.split("\n");
    const output = [];
    let inTable = false;
    let tableRows = [];

    function renderTable(rows) {
        if (rows.length === 0) return "";
        let html = '<div class="directive-table-wrapper"><table class="directive-embedded-table">';
        let hasHeader = false;

        if (rows.length >= 2 && /^\|[\s-:]+\|/.test(rows[1])) {
            hasHeader = true;
        }

        if (hasHeader) {
            const headerCols = rows[0].split("|").slice(1, -1).map(c => c.trim());
            html += "<thead><tr>";
            headerCols.forEach(col => {
                html += `<th>${col}</th>`;
            });
            html += "</tr></thead><tbody>";

            for (let i = 2; i < rows.length; i++) {
                const cols = rows[i].split("|").slice(1, -1).map(c => c.trim());
                html += "<tr>";
                for (let c = 0; c < headerCols.length; c++) {
                    const cellVal = cols[c] !== undefined ? cols[c] : "";
                    html += `<td>${cellVal}</td>`;
                }
                html += "</tr>";
            }
            html += "</tbody>";
        } else {
            html += "<tbody>";
            rows.forEach(r => {
                const cols = r.split("|").slice(1, -1).map(c => c.trim());
                html += "<tr>";
                cols.forEach(col => {
                    html += `<td>${col}</td>`;
                });
                html += "</tr>";
            });
            html += "</tbody>";
        }

        html += "</table></div>";
        return html;
    }

    for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        const isTableRow = line.trim().startsWith("|") && line.trim().endsWith("|");

        if (isTableRow) {
            inTable = true;
            tableRows.push(line.trim());
        } else {
            if (inTable) {
                output.push(renderTable(tableRows));
                tableRows = [];
                inTable = false;
            }
            output.push(line);
        }
    }

    if (inTable && tableRows.length > 0) {
        output.push(renderTable(tableRows));
    }

    let joined = output.join("<br>");
    joined = joined.replace(/(?:<br>\s*)+(<div class="directive-table-wrapper">)/g, "$1");
    joined = joined.replace(/(<\/div>)(?:\s*<br>)+/g, "$1");
    return joined;
}

function createDirectiveCardElement(b, conflictingGroups = []) {
    const hasConflict = b.is_active && b.conflict_group && conflictingGroups.includes(b.conflict_group);
    const tokenEst = b.token_estimate || Math.ceil((b.content || "").length / 4);
    const isModifiedFromDefault = Boolean(b.default_content && b.content && b.content.trim() !== b.default_content.trim());

    const card = document.createElement("div");
    card.className = `directive-card ${b.is_active ? "active" : ""} ${hasConflict ? "has-conflict" : ""}`;
    card.setAttribute("data-badge-id", b.id);

    let tierLabel = "Ruleset Preset";
    if (b.category === "core") tierLabel = "Core Persona";
    else if (b.category === "custom") tierLabel = "Custom Directive";

    const conflictHtml = b.conflict_group 
        ? `<span style="color: #f59e0b; font-size: 0.68rem;">Group: ${escapeHtml(b.conflict_group)}</span>`
        : "";

    let toggleBtnHtml = "";
    if (b.category === "core") {
        toggleBtnHtml = `<span class="directive-card-toggle-btn core" title="Core persona is always active">● Always Active</span>`;
    } else {
        toggleBtnHtml = `<button type="button" class="directive-card-toggle-btn toggle-badge-btn ${b.is_active ? 'active' : ''}" data-badge-id="${b.id}">${b.is_active ? '✓ Active' : '+ Enable'}</button>`;
    }

    const resetBtnHtml = isModifiedFromDefault
        ? `<button type="button" class="bestiary-btn reset-badge-btn" data-badge-id="${b.id}" data-badge-title="${escapeHtml(b.title)}" title="Revert to baseline template" style="font-size: 0.68rem; padding: 2px 8px; color: #f59e0b; border-color: rgba(245, 158, 11, 0.4); background: rgba(245, 158, 11, 0.08);">↺ Reset</button>`
        : "";

    const deleteBtnHtml = b.category === "custom"
        ? `<button type="button" class="bestiary-btn delete delete-badge-btn" data-badge-id="${b.id}" data-badge-title="${escapeHtml(b.title)}" style="font-size: 0.68rem; padding: 2px 8px; color: #f87171; border-color: rgba(248, 113, 113, 0.4);">&times; Delete</button>`
        : "";

    const contentStr = b.content || "";
    const isLong = contentStr.length > 130 || contentStr.includes("\n");
    const expandBtnHtml = isLong
        ? `<button type="button" class="directive-card-expand-btn">Expand Details ▾</button>`
        : "";

    card.innerHTML = `
        <div>
            <div class="directive-card-header">
                <div class="directive-card-title-wrap">
                    <h4>${escapeHtml(b.title)}</h4>
                    <div class="directive-card-meta">
                        <span class="directive-pill-tag">${escapeHtml(b.system_tag || "Universal")}</span>
                        <span>~${tokenEst} tokens</span>
                        ${conflictHtml}
                    </div>
                </div>
                ${toggleBtnHtml}
            </div>
            <div class="directive-card-body">${formatDirectiveContent(b.content || "")}</div>
            ${expandBtnHtml}
        </div>
        <div class="directive-card-footer">
            <div style="display: flex; align-items: center; gap: 6px;">
                <span>Tier: ${escapeHtml(tierLabel)}</span>
                ${isModifiedFromDefault ? `<span style="font-size: 0.65rem; color: #f59e0b; font-style: italic;">(Edited)</span>` : ""}
            </div>
            <div class="directive-card-actions" style="display: flex; gap: 6px; align-items: center;">
                ${resetBtnHtml}
                <button type="button" class="bestiary-btn edit-badge-btn" data-badge-id="${b.id}" style="font-size: 0.68rem; padding: 2px 8px;">✏️ Edit</button>
                ${deleteBtnHtml}
            </div>
        </div>
    `;

    // Toggle button listener
    const toggleBtn = card.querySelector(".toggle-badge-btn");
    if (toggleBtn) {
        toggleBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            toggleDirectiveBadge(b.id, !b.is_active);
        });
    }

    // Reset button listener
    const resetBtn = card.querySelector(".reset-badge-btn");
    if (resetBtn) {
        resetBtn.addEventListener("click", async (e) => {
            e.stopPropagation();
            if (!currentCampaignId) return;
            if (!confirm(`Revert "${b.title}" back to factory default template?`)) return;
            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/${b.id}/revert`, {
                    method: "POST"
                });
                if (!res.ok) throw new Error("Failed to revert badge.");
                await loadDirectives(currentCampaignId);
            } catch (err) {
                console.error("Error reverting badge:", err);
                alert("Failed to revert directive badge.");
            }
        });
    }

    // Edit button listener
    const editBtn = card.querySelector(".edit-badge-btn");
    if (editBtn) {
        editBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            openEditBadgeModal(b.id);
        });
    }

    // Delete button listener
    const deleteBtn = card.querySelector(".delete-badge-btn");
    if (deleteBtn) {
        deleteBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            deleteCustomDirectiveBadge(b.id, b.title);
        });
    }

    // Expand/collapse button listener
    const expandBtn = card.querySelector(".directive-card-expand-btn");
    if (expandBtn) {
        expandBtn.addEventListener("click", (e) => {
            e.stopPropagation();
            const bodyEl = card.querySelector(".directive-card-body");
            if (bodyEl) {
                const isExpanded = bodyEl.classList.toggle("expanded");
                expandBtn.textContent = isExpanded ? "Collapse ▴" : "Expand Details ▾";
            }
        });
    }

    return card;
}

function renderDirectiveStudio(agentName = currentStudioAgent) {
    currentStudioAgent = agentName || "loremaster";

    // Update active agent tab buttons visual state
    document.querySelectorAll(".directive-agent-tab").forEach(tab => {
        if (tab.getAttribute("data-agent") === currentStudioAgent) {
            tab.classList.add("active");
        } else {
            tab.classList.remove("active");
        }
    });

    // Update active filter pill buttons visual state
    document.querySelectorAll(".directive-cat-pill").forEach(pill => {
        if (pill.getAttribute("data-filter") === currentDirectiveFilter) {
            pill.classList.add("active");
        } else {
            pill.classList.remove("active");
        }
    });

    const cardsContainer = document.getElementById("directive-cards-container");
    const emptyState = document.getElementById("directive-empty-state");
    const tokenLoadText = document.getElementById("directive-token-load-text");
    const tokenLoadBar = document.getElementById("directive-token-load-bar");
    const conflictAlert = document.getElementById("directive-conflict-alert");

    if (!cardsContainer) return;

    // Filter badges for current active studio agent, enforcing ruleset compatibility
    const campSelect = document.getElementById("campaign-select");
    const currentRuleset = campSelect && campSelect.selectedIndex >= 0
        ? campSelect.options[campSelect.selectedIndex]?.getAttribute("data-ruleset") || "D&D 5.5e"
        : "D&D 5.5e";

    const agentBadges = (currentDirectiveBadges || []).filter(b => {
        if (b.agent_name !== currentStudioAgent) return false;
        if (b.category === "ruleset_preset" && !isRulesetCompatible(b.system_tag, currentRuleset)) return false;
        return true;
    });

    // Update category badge counts for this agent
    const countAll = agentBadges.length;
    const countActive = agentBadges.filter(b => b.is_active).length;
    const countCore = agentBadges.filter(b => b.category === "core").length;
    const countRuleset = agentBadges.filter(b => b.category === "ruleset_preset").length;
    const countCustom = agentBadges.filter(b => b.category === "custom").length;

    const elCountAll = document.getElementById("directive-count-all");
    const elCountActive = document.getElementById("directive-count-active");
    const elCountCore = document.getElementById("directive-count-core");
    const elCountRuleset = document.getElementById("directive-count-ruleset");
    const elCountCustom = document.getElementById("directive-count-custom");

    if (elCountAll) elCountAll.textContent = countAll;
    if (elCountActive) elCountActive.textContent = countActive;
    if (elCountCore) elCountCore.textContent = countCore;
    if (elCountRuleset) elCountRuleset.textContent = countRuleset;
    if (elCountCustom) elCountCustom.textContent = countCustom;

    // Conflict detection across active badges in the same conflict group
    const conflictCounts = {};
    agentBadges.filter(b => b.is_active && b.conflict_group).forEach(b => {
        conflictCounts[b.conflict_group] = (conflictCounts[b.conflict_group] || 0) + 1;
    });

    const conflictingGroups = Object.keys(conflictCounts).filter(g => conflictCounts[g] > 1);

    if (conflictAlert) {
        if (conflictingGroups.length > 0) {
            conflictAlert.style.display = "flex";
            conflictAlert.innerHTML = `<span>⚠️ Warning: Contradictory directives active in group(s): <strong>${conflictingGroups.map(escapeHtml).join(", ")}</strong></span>`;
        } else {
            conflictAlert.style.display = "none";
        }
    }

    // Token telemetry calculation
    const activeBadges = agentBadges.filter(b => b.is_active);
    const totalTokens = activeBadges.reduce((sum, b) => sum + (b.token_estimate || Math.ceil((b.content || "").length / 4)), 0);
    const tokenBudget = 2500;
    const tokenPct = Math.min(100, Math.round((totalTokens / tokenBudget) * 100));

    if (tokenLoadText) {
        tokenLoadText.textContent = `${totalTokens} / ${tokenBudget} tokens (~${tokenPct}%)`;
    }
    if (tokenLoadBar) {
        tokenLoadBar.style.width = `${tokenPct}%`;
        if (tokenPct > 85) {
            tokenLoadBar.style.backgroundColor = "#f87171";
        } else if (tokenPct > 60) {
            tokenLoadBar.style.backgroundColor = "var(--accent-gold)";
        } else {
            tokenLoadBar.style.backgroundColor = "var(--accent-green)";
        }
    }

    // Filter by category
    let displayedBadges = agentBadges;
    if (currentDirectiveFilter === "active") {
        displayedBadges = displayedBadges.filter(b => b.is_active);
    } else if (currentDirectiveFilter === "core") {
        displayedBadges = displayedBadges.filter(b => b.category === "core");
    } else if (currentDirectiveFilter === "ruleset") {
        displayedBadges = displayedBadges.filter(b => b.category === "ruleset_preset");
    } else if (currentDirectiveFilter === "custom") {
        displayedBadges = displayedBadges.filter(b => b.category === "custom");
    }

    // Filter by search input
    const searchInput = document.getElementById("directive-search-input");
    const searchQuery = (searchInput ? searchInput.value : "").toLowerCase().trim();
    if (searchQuery) {
        displayedBadges = displayedBadges.filter(b => {
            const titleMatch = (b.title || "").toLowerCase().includes(searchQuery);
            const contentMatch = (b.content || "").toLowerCase().includes(searchQuery);
            const tagMatch = (b.system_tag || "").toLowerCase().includes(searchQuery);
            const groupMatch = (b.conflict_group || "").toLowerCase().includes(searchQuery);
            return titleMatch || contentMatch || tagMatch || groupMatch;
        });
    }

    cardsContainer.innerHTML = "";

    if (displayedBadges.length === 0) {
        if (emptyState) emptyState.style.display = "block";
        return;
    }

    if (emptyState) emptyState.style.display = "none";

    displayedBadges.forEach(b => {
        const card = createDirectiveCardElement(b, conflictingGroups);
        cardsContainer.appendChild(card);
    });
}

// Toggle badge state (auto-swaps conflicting presets silently on backend)
async function toggleDirectiveBadge(badgeId, newActiveState) {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/${badgeId}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_active: newActiveState })
        });
        if (!res.ok) throw new Error("Failed to toggle directive badge.");

        const reloadRes = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges`);
        if (reloadRes.ok) {
            currentDirectiveBadges = await reloadRes.json();
            renderDirectiveStudio(currentStudioAgent);
            updateRecapGeneratorBadgeStatus();

            const reviewModal = document.getElementById("directive-modal");
            if (reviewModal && reviewModal.classList.contains("active")) {
                await renderChatReviewModalContent(currentEditingAgentName || currentStudioAgent);
            }
        }
    } catch (err) {
        console.error("Error toggling directive badge:", err);
    }
}

// Review Directives Modal (Chat header review & quick edit)
let currentEditingAgentName = null;

async function openDirectiveEditorModal(agentName) {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    currentEditingAgentName = agentName;
    const titleEl = document.getElementById("directive-modal-title");
    const formatted = agentName.replace("_", " ").toUpperCase();
    if (titleEl) titleEl.textContent = `Agent Directives - The ${formatted}`;

    const modal = document.getElementById("directive-modal");
    if (modal) modal.classList.add("active");

    await renderChatReviewModalContent(agentName);
}

async function renderChatReviewModalContent(agentName) {
    const cardsList = document.getElementById("modal-directive-cards-list");
    const textareaEl = document.getElementById("directive-modal-textarea");
    const tokenEstEl = document.getElementById("modal-directive-token-estimate");
    const countsEl = document.getElementById("modal-directive-counts");

    if (textareaEl) textareaEl.value = "Assembling compiled directives...";
    if (tokenEstEl) tokenEstEl.textContent = "Calculating...";
    if (countsEl) countsEl.textContent = "";

    if (!currentDirectiveBadges || currentDirectiveBadges.length === 0) {
        try {
            const bRes = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges`);
            if (bRes.ok) currentDirectiveBadges = await bRes.json();
        } catch (e) {
            console.error("Failed to load badges:", e);
        }
    }

    const agentBadges = (currentDirectiveBadges || []).filter(b => b.agent_name === agentName);

    // Conflict groups detection
    const activeGroups = agentBadges.filter(b => b.is_active && b.conflict_group).map(b => b.conflict_group);
    const conflictingGroups = activeGroups.filter((item, index) => activeGroups.indexOf(item) !== index);

    // Sort: Core persona first, then active rulesets/custom, then inactive
    agentBadges.sort((a, b) => {
        if (a.category === "core") return -1;
        if (b.category === "core") return 1;
        if (a.is_active && !b.is_active) return -1;
        if (!a.is_active && b.is_active) return 1;
        return (a.sort_order || 0) - (b.sort_order || 0);
    });

    const activeCount = agentBadges.filter(b => b.is_active).length;
    if (countsEl) countsEl.textContent = `${activeCount} Active / ${agentBadges.length} Total`;

    if (cardsList) {
        cardsList.innerHTML = "";
        if (agentBadges.length === 0) {
            cardsList.innerHTML = `<div style="text-align: center; padding: 25px; color: var(--color-text-muted); font-size: 0.85rem;">No directive badges configured for this agent yet.</div>`;
        } else {
            agentBadges.forEach(b => {
                const card = createDirectiveCardElement(b, conflictingGroups);
                cardsList.appendChild(card);
            });
        }
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/compiled/${agentName}`);
        if (res.ok) {
            const data = await res.json();
            if (textareaEl) textareaEl.value = data.compiled_prompt;
            if (tokenEstEl) tokenEstEl.textContent = `~${data.token_count} tokens (${data.active_badge_count} active)`;
        }
    } catch (err) {
        console.error("Error fetching compiled directives:", err);
        if (textareaEl) textareaEl.value = "Failed to assemble compiled directives.";
    }
}

// Edit Badge Modal
function openEditBadgeModal(badgeId) {
    const badge = (currentDirectiveBadges || []).find(b => b.id === badgeId);
    if (!badge) return;

    currentEditingBadgeId = badgeId;
    const titleInput = document.getElementById("edit-badge-title");
    const tagInput = document.getElementById("edit-badge-tag");
    const conflictInput = document.getElementById("edit-badge-conflict-group");
    const contentInput = document.getElementById("edit-badge-content");
    const revertBtn = document.getElementById("revert-badge-btn");

    if (titleInput) titleInput.value = badge.title;
    if (tagInput) tagInput.value = badge.system_tag || "";
    if (conflictInput) conflictInput.value = badge.conflict_group || "";
    if (contentInput) contentInput.value = badge.content;

    if (revertBtn) {
        if (badge.default_content && badge.default_content.trim() !== badge.content.trim()) {
            revertBtn.style.display = "inline-block";
        } else {
            revertBtn.style.display = "none";
        }
    }

    const modal = document.getElementById("edit-badge-modal");
    if (modal) modal.classList.add("active");
}

async function saveBadgeFromModal() {
    if (!currentCampaignId || !currentEditingBadgeId) return;

    const title = (document.getElementById("edit-badge-title")?.value || "").trim();
    const system_tag = (document.getElementById("edit-badge-tag")?.value || "").trim() || "Universal";
    const conflict_group = (document.getElementById("edit-badge-conflict-group")?.value || "").trim() || null;
    const content = (document.getElementById("edit-badge-content")?.value || "").trim();

    if (!title || !content) {
        return alert("Badge title and instruction content are required.");
    }

    const btn = document.getElementById("save-badge-modal-btn");
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Saving...";
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/${currentEditingBadgeId}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title, system_tag, conflict_group, content })
        });
        if (!res.ok) throw new Error("Failed to save badge.");

        document.getElementById("edit-badge-modal")?.classList.remove("active");
        await loadDirectives(currentCampaignId);
    } catch (err) {
        console.error("Error saving badge:", err);
        alert("Failed to save directive badge.");
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = "Save Changes";
        }
    }
}

async function revertBadgeFromModal() {
    if (!currentCampaignId || !currentEditingBadgeId) return;
    if (!confirm("Revert this directive badge back to factory default template?")) return;

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/${currentEditingBadgeId}/revert`, {
            method: "POST"
        });
        if (!res.ok) throw new Error("Failed to revert badge.");

        document.getElementById("edit-badge-modal")?.classList.remove("active");
        await loadDirectives(currentCampaignId);
    } catch (err) {
        console.error("Error reverting badge:", err);
        alert("Failed to revert directive badge.");
    }
}

// Create Custom Badge Modal
function openCreateCustomBadgeModal() {
    const selectEl = document.getElementById("create-badge-agent");
    if (selectEl) selectEl.value = currentStudioAgent || "loremaster";
    const titleEl = document.getElementById("create-badge-title");
    if (titleEl) titleEl.value = "";
    const tagEl = document.getElementById("create-badge-tag");
    if (tagEl) tagEl.value = "Custom";
    const groupEl = document.getElementById("create-badge-conflict-group");
    if (groupEl) groupEl.value = "";
    const contentEl = document.getElementById("create-badge-content");
    if (contentEl) contentEl.value = "";

    const modal = document.getElementById("create-badge-modal");
    if (modal) modal.classList.add("active");
}

async function saveCustomBadge() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const agent_name = document.getElementById("create-badge-agent")?.value || currentStudioAgent;
    const title = (document.getElementById("create-badge-title")?.value || "").trim();
    const system_tag = (document.getElementById("create-badge-tag")?.value || "").trim() || "Custom";
    const conflict_group = (document.getElementById("create-badge-conflict-group")?.value || "").trim() || null;
    const content = (document.getElementById("create-badge-content")?.value || "").trim();

    if (!title || !content) {
        return alert("Badge title and instruction content are required.");
    }

    const btn = document.getElementById("save-create-badge-btn");
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Creating...";
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                agent_name,
                title,
                system_tag,
                conflict_group,
                content,
                category: "custom",
                is_active: true
            })
        });
        if (!res.ok) throw new Error("Failed to create custom badge.");

        document.getElementById("create-badge-modal")?.classList.remove("active");
        currentStudioAgent = agent_name;
        await loadDirectives(currentCampaignId);
    } catch (err) {
        console.error("Error creating custom badge:", err);
        alert("Failed to create custom directive badge.");
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = "Create Badge";
        }
    }
}

async function deleteCustomDirectiveBadge(badgeId, title) {
    if (!currentCampaignId) return;
    if (!confirm(`Are you sure you want to delete custom directive badge "${title}"?`)) return;

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/${badgeId}`, {
            method: "DELETE"
        });
        if (!res.ok) throw new Error("Failed to delete badge.");
        await loadDirectives(currentCampaignId);
    } catch (err) {
        console.error("Error deleting badge:", err);
        alert("Failed to delete badge.");
    }
}

// Inspect Compiled Directives Modal
async function openInspectPromptModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const agent = currentStudioAgent || "loremaster";
    const modal = document.getElementById("compiled-prompt-modal");
    const titleEl = document.getElementById("compiled-prompt-modal-title");
    const textareaEl = document.getElementById("compiled-prompt-textarea");
    const countEl = document.getElementById("inspect-token-count");

    const formatted = agent.replace("_", " ").toUpperCase();
    if (titleEl) titleEl.textContent = `Compiled Directives — The ${formatted}`;
    if (textareaEl) textareaEl.value = "Assembling compiled directives...";
    if (countEl) countEl.textContent = "Calculating...";
    if (modal) modal.classList.add("active");

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/compiled/${agent}`);
        if (!res.ok) throw new Error("Failed to compile directives.");
        const data = await res.json();
        if (textareaEl) textareaEl.value = data.compiled_prompt;
        if (countEl) countEl.textContent = `~${data.token_count} tokens (${data.active_badge_count} active directives)`;
    } catch (err) {
        console.error("Error inspecting directives:", err);
        if (textareaEl) textareaEl.value = "Error compiling directives.";
    }
}

// Export / Import Badges
async function exportDirectiveBadges() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/export`);
        if (!res.ok) throw new Error("Export failed.");
        const data = await res.json();
        const jsonStr = JSON.stringify(data, null, 2);
        const blob = new Blob([jsonStr], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        const campSelect = document.getElementById("campaign-select");
        const campName = campSelect ? campSelect.options[campSelect.selectedIndex]?.text?.split(" [")[0] || "Campaign" : "Campaign";
        a.download = `${campName.replace(/[^a-zA-Z0-9_-]/g, "_")}_directives.json`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
    } catch (err) {
        console.error("Export error:", err);
        alert("Failed to export directive badges.");
    }
}

async function handleImportBadgesFile(e) {
    const file = e.target.files && e.target.files[0];
    if (!file || !currentCampaignId) return;

    try {
        const reader = new FileReader();
        reader.onload = async (event) => {
            try {
                const badges = JSON.parse(event.target.result);
                if (!Array.isArray(badges)) {
                    return alert("Invalid badge format: expected a JSON array of badge templates.");
                }
                const res = await fetch(`/api/campaigns/${currentCampaignId}/directive-badges/import`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(badges)
                });
                if (!res.ok) throw new Error("Import failed.");
                const result = await res.json();
                alert(`Successfully imported ${result.imported_count || badges.length} directive badge(s)!`);
                await loadDirectives(currentCampaignId);
            } catch (pErr) {
                console.error("JSON Parse error:", pErr);
                alert("Failed to parse badge JSON file.");
            }
        };
        reader.readAsText(file);
    } catch (err) {
        console.error("Import file error:", err);
    } finally {
        e.target.value = "";
    }
}

// Reset Baseline
async function resetAgentBadges() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const formatted = currentStudioAgent.replace("_", " ").toUpperCase();
    if (!confirm(`Are you sure you want to reset all directive badges for ${formatted} back to factory defaults? Custom badges will remain, but presets will revert.`)) return;

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/reset?agent_name=${currentStudioAgent}`, {
            method: "POST"
        });
        if (!res.ok) throw new Error("Reset failed.");
        alert(`Baseline restored for ${formatted}.`);
        await loadDirectives(currentCampaignId);
    } catch (err) {
        console.error("Error resetting agent badges:", err);
        alert("Failed to reset agent badges.");
    }
}

// Setup Event Listeners for Directive Studio & Modals
function setupDirectiveStudioEventListeners() {
    // Studio Agent Switcher tabs
    document.querySelectorAll(".directive-agent-tab").forEach(tab => {
        tab.addEventListener("click", () => {
            document.querySelectorAll(".directive-agent-tab").forEach(t => t.classList.remove("active"));
            tab.classList.add("active");
            currentStudioAgent = tab.getAttribute("data-agent") || "loremaster";
            renderDirectiveStudio(currentStudioAgent);
        });
    });

    // Directive Category Filter Pills
    document.querySelectorAll(".directive-cat-pill").forEach(pill => {
        pill.addEventListener("click", () => {
            document.querySelectorAll(".directive-cat-pill").forEach(p => p.classList.remove("active"));
            pill.classList.add("active");
            currentDirectiveFilter = pill.getAttribute("data-filter") || "all";
            renderDirectiveStudio(currentStudioAgent);
        });
    });

    // Directive Quick Search
    const searchInput = document.getElementById("directive-search-input");
    if (searchInput) {
        searchInput.addEventListener("input", () => {
            renderDirectiveStudio(currentStudioAgent);
        });
    }

    // Toolbar buttons
    const createBadgeBtn = document.getElementById("open-create-badge-btn");
    if (createBadgeBtn) createBadgeBtn.addEventListener("click", openCreateCustomBadgeModal);

    const inspectPromptBtn = document.getElementById("open-inspect-prompt-btn");
    if (inspectPromptBtn) inspectPromptBtn.addEventListener("click", openInspectPromptModal);

    const exportBadgesBtn = document.getElementById("export-badges-btn");
    if (exportBadgesBtn) exportBadgesBtn.addEventListener("click", exportDirectiveBadges);

    const importTriggerBtn = document.getElementById("import-badges-trigger-btn");
    const importFileInput = document.getElementById("import-badges-file-input");
    if (importTriggerBtn && importFileInput) {
        importTriggerBtn.addEventListener("click", () => importFileInput.click());
        importFileInput.addEventListener("change", handleImportBadgesFile);
    }

    const resetAgentBtn = document.getElementById("reset-agent-badges-btn");
    if (resetAgentBtn) resetAgentBtn.addEventListener("click", resetAgentBadges);

    // Edit Badge modal buttons
    const closeEditBadgeBtn = document.getElementById("close-edit-badge-modal-btn");
    const closeEditBadgeX = document.getElementById("close-edit-badge-modal-x");
    const handleCloseEditBadgeModal = () => {
        document.getElementById("edit-badge-modal")?.classList.remove("active");
    };
    if (closeEditBadgeBtn) closeEditBadgeBtn.addEventListener("click", handleCloseEditBadgeModal);
    if (closeEditBadgeX) closeEditBadgeX.addEventListener("click", handleCloseEditBadgeModal);

    const saveBadgeBtn = document.getElementById("save-badge-modal-btn");
    if (saveBadgeBtn) saveBadgeBtn.addEventListener("click", saveBadgeFromModal);

    const revertBadgeBtn = document.getElementById("revert-badge-btn");
    if (revertBadgeBtn) revertBadgeBtn.addEventListener("click", revertBadgeFromModal);

    // Create Custom Badge modal buttons
    const closeCreateBadgeBtn = document.getElementById("close-create-badge-modal-btn");
    const closeCreateBadgeX = document.getElementById("close-create-badge-modal-x");
    const handleCloseCreateBadgeModal = () => {
        document.getElementById("create-badge-modal")?.classList.remove("active");
    };
    if (closeCreateBadgeBtn) closeCreateBadgeBtn.addEventListener("click", handleCloseCreateBadgeModal);
    if (closeCreateBadgeX) closeCreateBadgeX.addEventListener("click", handleCloseCreateBadgeModal);

    const saveCreateBadgeBtn = document.getElementById("save-create-badge-btn");
    if (saveCreateBadgeBtn) saveCreateBadgeBtn.addEventListener("click", saveCustomBadge);

    // Compiled Prompt modal buttons
    const closeCompiledPromptBtn = document.getElementById("close-compiled-prompt-modal-btn");
    const closeCompiledPromptX = document.getElementById("close-compiled-prompt-modal-x");
    const handleCloseCompiledPromptModal = () => {
        document.getElementById("compiled-prompt-modal")?.classList.remove("active");
    };
    if (closeCompiledPromptBtn) closeCompiledPromptBtn.addEventListener("click", handleCloseCompiledPromptModal);
    if (closeCompiledPromptX) closeCompiledPromptX.addEventListener("click", handleCloseCompiledPromptModal);

    // Review Directives modal (Chat Header)
    document.querySelectorAll(".review-directive-btn").forEach(btn => {
        btn.addEventListener("click", (e) => {
            const agentName = e.currentTarget.getAttribute("data-agent") || "loremaster";
            openDirectiveEditorModal(agentName);
        });
    });

    const closeDirBtn = document.getElementById("close-directive-modal-btn");
    if (closeDirBtn) {
        closeDirBtn.addEventListener("click", () => {
            document.getElementById("directive-modal")?.classList.remove("active");
        });
    }

    const closeDirXBtn = document.getElementById("close-directive-modal-x-btn");
    if (closeDirXBtn) {
        closeDirXBtn.addEventListener("click", () => {
            document.getElementById("directive-modal")?.classList.remove("active");
        });
    }

    const openStudioBtn = document.getElementById("modal-open-studio-btn");
    if (openStudioBtn) {
        openStudioBtn.addEventListener("click", () => {
            document.getElementById("directive-modal")?.classList.remove("active");
            const memoryTabBtn = document.querySelector('.tab-btn[data-tab="memory"]');
            if (memoryTabBtn) {
                memoryTabBtn.click();
                const setSubBtn = document.getElementById("memory-subnav-settings-btn");
                if (setSubBtn) setSubBtn.click();
                if (currentEditingAgentName) {
                    const agentTabBtn = document.querySelector(`.directive-agent-tab[data-agent="${currentEditingAgentName}"]`);
                    if (agentTabBtn) agentTabBtn.click();
                }
                const studioEl = document.querySelector(".directive-workspace-container");
                if (studioEl) studioEl.scrollIntoView({ behavior: "smooth" });
            }
        });
    }
}


// D. Ingest Transcript
async function handleGenerateRecap() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const rawNotesInput = document.getElementById("raw-notes-input");
    const rawNotes = rawNotesInput.value.trim();
    if (!rawNotes) return alert("Please enter session notes or bullet points.");

    const recapEl = document.getElementById("recap-directive");
    const titleEl = document.getElementById("title-directive");
    const recapDirective = (recapEl ? recapEl.value.trim() : "") || (titleEl ? titleEl.value.trim() : "") || "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 strong titles capturing pivotal events.";
    
    const btn = document.getElementById("generate-recap-btn");
    const statusDiv = document.getElementById("generator-status");
    
    btn.disabled = true;
    btn.textContent = "Generating...";
    statusDiv.textContent = "Drafting theatrical recap & title options...";

    try {
        const res = await fetch("/api/ingest/generate-recap", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                raw_notes: rawNotes,
                recap_directive: recapDirective
            })
        });

        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Recap generation failed.");
        }

        const data = await res.json();
        
        // Reveal output section
        document.getElementById("generator-output-section").style.display = "block";
        
        // Render recap edit textarea
        document.getElementById("generated-recap-edit").value = data.recap;
        updateRecapWordCountBadge("generated-recap-word-count", data.recap);
        
        // Render 10 title options
        const container = document.getElementById("title-choices-container");
        container.innerHTML = "";
        
        if (data.titles && data.titles.length > 0) {
            data.titles.forEach((title, idx) => {
                const itemDiv = document.createElement("div");
                itemDiv.style.display = "flex";
                itemDiv.style.gap = "8px";
                itemDiv.style.alignItems = "center";
                itemDiv.style.cursor = "pointer";
                
                const radio = document.createElement("input");
                radio.type = "radio";
                radio.name = "title-choice";
                radio.id = `title-choice-${idx}`;
                radio.value = title;
                if (idx === 0) radio.checked = true; // Pre-select first
                
                const label = document.createElement("label");
                label.htmlFor = `title-choice-${idx}`;
                label.textContent = title;
                label.style.fontSize = "0.8rem";
                label.style.cursor = "pointer";
                
                itemDiv.appendChild(radio);
                itemDiv.appendChild(label);
                container.appendChild(itemDiv);
            });
        } else {
            container.innerHTML = "<div style='font-size:0.75rem; color:var(--color-text-muted);'>No titles generated.</div>";
        }
        
        statusDiv.textContent = "Generation complete!";
        setTimeout(() => { statusDiv.textContent = ""; }, 3000);

    } catch (err) {
        console.error("Recap generation error:", err);
        alert("Failed to connect to the generator service.");
        statusDiv.textContent = "";
    } finally {
        btn.disabled = false;
        btn.textContent = "Generate Recap & Titles";
    }
}

async function handleSaveRecap() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const sessionNum = document.getElementById("session-num").value.trim();
    if (!sessionNum) return alert("Please enter a session number.");

    const editedRecap = document.getElementById("generated-recap-edit").value.trim();
    if (!editedRecap) return alert("Recap text cannot be empty.");

    let chosenTitle = "";
    const selectedRadio = document.querySelector('input[name="title-choice"]:checked');
    if (selectedRadio) {
        chosenTitle = selectedRadio.value;
    }
    
    const customTitle = document.getElementById("custom-title-input").value.trim();
    if (customTitle) {
        chosenTitle = customTitle; // Custom overrides selected radio if typed
    }

    if (!chosenTitle) {
        return alert("Please select or enter a title for the session.");
    }

    const btn = document.getElementById("save-recap-btn");
    btn.disabled = true;
    btn.textContent = "Saving...";

    try {
        const res = await fetch("/api/ingest/save-recap", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                session_number: sessionNum,
                title: chosenTitle,
                recap: editedRecap
            })
        });

        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Saving recap failed.");
        }

        alert("Session recap saved successfully!");
        
        // Clear generator states
        document.getElementById("raw-notes-input").value = "";
        document.getElementById("custom-title-input").value = "";
        document.getElementById("generator-output-section").style.display = "none";
        
        // Show saved recap in outputs
        const narrativeOutput = document.getElementById("narrative-recap-output");
        if (narrativeOutput) {
            narrativeOutput.textContent = `${chosenTitle}\n\n${editedRecap}`;
        }
        
        // Reload settings dropdown and memory
        loadCampaignMemory(currentCampaignId);
        populateSessionEditorDropdown(currentCampaignId);
        checkPendingLoreProposals(currentCampaignId);
        
    } catch (err) {
        console.error("Save recap error:", err);
        alert("Failed to save recap.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Save Session Recap";
    }
}

function handleCancelRecap() {
    document.getElementById("generator-output-section").style.display = "none";
    document.getElementById("custom-title-input").value = "";
    document.getElementById("generated-recap-edit").value = "";
    updateRecapWordCountBadge("generated-recap-word-count", "");
    const titlesContainer = document.getElementById("title-choices-container");
    if (titlesContainer) titlesContainer.innerHTML = "";
    const statusDiv = document.getElementById("generator-status");
    if (statusDiv) statusDiv.textContent = "";
}

// --- Session Recaps Editor Handlers ---

async function openSessionEditorModalForSession(sessionNumber) {
    const sessionEditorModal = document.getElementById("session-editor-modal");
    if (!sessionEditorModal || !currentCampaignId) return;
    sessionEditorModal.classList.add("active");
    await populateSessionEditorDropdown(currentCampaignId, sessionNumber);
}

function extractSessionRecapDisplayMeta(s) {
    const rawRecap = (s && s.generated_recap) ? String(s.generated_recap) : "";
    const suggestedTitles = Array.isArray(s?.detected_intent?.suggested_titles) ? s.detected_intent.suggested_titles : [];
    let chosenTitle = (s?.detected_intent && s.detected_intent.chosen_title) ? String(s.detected_intent.chosen_title).trim() : "";

    if (!chosenTitle && rawRecap) {
        const lines = rawRecap.split('\n').map(l => l.trim()).filter(l => l.length > 0);
        for (const line of lines.slice(0, 5)) {
            let clean = line.replace(/^[\s#*:-]+/, '')
                           .replace(/^Recap:?\s*/i, '')
                           .replace(/^Session\s*\d+[:\-]?\s*/i, '')
                           .replace(/[*#]+$/, '')
                           .trim();
            if (clean && !['recap', 'recap:', 'session notes in reverse chronological order', 'session recap'].includes(clean.toLowerCase())) {
                if (clean.length < 110 || suggestedTitles.some(t => t.toLowerCase() === clean.toLowerCase())) {
                    chosenTitle = clean;
                    break;
                }
            }
        }
    }
    if (!chosenTitle) chosenTitle = "Untitled Session";

    const rawLines = rawRecap.split('\n');
    let bodyStartIdx = 0;
    if (rawLines.length > 1) {
        const firstNonEmptyIdx = rawLines.findIndex(l => l.trim().length > 0);
        if (firstNonEmptyIdx !== -1) {
            const firstLine = rawLines[firstNonEmptyIdx].trim();
            const cleanFirst = firstLine.replace(/^[\s#*:-]+/, '')
                                       .replace(/^Recap:?\s*/i, '')
                                       .replace(/^Session\s*\d+[:\-]?\s*/i, '')
                                       .replace(/[*#]+$/, '')
                                       .trim();
            const isHeaderLine = /^Session\s*\d+[:\-]/i.test(firstLine) || 
                                 /^#+\s*Session\s*\d+/i.test(firstLine) || 
                                 /^Recap:?/i.test(firstLine) ||
                                 (cleanFirst && cleanFirst.toLowerCase() === chosenTitle.toLowerCase());
            if (isHeaderLine) {
                bodyStartIdx = firstNonEmptyIdx + 1;
                while (bodyStartIdx < rawLines.length && rawLines[bodyStartIdx].trim() === "") {
                    bodyStartIdx++;
                }
                if (bodyStartIdx < rawLines.length) {
                    const secondClean = rawLines[bodyStartIdx].replace(/^[\s#*:-]+/, '').replace(/[*#]+$/, '').trim();
                    if (secondClean && (secondClean.toLowerCase() === chosenTitle.toLowerCase() || suggestedTitles.some(t => t.toLowerCase() === secondClean.toLowerCase()))) {
                        bodyStartIdx++;
                        while (bodyStartIdx < rawLines.length && rawLines[bodyStartIdx].trim() === "") {
                            bodyStartIdx++;
                        }
                    }
                }
            }
        }
    }
    const bodyOnlyText = rawLines.slice(bodyStartIdx).join('\n').trim() || rawRecap.trim();
    const { bodyWords, totalWords } = countRecapWords(rawRecap);
    const hasTranscript = Boolean(s?.detected_intent?.raw_transcript && String(s.detected_intent.raw_transcript).trim().length > 0);
    return {
        chosenTitle,
        suggestedTitles,
        rawRecap,
        bodyOnlyText,
        bodyWords,
        totalWords,
        hasTranscript
    };
}

function buildInlineSessionRecapCard(s) {
    const card = document.createElement("div");
    card.className = "memory-card inline-session-recap-card";
    card.setAttribute("data-session-number", String(s.session_number));

    const meta = extractSessionRecapDisplayMeta(s);
    let inlineSelectedTitle = meta.chosenTitle;

    const formatWordBadgeText = (bw, tw) => {
        return (bw !== tw && bw > 0) ? `Words: ${bw} body (${tw} total)` : `Words: ${tw}`;
    };

    const transcriptBadgeHtml = meta.hasTranscript
        ? `<span class="badge" style="background: rgba(139, 92, 246, 0.14); border: 1px solid rgba(139, 92, 246, 0.4); color: #c4b5fd; font-size: 0.63rem;" title="Full session transcript stored for this session">🎙️ Transcript</span>`
        : "";

    card.innerHTML = `
        <div class="memory-card-header" style="align-items: flex-start; gap: 8px; flex-wrap: wrap;">
            <div class="memory-card-title-wrap" style="flex: 1; min-width: 200px;">
                <h4 style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 0;">
                    <span style="color: var(--accent-gold); font-size: 1rem;">📜</span>
                    <span class="inline-recap-title-label">Session ${escapeHtml(String(s.session_number))}: ${escapeHtml(meta.chosenTitle)}</span>
                    <span class="inline-recap-word-badge badge" style="background: rgba(0,0,0,0.35); border: 1px solid var(--border-color); color: var(--color-text-muted); font-size: 0.63rem; font-family: monospace;">${escapeHtml(formatWordBadgeText(meta.bodyWords, meta.totalWords))}</span>
                    ${transcriptBadgeHtml}
                </h4>
            </div>
            <div class="memory-card-actions" style="display: flex; gap: 5px; align-items: center; flex-wrap: wrap;">
                <button type="button" class="inline-edit-recap-btn bestiary-btn" style="font-size: 0.68rem; padding: 2px 8px; border-color: var(--accent-gold); color: var(--accent-gold); background: rgba(212, 175, 55, 0.1);" title="Manually edit this session recap inline">✏️ Edit</button>
                <button type="button" class="inline-regen-recap-btn bestiary-btn" style="font-size: 0.68rem; padding: 2px 8px; border-color: #8b5cf6; color: #c4b5fd; background: rgba(139, 92, 246, 0.12);" title="Re-distill this recap using your active Recap Directive &amp; Length Badge">✨ Regenerate</button>
                <button type="button" class="inline-discuss-recap-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this session recap with the Loremaster">💬 Discuss</button>
                <button type="button" class="inline-modal-recap-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Open in full Session Editor (transcript &amp; lore proposals)">⚙️ Full View</button>
            </div>
        </div>
        <div class="inline-recap-read-view" style="white-space: pre-wrap; font-size: 0.8rem; color: var(--color-text); line-height: 1.55; margin-top: 8px; flex: 1;">${escapeHtml(meta.bodyOnlyText)}</div>
        <div class="inline-recap-edit-view" style="display: none; flex-direction: column; gap: 8px; margin-top: 8px; padding-top: 8px; border-top: 1px dashed var(--border-color);">
            <div class="inline-recap-titles-wrap" style="display: none;">
                <div style="font-size: 0.7rem; color: var(--color-text-muted); margin-bottom: 4px;">Suggested Titles (click to apply to header):</div>
                <div class="inline-recap-titles-pills" style="display: flex; flex-wrap: wrap; gap: 5px; max-height: 95px; overflow-y: auto; padding: 5px; background: rgba(0,0,0,0.25); border: 1px solid var(--border-color); border-radius: 4px;"></div>
            </div>
            <textarea class="inline-recap-textarea" rows="8" style="width: 100%; min-height: 145px; font-size: 0.8rem; line-height: 1.5; padding: 8px 10px; background: var(--bg-darker); border: 1px solid var(--accent-gold); color: var(--color-text); border-radius: 4px; resize: vertical; box-sizing: border-box; font-family: inherit;"></textarea>
            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;">
                <span style="font-size: 0.68rem; color: var(--color-text-muted);">Tip: Keep <code>Session ${escapeHtml(String(s.session_number))}: Title</code> on the first line to update the session title. Press <strong>Ctrl+Enter</strong> to save.</span>
                <div style="display: flex; gap: 6px; align-items: center;">
                    <button type="button" class="inline-cancel-recap-btn bestiary-btn" style="font-size: 0.72rem; padding: 4px 10px; background: var(--bg-darker); border-color: var(--border-color); color: var(--color-text-muted);">Cancel</button>
                    <button type="button" class="inline-save-recap-btn primary" style="font-size: 0.72rem; padding: 4px 12px; background: var(--accent-green); border: 1px solid var(--accent-green-glow); color: white; border-radius: 4px; font-weight: bold; cursor: pointer;">💾 Save Changes</button>
                </div>
            </div>
        </div>
    `;

    const readView = card.querySelector(".inline-recap-read-view");
    const editView = card.querySelector(".inline-recap-edit-view");
    const textarea = card.querySelector(".inline-recap-textarea");
    const wordBadge = card.querySelector(".inline-recap-word-badge");
    const editBtn = card.querySelector(".inline-edit-recap-btn");
    const regenBtn = card.querySelector(".inline-regen-recap-btn");
    const discussBtn = card.querySelector(".inline-discuss-recap-btn");
    const modalBtn = card.querySelector(".inline-modal-recap-btn");
    const cancelBtn = card.querySelector(".inline-cancel-recap-btn");
    const saveBtn = card.querySelector(".inline-save-recap-btn");
    const titlesWrap = card.querySelector(".inline-recap-titles-wrap");
    const titlesPills = card.querySelector(".inline-recap-titles-pills");

    const renderSuggestedTitlePills = (titlesList, activeTitle) => {
        if (!titlesWrap || !titlesPills) return;
        titlesPills.innerHTML = "";
        if (!Array.isArray(titlesList) || titlesList.length === 0) {
            titlesWrap.style.display = "none";
            return;
        }
        titlesWrap.style.display = "block";
        titlesList.forEach(t => {
            const pill = document.createElement("button");
            pill.type = "button";
            pill.className = "title-option-btn";
            pill.setAttribute("data-title", t);
            pill.style.fontSize = "0.7rem";
            pill.style.padding = "3px 8px";
            const isSel = activeTitle && activeTitle.toLowerCase() === t.toLowerCase();
            if (isSel) {
                pill.classList.add("active");
                pill.innerHTML = `✓ ${escapeHtml(t)}`;
            } else {
                pill.textContent = t;
            }
            pill.addEventListener("click", () => {
                inlineSelectedTitle = t;
                textarea.value = replaceRecapHeaderTitle(textarea.value, s.session_number, t, titlesList);
                const { bodyWords, totalWords } = countRecapWords(textarea.value);
                if (wordBadge) wordBadge.textContent = formatWordBadgeText(bodyWords, totalWords);
                renderSuggestedTitlePills(titlesList, inlineSelectedTitle);
            });
            titlesPills.appendChild(pill);
        });
    };

    const openInlineEditor = () => {
        const curMeta = extractSessionRecapDisplayMeta(s);
        inlineSelectedTitle = curMeta.chosenTitle;
        textarea.value = curMeta.rawRecap;
        renderSuggestedTitlePills(curMeta.suggestedTitles, inlineSelectedTitle);
        readView.style.display = "none";
        editView.style.display = "flex";
        editBtn.textContent = "✏️ Editing...";
        textarea.focus();
    };

    const closeInlineEditor = () => {
        const curMeta = extractSessionRecapDisplayMeta(s);
        if (wordBadge) wordBadge.textContent = formatWordBadgeText(curMeta.bodyWords, curMeta.totalWords);
        editView.style.display = "none";
        readView.style.display = "block";
        editBtn.textContent = "✏️ Edit";
    };

    textarea.addEventListener("input", () => {
        const { bodyWords, totalWords } = countRecapWords(textarea.value);
        if (wordBadge) wordBadge.textContent = formatWordBadgeText(bodyWords, totalWords);
        const firstLine = (textarea.value.split('\n')[0] || "").trim();
        const headerMatch = firstLine.match(/^Session\s*\d+\s*[:\-]\s*(.+)$/i);
        if (headerMatch && headerMatch[1].trim()) {
            inlineSelectedTitle = headerMatch[1].trim();
        }
    });

    textarea.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
            e.preventDefault();
            saveBtn.click();
        } else if (e.key === "Escape") {
            e.preventDefault();
            closeInlineEditor();
        }
    });

    editBtn.addEventListener("click", () => {
        if (editView.style.display === "none") {
            openInlineEditor();
        } else {
            closeInlineEditor();
        }
    });

    cancelBtn.addEventListener("click", closeInlineEditor);

    saveBtn.addEventListener("click", async () => {
        if (!currentCampaignId) return;
        const newRecapText = textarea.value.trim();
        if (!newRecapText) {
            return alert("Recap text cannot be empty.");
        }

        const firstLine = (newRecapText.split('\n')[0] || "").trim();
        const headerMatch = firstLine.match(/^Session\s*\d+\s*[:\-]\s*(.+)$/i);
        if (headerMatch && headerMatch[1].trim()) {
            inlineSelectedTitle = headerMatch[1].trim();
        }

        saveBtn.disabled = true;
        saveBtn.textContent = "Saving...";

        try {
            const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${encodeURIComponent(s.session_number)}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    session_number: String(s.session_number),
                    generated_recap: newRecapText,
                    chosen_title: inlineSelectedTitle || null
                })
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || "Failed to save session recap.");
            }
            s.generated_recap = newRecapText;
            if (!s.detected_intent) s.detected_intent = {};
            if (inlineSelectedTitle) s.detected_intent.chosen_title = inlineSelectedTitle;

            await populateSessionEditorDropdown(currentCampaignId);
            await loadCampaignMemory(currentCampaignId);
        } catch (err) {
            console.error("Inline recap save error:", err);
            alert("Failed to save session recap: " + err.message);
            saveBtn.disabled = false;
            saveBtn.textContent = "💾 Save Changes";
        }
    });

    regenBtn.addEventListener("click", async () => {
        if (!currentCampaignId) return;
        const recapDirEl = document.getElementById("recap-directive") || document.getElementById("regenerate-recap-directive-input");
        const recapDirective = recapDirEl ? recapDirEl.value.trim() : "";

        regenBtn.disabled = true;
        regenBtn.textContent = "⏳ Distilling...";

        try {
            const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${encodeURIComponent(s.session_number)}/regenerate-recap`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ recap_directive: recapDirective })
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || "Failed to regenerate session recap.");
            }
            const data = await res.json();
            s.generated_recap = data.generated_recap || s.generated_recap;
            if (data.detected_intent) s.detected_intent = data.detected_intent;

            await populateSessionEditorDropdown(currentCampaignId);
            await loadCampaignMemory(currentCampaignId);
        } catch (err) {
            console.error("Inline recap regenerate error:", err);
            alert("Failed to regenerate session recap: " + err.message);
        } finally {
            regenBtn.disabled = false;
            regenBtn.textContent = "✨ Regenerate";
        }
    });

    discussBtn.addEventListener("click", () => {
        const curMeta = extractSessionRecapDisplayMeta(s);
        openDiscussWithLoremaster("Session Recap", {
            name: `Session ${s.session_number}: ${curMeta.chosenTitle}`,
            status: `Session ${s.session_number}`,
            description: curMeta.bodyOnlyText
        });
    });

    modalBtn.addEventListener("click", () => {
        openSessionEditorModalForSession(s.session_number);
    });

    return card;
}

async function populateSessionEditorDropdown(campaignId, targetSessionNum = null) {
    const select = document.getElementById("edit-recap-session-select");
    if (!select) return;
    
    const activeVal = targetSessionNum !== null ? String(targetSessionNum) : select.value;
    
    try {
        const res = await fetch(`/api/campaigns/${campaignId}/sessions`);
        if (!res.ok) throw new Error("Failed to load sessions.");
        const sessions = await res.json();
        
        select.innerHTML = '<option value="">-- Select a Session to Edit --</option>';
        
        if (sessions.length === 0) {
            document.getElementById("session-num").value = "1";
            document.getElementById("recap-editor-inputs").style.display = "none";
            return;
        }

        sessions.forEach(s => {
            const option = document.createElement("option");
            option.value = s.session_number;
            
            let titleSnippet = (s.detected_intent && s.detected_intent.chosen_title) ? s.detected_intent.chosen_title.trim() : "";
            if (!titleSnippet && s.generated_recap) {
                const lines = s.generated_recap.split('\n').map(l => l.trim()).filter(l => l.length > 0);
                for (const line of lines.slice(0, 5)) {
                    let clean = line.replace(/^[\s#*:-]+/, '')
                                   .replace(/^Recap:?\s*/i, '')
                                   .replace(/^Session\s*\d+:?\s*/i, '')
                                   .replace(/[*#]+$/, '')
                                   .trim();
                    if (clean && !['recap', 'recap:', 'session notes in reverse chronological order', 'session recap'].includes(clean.toLowerCase())) {
                        titleSnippet = clean;
                        break;
                    }
                }
                if (!titleSnippet && lines.length > 0) {
                    titleSnippet = lines[0].substring(0, 50);
                }
            }
            if (!titleSnippet) titleSnippet = "Untitled";
            
            const fullTitle = `Session ${s.session_number}: ${titleSnippet}`;
            const displaySnippet = titleSnippet.length > 55 ? titleSnippet.substring(0, 52) + "..." : titleSnippet;
            option.textContent = `Session ${s.session_number}: ${displaySnippet}`;
            option.title = fullTitle;
            select.appendChild(option);
        });
        
        // Predict the next session number (find max session number + 1)
        let maxSession = 0;
        sessions.forEach(s => {
            const match = s.session_number.match(/^\d+/);
            if (match) {
                const val = parseInt(match[0]);
                if (val > maxSession) maxSession = val;
            }
        });
        document.getElementById("session-num").value = (maxSession + 1).toString();
        
        if (activeVal && select.querySelector(`option[value="${activeVal}"]`)) {
            select.value = activeVal;
            await handleSessionSelectChange();
        } else {
            document.getElementById("recap-editor-inputs").style.display = "none";
        }
        
    } catch (err) {
        console.error("Error populating session dropdown:", err);
    }
}

let currentSessionPendingLore = null;
let currentSelectedSessionTitle = "";

function replaceRecapHeaderTitle(currentText, sessionNum, newTitle, suggestedTitles = []) {
    const rawLines = currentText.split('\n');
    const normTitles = (suggestedTitles || []).map(t => t.trim().toLowerCase());

    let bodyStartIndex = 0;
    while (bodyStartIndex < rawLines.length) {
        const line = rawLines[bodyStartIndex].trim();
        if (!line) {
            bodyStartIndex++;
            continue;
        }

        const isHeaderPattern = /^#+\s*/i.test(line) || 
                                /^Session\s*\d+[:\-]/i.test(line) || 
                                /^(Recap|Session Recap)[:\-]?/i.test(line);
        
        const lineLower = line.toLowerCase();
        const matchesSuggested = normTitles.some(st => lineLower === st || lineLower === `session ${sessionNum}: ${st}`.toLowerCase());

        if (isHeaderPattern || matchesSuggested) {
            bodyStartIndex++;
        } else {
            break;
        }
    }

    while (bodyStartIndex < rawLines.length && rawLines[bodyStartIndex].trim() === "") {
        bodyStartIndex++;
    }

    const bodyText = rawLines.slice(bodyStartIndex).join('\n').trim();
    const cleanHeader = `Session ${sessionNum}: ${newTitle}`;
    return bodyText ? `${cleanHeader}\n\n${bodyText}` : cleanHeader;
}

function applyChosenSessionTitle(newTitle, sessionNum, suggestedTitles = []) {
    currentSelectedSessionTitle = newTitle;
    const textarea = document.getElementById("edit-recap-text");
    if (!textarea) return;

    textarea.value = replaceRecapHeaderTitle(textarea.value, sessionNum, newTitle, suggestedTitles);
    updateRecapWordCountBadge("edit-recap-word-count", textarea.value);

    // Update active highlight on title pills
    const container = document.getElementById("edit-recap-titles-container");
    if (container) {
        container.querySelectorAll(".title-option-btn").forEach(btn => {
            const t = btn.getAttribute("data-title");
            if (t && t.toLowerCase() === newTitle.toLowerCase()) {
                btn.classList.add("active");
                btn.innerHTML = `✓ ${escapeHtml(t)}`;
            } else {
                btn.classList.remove("active");
                btn.textContent = t;
            }
        });
    }

    // Update dropdown option text in real time
    const select = document.getElementById("edit-recap-session-select");
    if (select) {
        const opt = select.querySelector(`option[value="${sessionNum}"]`);
        if (opt) {
            const displaySnippet = newTitle.length > 55 ? newTitle.substring(0, 52) + "..." : newTitle;
            opt.textContent = `Session ${sessionNum}: ${displaySnippet}`;
            opt.title = `Session ${sessionNum}: ${newTitle}`;
        }
    }
}

async function handleSessionSelectChange() {
    const select = document.getElementById("edit-recap-session-select");
    const sessionNum = select.value;
    const inputsDiv = document.getElementById("recap-editor-inputs");
    
    if (!sessionNum) {
        inputsDiv.style.display = "none";
        return;
    }
    
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${sessionNum}`);
        if (!res.ok) return alert("Failed to fetch session detail.");
        const session = await res.json();
        
        inputsDiv.style.display = "flex";
        document.getElementById("edit-recap-session-num").value = session.session_number;
        document.getElementById("edit-recap-text").value = session.generated_recap;
        updateRecapWordCountBadge("edit-recap-word-count", session.generated_recap || "");

        const transcriptBadge = document.getElementById("edit-recap-transcript-badge");
        const rawTranscript = (session.detected_intent && session.detected_intent.raw_transcript) ? String(session.detected_intent.raw_transcript) : "";
        if (transcriptBadge) {
            if (rawTranscript.trim().length > 0) {
                const trWords = rawTranscript.trim().split(/\s+/).length;
                transcriptBadge.style.display = "inline-block";
                transcriptBadge.textContent = `🎙️ Transcript Saved (${trWords.toLocaleString()} words)`;
            } else {
                transcriptBadge.style.display = "inline-block";
                transcriptBadge.textContent = `📝 Notes/Recap Source Only`;
            }
        }

        const regenDirInput = document.getElementById("regenerate-recap-directive-input");
        if (regenDirInput) {
            const savedSessionDir = (session.detected_intent && session.detected_intent.recap_directive) ? String(session.detected_intent.recap_directive).trim() : "";
            const mainRecapDir = (document.getElementById("recap-directive")?.value || "").trim();
            regenDirInput.value = mainRecapDir || savedSessionDir || "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 strong titles capturing pivotal events.";
            updateTitlePresetChipState();
        }
        
        // Populate suggested titles if available
        let editTitlesContainer = document.getElementById("edit-recap-titles-container");
        if (!editTitlesContainer) {
            const editorDiv = document.getElementById("recap-editor-inputs");
            const titlesSection = document.createElement("div");
            titlesSection.innerHTML = `
                <div style="font-size: 0.75rem; color: var(--color-text-muted); margin-top: 4px; margin-bottom: 4px;">Suggested Titles (click to apply):</div>
                <div id="edit-recap-titles-container" style="display: flex; flex-wrap: wrap; gap: 6px; max-height: 115px; overflow-y: auto; padding: 6px; background: rgba(0,0,0,0.25); border: 1px solid var(--border-color); border-radius: 4px; margin-bottom: 4px;"></div>
            `;
            editorDiv.insertBefore(titlesSection, editorDiv.children[1]); // Insert before Recap Text label
            editTitlesContainer = document.getElementById("edit-recap-titles-container");
        }
        
        editTitlesContainer.innerHTML = "";
        const suggestedTitles = session.detected_intent?.suggested_titles || [];
        let currentChosenTitle = session.detected_intent?.chosen_title || "";

        // If chosen_title is not saved in intent yet, detect from first non-empty line of generated_recap
        if (!currentChosenTitle && session.generated_recap) {
            const lines = session.generated_recap.split('\n');
            for (const line of lines.slice(0, 4)) {
                const lineClean = line.replace(/^[\s#*:-]+/, '')
                                      .replace(/^Recap:?\s*/i, '')
                                      .replace(/^Session\s*\d+:?\s*/i, '')
                                      .trim();
                for (const t of suggestedTitles) {
                    if (lineClean.toLowerCase() === t.toLowerCase() || lineClean.includes(t)) {
                        currentChosenTitle = t;
                        break;
                    }
                }
                if (currentChosenTitle) break;
            }
        }
        currentSelectedSessionTitle = currentChosenTitle;

        if (suggestedTitles.length > 0) {
            suggestedTitles.forEach(t => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "title-option-btn";
                btn.setAttribute("data-title", t);
                btn.style.fontSize = "0.75rem";
                btn.style.padding = "4px 10px";

                const isSelected = (currentChosenTitle && currentChosenTitle.toLowerCase() === t.toLowerCase());
                if (isSelected) {
                    btn.classList.add("active");
                    btn.innerHTML = `✓ ${escapeHtml(t)}`;
                } else {
                    btn.textContent = t;
                }

                btn.onclick = () => {
                    const currentSessionNum = document.getElementById("edit-recap-session-num")?.value || session.session_number;
                    applyChosenSessionTitle(t, currentSessionNum, suggestedTitles);
                };
                editTitlesContainer.appendChild(btn);
            });
        } else {
            editTitlesContainer.innerHTML = '<span style="font-size: 0.75rem; color: var(--border-color);">No suggested titles available.</span>';
        }

        // Two-way synchronization: If user types in edit-recap-text, update pill highlight and word count
        const recapTextarea = document.getElementById("edit-recap-text");
        if (recapTextarea) {
            recapTextarea.oninput = () => {
                updateRecapWordCountBadge("edit-recap-word-count", recapTextarea.value);
                const firstLine = (recapTextarea.value.split('\n')[0] || "").toLowerCase();
                editTitlesContainer.querySelectorAll(".title-option-btn").forEach(btn => {
                    const t = btn.getAttribute("data-title") || "";
                    if (t && firstLine.includes(t.toLowerCase())) {
                        btn.classList.add("active");
                        btn.innerHTML = `✓ ${escapeHtml(t)}`;
                        currentSelectedSessionTitle = t;
                    } else {
                        btn.classList.remove("active");
                        btn.textContent = t;
                    }
                });
            };
        }

        // Render staged memory & lore updates for this session
        const loreCountEl = document.getElementById("session-editor-lore-count");
        const loreListEl = document.getElementById("session-editor-lore-list");
        const reviewBtnEl = document.getElementById("open-session-lore-review-btn");
        if (loreListEl && loreCountEl) {
            loreListEl.innerHTML = "";
            currentSessionPendingLore = session.detected_intent?.pending_lore_updates || {};
            const appliedLore = session.detected_intent?.applied_lore_updates || [];
            
            const statusUpdates = Array.isArray(currentSessionPendingLore.status_updates) ? currentSessionPendingLore.status_updates : [];
            const newDiscoveries = Array.isArray(currentSessionPendingLore.new_discoveries) ? currentSessionPendingLore.new_discoveries : [];
            const totalPending = statusUpdates.length + newDiscoveries.length;

            const updateSessionEditorLoreCount = () => {
                const checkboxes = document.querySelectorAll("#session-editor-lore-list .session-editor-lore-check");
                const total = checkboxes.length;
                const checkedCount = Array.from(checkboxes).filter(cb => cb.checked).length;
                if (loreCountEl) {
                    loreCountEl.textContent = total > 0 ? `${checkedCount} of ${total} selected` : "0";
                }
            };

            const toggleAllBtn = document.getElementById("toggle-all-session-lore-btn");
            if (toggleAllBtn) {
                toggleAllBtn.onclick = () => {
                    const checkboxes = document.querySelectorAll("#session-editor-lore-list .session-editor-lore-check");
                    if (checkboxes.length === 0) return;
                    const anyUnchecked = Array.from(checkboxes).some(cb => !cb.checked);
                    checkboxes.forEach(cb => cb.checked = anyUnchecked);
                    updateSessionEditorLoreCount();
                };
            }

            if (totalPending > 0) {
                if (reviewBtnEl) reviewBtnEl.style.display = "inline-block";
                
                if (statusUpdates.length > 0) {
                    const statusHeader = document.createElement("div");
                    statusHeader.style.cssText = "font-size: 0.74rem; font-weight: bold; color: #fbbf24; margin-top: 6px; margin-bottom: 6px; display: flex; align-items: center; gap: 6px;";
                    statusHeader.innerHTML = `<span>🔄 Alterations to Existing Records (${statusUpdates.length}):</span>`;
                    loreListEl.appendChild(statusHeader);

                    statusUpdates.forEach((su, idx) => {
                        const item = document.createElement("div");
                        item.className = "inline-lore-card";
                        item.dataset.type = "status_update";
                        item.dataset.idx = String(idx);
                        item.style.cssText = "background: rgba(217, 119, 6, 0.08); border: 1px solid rgba(217, 119, 6, 0.45); border-radius: 6px; padding: 8px 10px; margin-bottom: 8px;";
                        item.innerHTML = `
                            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;">
                                <label style="display: flex; align-items: center; gap: 6px; cursor: pointer; min-width: 0; margin-bottom: 0;">
                                    <input type="checkbox" class="session-editor-lore-check" data-type="status_update" data-idx="${idx}" style="cursor: pointer; accent-color: var(--accent-gold);">
                                    <span style="background: rgba(217, 119, 6, 0.25); color: #fbbf24; border: 1px solid #d97706; padding: 2px 6px; border-radius: 4px; font-size: 0.65rem; font-weight: bold; text-transform: uppercase;">🔄 ALTERATION</span>
                                    <strong style="color: #fef3c7; font-size: 0.8rem;">[${escapeHtml(su.target_type || 'Entity')}] ${escapeHtml(su.target_name || '')}</strong>
                                </label>
                                <div style="display: flex; align-items: center; gap: 6px;">
                                    <span style="font-size: 0.7rem; color: var(--color-text-muted); text-decoration: line-through;">${escapeHtml(su.current_status || 'Unknown')}</span>
                                    <span style="color: #fbbf24; font-size: 0.75rem;">➔</span>
                                    <input type="text" class="inline-lore-status" value="${escapeHtml(su.proposed_status || '')}" placeholder="Proposed Status" style="font-size: 0.72rem; padding: 2px 6px; width: 110px; background: rgba(0,0,0,0.4); border: 1px solid #d97706; color: #fbbf24; border-radius: 4px; font-weight: bold;">
                                </div>
                            </div>
                            <div style="margin-top: 4px;">
                                <div style="display: flex; justify-content: space-between; font-size: 0.68rem; color: var(--color-text-muted);">
                                    <span>Chronological Event Note (Appends to Record):</span>
                                    <span style="color: #fbbf24; font-style: italic;">Modifies existing entry</span>
                                </div>
                                <input type="text" class="inline-lore-note" value="${escapeHtml(su.chronological_note || '')}" placeholder="Note to append..." style="width: 100%; font-size: 0.72rem; padding: 4px 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; box-sizing: border-box; margin-top: 2px;">
                            </div>
                            ${su.evidence_quote ? `<div style="font-size: 0.68rem; color: var(--color-text-muted); font-style: italic; margin-top: 3px;">"${escapeHtml(su.evidence_quote)}"</div>` : ''}
                        `;
                        loreListEl.appendChild(item);
                    });
                }

                if (newDiscoveries.length > 0) {
                    const discHeader = document.createElement("div");
                    discHeader.style.cssText = "font-size: 0.74rem; font-weight: bold; color: #34d399; margin-top: 10px; margin-bottom: 6px; display: flex; align-items: center; gap: 6px;";
                    discHeader.innerHTML = `<span>✨ Brand New Discoveries (${newDiscoveries.length}):</span>`;
                    loreListEl.appendChild(discHeader);

                    newDiscoveries.forEach((nd, idx) => {
                        const item = document.createElement("div");
                        item.className = "inline-lore-card";
                        item.dataset.type = "new_discovery";
                        item.dataset.idx = String(idx);
                        item.style.cssText = "background: rgba(46, 160, 67, 0.08); border: 1px solid rgba(46, 160, 67, 0.45); border-radius: 6px; padding: 8px 10px; margin-bottom: 8px;";
                        item.innerHTML = `
                            <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;">
                                <label style="display: flex; align-items: center; gap: 6px; cursor: pointer; min-width: 0; margin-bottom: 0;">
                                    <input type="checkbox" class="session-editor-lore-check" data-type="new_discovery" data-idx="${idx}" style="cursor: pointer; accent-color: var(--accent-green);">
                                    <span style="background: rgba(46, 160, 67, 0.25); color: #6ee7b7; border: 1px solid #059669; padding: 2px 6px; border-radius: 4px; font-size: 0.65rem; font-weight: bold; text-transform: uppercase;">✨ NEW ENTRY</span>
                                    <strong style="color: #ecfdf5; font-size: 0.8rem;">[New ${escapeHtml(nd.category || 'Asset')}] ${escapeHtml(nd.name || '')}</strong>
                                </label>
                                <div style="display: flex; align-items: center; gap: 6px;">
                                    <span style="font-size: 0.7rem; color: var(--color-text-muted);">Initial Status:</span>
                                    <input type="text" class="inline-lore-status" value="${escapeHtml(nd.proposed_status || 'Active')}" placeholder="Initial Status" style="font-size: 0.72rem; padding: 2px 6px; width: 110px; background: rgba(0,0,0,0.4); border: 1px solid #059669; color: #6ee7b7; border-radius: 4px; font-weight: bold;">
                                </div>
                            </div>
                            <div style="margin-top: 4px;">
                                <div style="display: flex; justify-content: space-between; font-size: 0.68rem; color: var(--color-text-muted);">
                                    <span>Discovery Description:</span>
                                    <span style="color: #34d399; font-style: italic;">Creates new campaign entry</span>
                                </div>
                                <textarea class="inline-lore-desc" placeholder="Entry description..." style="width: 100%; height: 38px; font-size: 0.72rem; padding: 4px 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; box-sizing: border-box; margin-top: 2px; resize: vertical;">${escapeHtml(nd.description || '')}</textarea>
                            </div>
                            ${nd.evidence_quote ? `<div style="font-size: 0.68rem; color: var(--color-text-muted); font-style: italic; margin-top: 3px;">"${escapeHtml(nd.evidence_quote)}"</div>` : ''}
                        `;
                        loreListEl.appendChild(item);
                    });
                }

                loreListEl.querySelectorAll(".session-editor-lore-check").forEach(cb => {
                    cb.addEventListener("change", updateSessionEditorLoreCount);
                });
                updateSessionEditorLoreCount();
            } else {
                if (reviewBtnEl) reviewBtnEl.style.display = "none";
                loreCountEl.textContent = "0";
                loreListEl.innerHTML = `<span style="color: var(--color-text-muted); font-style: italic; font-size: 0.72rem;">No unapproved memory updates staged for this session. Click "🔄 Re-Scan Session" to extract lore from the full session transcript &amp; recap.</span>`;
            }

            // Display previously applied memories if any exist
            if (appliedLore && appliedLore.length > 0) {
                const appliedHeader = document.createElement("div");
                appliedHeader.style.cssText = "font-size: 0.7rem; color: var(--accent-green); font-weight: bold; margin-top: 6px; display: flex; align-items: center; gap: 4px; border-top: 1px dashed rgba(46,160,67,0.3); padding-top: 6px;";
                appliedHeader.innerHTML = `<span>✅ Already Applied to Campaign Memory (${appliedLore.length}):</span>`;
                loreListEl.appendChild(appliedHeader);

                appliedLore.forEach(item => {
                    const row = document.createElement("div");
                    row.style.cssText = "background: rgba(46,160,67,0.08); border: 1px solid rgba(46,160,67,0.2); border-radius: 4px; padding: 4px 8px; display: flex; justify-content: space-between; align-items: center; font-size: 0.7rem; color: var(--color-text-muted);";
                    const title = item.name || item.target_name || "Memory Item";
                    const st = item.proposed_status || item.status || "Active";
                    row.innerHTML = `
                        <span><strong>${escapeHtml(title)}</strong>: ${escapeHtml(st)}</span>
                        <span style="color: var(--accent-green); font-size: 0.65rem; font-weight: bold;">Saved in Memory</span>
                    `;
                    loreListEl.appendChild(row);
                });
            }
        }
        
    } catch (err) {
        console.error(err);
    }
}

async function handleRegenerateSessionRecap() {
    const select = document.getElementById("edit-recap-session-select");
    const sessionNum = select ? select.value : "";
    if (!currentCampaignId || !sessionNum) return;

    const dirInput = document.getElementById("regenerate-recap-directive-input");
    const recapDirective = dirInput ? dirInput.value.trim() : "";

    const btn = document.getElementById("regenerate-session-recap-btn");
    if (btn) {
        btn.disabled = true;
        btn.textContent = "⏳ Distilling Recap...";
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${sessionNum}/regenerate-recap`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                recap_directive: recapDirective
            })
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "Failed to regenerate session recap.");
        }
        const data = await res.json();

        await populateSessionEditorDropdown(currentCampaignId, sessionNum);
        await loadCampaignMemory(currentCampaignId);

        const narrativeOutput = document.getElementById("narrative-recap-output");
        if (narrativeOutput && data.generated_recap) {
            narrativeOutput.textContent = data.generated_recap;
        }
    } catch (err) {
        console.error("Regenerate session recap error:", err);
        alert("Failed to regenerate session recap: " + err.message);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = "✨ Regenerate Recap";
        }
    }
}

async function handleRescanSessionLore() {
    const select = document.getElementById("edit-recap-session-select");
    const sessionNum = select ? select.value : "";
    if (!currentCampaignId || !sessionNum) return;

    const btn = document.getElementById("rescan-session-lore-btn");
    if (btn) {
        btn.disabled = true;
        btn.textContent = "⏳ Scanning Transcript & Recap...";
    }
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${sessionNum}/rescan-lore`, {
            method: "POST"
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "Failed to re-scan session lore.");
        }
        await handleSessionSelectChange();
        await checkPendingLoreProposals(currentCampaignId);
    } catch (err) {
        console.error("Rescan session lore error:", err);
        alert("Failed to re-scan session for lore updates: " + err.message);
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = "🔄 Re-Scan Session";
        }
    }
}

async function handleSaveRecapEdit() {
    const select = document.getElementById("edit-recap-session-select");
    const oldSessionNum = select.value;
    if (!oldSessionNum) return;
    
    const newSessionNum = document.getElementById("edit-recap-session-num").value.trim();
    const newRecapText = document.getElementById("edit-recap-text").value.trim();
    
    if (!newSessionNum || !newRecapText) {
        return alert("Session number and recap text cannot be empty.");
    }
    
    const btn = document.getElementById("save-recap-edit-btn");
    btn.disabled = true;
    btn.textContent = "Saving...";
    
    try {
        // 1. Update session recap and chosen title
        const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${oldSessionNum}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                session_number: newSessionNum,
                generated_recap: newRecapText,
                chosen_title: currentSelectedSessionTitle || null
            })
        });
        
        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Failed to update session recap.");
        }

        // 2. Apply checked staged lore updates directly into Campaign Memory
        const cards = document.querySelectorAll("#session-editor-lore-list .inline-lore-card");
        const approvedUpdates = [];
        const approvedDiscoveries = [];

        cards.forEach(card => {
            const cb = card.querySelector(".session-editor-lore-check");
            if (!cb || !cb.checked) return;
            const type = card.dataset.type;
            const idx = parseInt(card.dataset.idx, 10);

            if (type === "status_update" && currentSessionPendingLore?.status_updates?.[idx]) {
                const original = currentSessionPendingLore.status_updates[idx];
                const editedStatus = card.querySelector(".inline-lore-status")?.value.trim();
                const editedNote = card.querySelector(".inline-lore-note")?.value.trim();
                approvedUpdates.push({
                    ...original,
                    proposed_status: editedStatus || original.proposed_status,
                    chronological_note: editedNote || original.chronological_note,
                    session_number: newSessionNum
                });
            } else if (type === "new_discovery" && currentSessionPendingLore?.new_discoveries?.[idx]) {
                const original = currentSessionPendingLore.new_discoveries[idx];
                const editedStatus = card.querySelector(".inline-lore-status")?.value.trim();
                const editedDesc = card.querySelector(".inline-lore-desc")?.value.trim();
                approvedDiscoveries.push({
                    ...original,
                    proposed_status: editedStatus || original.proposed_status,
                    description: editedDesc || original.description
                });
            }
        });

        let appliedCount = 0;
        if (approvedUpdates.length > 0 || approvedDiscoveries.length > 0) {
            try {
                const loreRes = await fetch(`/api/campaigns/${currentCampaignId}/apply-lore-proposals`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        session_number: newSessionNum,
                        approved_updates: approvedUpdates,
                        approved_discoveries: approvedDiscoveries
                    })
                });
                if (loreRes.ok) {
                    const lData = await loreRes.json();
                    appliedCount = lData.applied_count || (approvedUpdates.length + approvedDiscoveries.length);
                }
            } catch (le) {
                console.error("Error applying lore updates during save:", le);
            }
        }
        
        const successMsg = appliedCount > 0 
            ? `Session log updated and ${appliedCount} staged lore item(s) saved to Campaign Memory!`
            : "Session log updated successfully!";
        alert(successMsg);
        
        await populateSessionEditorDropdown(currentCampaignId, newSessionNum);
        await loadCampaignMemory(currentCampaignId);
        await checkPendingLoreProposals(currentCampaignId);
        
    } catch (err) {
        console.error("Save recap edit error:", err);
    } finally {
        btn.disabled = false;
        btn.textContent = "Save Changes";
    }
}

async function handleDeleteRecap() {
    const select = document.getElementById("edit-recap-session-select");
    const sessionNum = select.value;
    if (!sessionNum) return;
    
    if (!confirm(`Are you sure you want to permanently delete Session ${sessionNum}? This cannot be undone.`)) {
        return;
    }
    
    const btn = document.getElementById("delete-recap-btn");
    btn.disabled = true;
    btn.textContent = "Deleting...";
    
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/sessions/${sessionNum}`, {
            method: "DELETE"
        });
        
        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Failed to delete session log.");
        }
        
        alert("Session log deleted successfully!");
        
        await populateSessionEditorDropdown(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
        
    } catch (err) {
        console.error("Delete recap error:", err);
    } finally {
        btn.disabled = false;
        btn.textContent = "Delete Session";
    }
}

// Simple Helper to parse Markdown encounter tables and render as nice clean HTML structure
function renderMarkdownTable(mdText, targetId) {
    const container = document.getElementById(targetId);
    container.innerHTML = "";
    
    if (!mdText || !mdText.includes("|")) {
        container.textContent = mdText;
        return;
    }

    const lines = mdText.split("\n").map(l => l.trim()).filter(l => l);
    const table = document.createElement("table");
    
    let isHeader = true;
    lines.forEach(line => {
        if (line.includes("---")) return; // skip delimiter
        const cells = line.split("|").map(c => c.trim()).filter((c, idx, arr) => idx > 0 && idx < arr.length - 1);
        if (cells.length === 0) return;

        const row = document.createElement("tr");
        cells.forEach(cellText => {
            const cell = document.createElement(isHeader ? "th" : "td");
            cell.innerHTML = cellText.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
            row.appendChild(cell);
        });
        table.appendChild(row);
        isHeader = false;
    });

    container.appendChild(table);
}

// E. Future Session Brainstorming & Prep Scratchpad Engine
let currentPrepCards = [];
let currentOnePagerText = "";
let saveStateTimeout = null;

function autoResizeTextarea(el, minHeight = 60) {
    if (!el) return;
    el.style.overflowY = "hidden";
    el.style.resize = "none";
    el.style.height = "auto";
    const borderOffset = (el.offsetHeight || 0) - (el.clientHeight || 0);
    const targetHeight = Math.max(minHeight, el.scrollHeight + borderOffset);
    el.style.height = targetHeight + "px";
}

function switchLoremasterSubtab(subtabName) {
    const recapsSubpanel = document.getElementById("loremaster-subpanel-recaps");
    const prepSubpanel = document.getElementById("loremaster-subpanel-prep");
    const btnRecaps = document.getElementById("subtab-btn-recaps");
    const btnPrep = document.getElementById("subtab-btn-prep");
    if (!recapsSubpanel || !prepSubpanel) return;

    if (subtabName === "recaps") {
        recapsSubpanel.style.display = "block";
        prepSubpanel.style.display = "none";
        btnRecaps?.classList.add("active");
        btnPrep?.classList.remove("active");
    } else {
        recapsSubpanel.style.display = "none";
        prepSubpanel.style.display = "block";
        btnPrep?.classList.add("active");
        btnRecaps?.classList.remove("active");
    }
    localStorage.setItem("loremaster_subtab", subtabName);
}

function getCategoryColor(stepType) {
    switch (stepType) {
        case "Strong Start": return "#ef4444";
        case "Potential Scene": return "var(--accent-gold)";
        case "Combat / Encounter":
        case "Random Encounter": return "#ef4444";
        case "Social / NPC":
        case "NPC / Obstacle": return "#fb923c";
        case "Exploration / Location":
        case "Fantastic Location": return "#34d399";
        case "Secret / Clue":
        case "Secrets & Clues": return "#38bdf8";
        case "Hazard / Dilemma":
        case "Mechanical Dilemma": return "#f472b6";
        case "Side Hook":
        case "Side Quest": return "#c084fc";
        default: return "var(--accent-gold)";
    }
}

function handleAddCard() {
    const newCard = {
        id: "card-" + Date.now(),
        step_type: "Potential Scene",
        title: "",
        description: "",
        mechanical_notes: "",
        prompt: ""
    };
    currentPrepCards.push(newCard);
    renderPrepCards(currentPrepCards);
    saveCurrentBrainstormState();

    setTimeout(() => {
        const cardEl = document.querySelector(`[data-card-id="${newCard.id}"]`);
        if (cardEl) {
            const titleInp = cardEl.querySelector(".prep-card-title");
            if (titleInp) titleInp.focus();
            cardEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
    }, 40);
}

const handleAddManualCard = handleAddCard;

let activeEditingCardId = null;
let cardEditorInitialState = null;
let modalOriginalCardSnapshot = null;

function resetCardEditorTextareaHeights() {
    const descInput = document.getElementById("edit-card-desc-textarea");
    const mechInput = document.getElementById("edit-card-mech-textarea");
    if (descInput) descInput.style.height = "";
    if (mechInput) mechInput.style.height = "";
}

function toggleCardEditorFullscreen() {
    const content = document.getElementById("card-editor-modal-content");
    const btn = document.getElementById("toggle-card-editor-maximize");
    if (!content) return;
    const isMax = content.classList.toggle("maximized");
    resetCardEditorTextareaHeights();
    if (btn) {
        btn.textContent = isMax ? "🗗" : "⛶";
        btn.title = isMax ? "Restore Window Size" : "Toggle Fullscreen / Maximize";
    }
}

function toggleCardEditorLayout() {
    const grid = document.getElementById("card-editor-grid");
    const btn = document.getElementById("toggle-card-editor-layout");
    if (!grid) return;
    const isStacked = grid.classList.toggle("stacked");
    resetCardEditorTextareaHeights();
    if (btn) {
        btn.textContent = isStacked ? "⬌" : "⬍";
        btn.title = isStacked ? "Switch to 2-Column Side-by-Side Layout" : "Switch to Full-Width Stacked Layout";
    }
}

function getCardEditorCurrentState() {
    return {
        cat: document.getElementById("edit-card-category-select")?.value || "",
        title: document.getElementById("edit-card-title-input")?.value || "",
        desc: document.getElementById("edit-card-desc-textarea")?.value || "",
        mech: document.getElementById("edit-card-mech-textarea")?.value || "",
        prompt: document.getElementById("edit-card-prompt-input")?.value || ""
    };
}

function isCardEditorDirty() {
    if (!cardEditorInitialState) return false;
    const cur = getCardEditorCurrentState();
    return (
        cur.cat !== cardEditorInitialState.cat ||
        cur.title !== cardEditorInitialState.title ||
        cur.desc !== cardEditorInitialState.desc ||
        cur.mech !== cardEditorInitialState.mech ||
        cur.prompt !== cardEditorInitialState.prompt
    );
}

function openEditCardModal(cardId) {
    const card = currentPrepCards.find((c, idx) => (c.id || `card-${idx}`) === cardId);
    if (!card) return;
    if (!card.id) card.id = cardId;
    activeEditingCardId = card.id;

    // Capture clean immutable snapshot for cancellation rollback
    modalOriginalCardSnapshot = JSON.parse(JSON.stringify(card));

    const modal = document.getElementById("card-editor-modal");
    const idInput = document.getElementById("edit-card-id-hidden");
    const catSelect = document.getElementById("edit-card-category-select");
    const titleInput = document.getElementById("edit-card-title-input");
    const descInput = document.getElementById("edit-card-desc-textarea");
    const mechInput = document.getElementById("edit-card-mech-textarea");
    const promptInput = document.getElementById("edit-card-prompt-input");
    const statusEl = document.getElementById("edit-card-ai-status");

    resetCardEditorTextareaHeights();

    if (idInput) idInput.value = card.id;
    if (catSelect) catSelect.value = card.step_type || "Potential Scene";
    if (titleInput) titleInput.value = card.title || "";
    if (descInput) descInput.value = card.description || "";
    if (mechInput) mechInput.value = card.mechanical_notes || "";
    if (promptInput) promptInput.value = card.prompt || "";
    if (statusEl) statusEl.textContent = "";

    cardEditorInitialState = getCardEditorCurrentState();

    const idx = currentPrepCards.findIndex((c, i) => (c.id || `card-${i}`) === activeEditingCardId);
    const moveUpBtn = document.getElementById("edit-card-move-up-btn");
    const moveDownBtn = document.getElementById("edit-card-move-down-btn");
    if (moveUpBtn) moveUpBtn.disabled = (idx <= 0);
    if (moveDownBtn) moveDownBtn.disabled = (idx < 0 || idx >= currentPrepCards.length - 1);

    if (modal) {
        modal.classList.add("active");
        modal.style.display = "flex";
    }
    if (titleInput) setTimeout(() => titleInput.focus(), 50);
}

function closeEditCardModal(force = false) {
    if (!force && isCardEditorDirty()) {
        const discard = confirm("Discard unsaved changes to this card?");
        if (!discard) return;
    }

    // If closing without saving, revert card in currentPrepCards back to snapshot
    if (modalOriginalCardSnapshot && activeEditingCardId) {
        const idx = currentPrepCards.findIndex((c, i) => (c.id || `card-${i}`) === activeEditingCardId);
        if (idx !== -1) {
            currentPrepCards[idx] = JSON.parse(JSON.stringify(modalOriginalCardSnapshot));
            renderPrepCards(currentPrepCards);
            saveCurrentBrainstormState();
        }
    }

    const modal = document.getElementById("card-editor-modal");
    if (modal) {
        modal.classList.remove("active");
        modal.style.display = "none";
    }
    const statusEl = document.getElementById("edit-card-ai-status");
    if (statusEl) statusEl.textContent = "";
    activeEditingCardId = null;
    cardEditorInitialState = null;
    modalOriginalCardSnapshot = null;
}

function handleSaveCardModal() {
    if (!activeEditingCardId) return;
    const card = currentPrepCards.find((c, idx) => (c.id || `card-${idx}`) === activeEditingCardId);
    if (!card) return closeEditCardModal(true);

    const catSelect = document.getElementById("edit-card-category-select");
    const titleInput = document.getElementById("edit-card-title-input");
    const descInput = document.getElementById("edit-card-desc-textarea");
    const mechInput = document.getElementById("edit-card-mech-textarea");
    const promptInput = document.getElementById("edit-card-prompt-input");

    if (catSelect) card.step_type = catSelect.value;
    if (titleInput) card.title = titleInput.value.trim();
    if (descInput) card.description = descInput.value;
    if (mechInput) card.mechanical_notes = mechInput.value;
    if (promptInput) card.prompt = promptInput.value.trim();

    // Clear snapshot so closeEditCardModal does not rollback
    modalOriginalCardSnapshot = null;

    renderPrepCards(currentPrepCards);
    saveCurrentBrainstormState();
    closeEditCardModal(true);
}

async function handleModalAiRefine() {
    if (!activeEditingCardId) return;
    const card = currentPrepCards.find((c, idx) => (c.id || `card-${idx}`) === activeEditingCardId);
    if (!card) return;
    if (!currentCampaignId) return alert("Select an active campaign first.");

    const catSelect = document.getElementById("edit-card-category-select");
    const titleInput = document.getElementById("edit-card-title-input");
    const descInput = document.getElementById("edit-card-desc-textarea");
    const mechInput = document.getElementById("edit-card-mech-textarea");
    const promptInput = document.getElementById("edit-card-prompt-input");
    const refineBtn = document.getElementById("edit-card-ai-refine-btn");
    const statusEl = document.getElementById("edit-card-ai-status");

    // Gather staged values from form inputs
    const stagedCard = {
        id: card.id,
        step_type: catSelect ? catSelect.value : card.step_type,
        title: titleInput ? titleInput.value.trim() : card.title,
        description: descInput ? descInput.value : card.description,
        mechanical_notes: mechInput ? mechInput.value : card.mechanical_notes,
        prompt: promptInput ? promptInput.value.trim() : card.prompt
    };

    const directive = (stagedCard.prompt || "").trim() || (stagedCard.title || "").trim() || stagedCard.step_type;

    if (refineBtn) {
        refineBtn.disabled = true;
        refineBtn.innerHTML = `<span>⏳</span> Refining...`;
    }
    if (statusEl) {
        statusEl.style.color = "var(--accent-gold)";
        statusEl.textContent = "✨ The Loremaster & The Smith are fleshing out narrative & mechanics...";
    }

    try {
        const res = await fetch("/api/story/brainstorm/refine", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                card: stagedCard,
                refinement_directive: directive,
                auto_commit: false
            })
        });

        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || "Server error while refining card.");
        }

        const data = await res.json();
        if (data.card) {
            // Check if user directive explicitly asked to change the title
            const isTitleChange = directive && /\b(rename|title|call it|named|name this|retitled)\b/i.test(directive);
            if (isTitleChange && data.card.title && titleInput) {
                titleInput.value = data.card.title;
            } else if (titleInput && stagedCard.title) {
                titleInput.value = stagedCard.title;
            }

            if (descInput && data.card.description) {
                descInput.value = data.card.description;
            }
            if (mechInput && data.card.mechanical_notes) {
                mechInput.value = data.card.mechanical_notes;
            }
            if (catSelect && data.card.step_type) {
                catSelect.value = data.card.step_type;
            }

            if (statusEl) {
                statusEl.style.color = "var(--accent-green)";
                statusEl.textContent = "✓ Refined preview ready! Review above and click 'Save Changes' to commit, or 'Cancel' to revert.";
                setTimeout(() => {
                    if (statusEl && statusEl.textContent.includes("✓")) {
                        statusEl.textContent = "";
                    }
                }, 6000);
            }
        }
    } catch (err) {
        console.error("handleModalAiRefine error:", err);
        if (statusEl) {
            statusEl.style.color = "#f87171";
            statusEl.textContent = "Error: " + err.message;
        }
    } finally {
        if (refineBtn) {
            refineBtn.disabled = false;
            refineBtn.innerHTML = `<span>✨</span> Refine with AI`;
        }
    }
}

function moveCardUp(cardId) {
    const idx = currentPrepCards.findIndex((c, i) => (c.id || `card-${i}`) === cardId);
    if (idx <= 0) return;
    const temp = currentPrepCards[idx];
    currentPrepCards[idx] = currentPrepCards[idx - 1];
    currentPrepCards[idx - 1] = temp;
    renderPrepCards(currentPrepCards);
    saveCurrentBrainstormState();
    if (activeEditingCardId === cardId) {
        const moveUpBtn = document.getElementById("edit-card-move-up-btn");
        const moveDownBtn = document.getElementById("edit-card-move-down-btn");
        const newIdx = idx - 1;
        if (moveUpBtn) moveUpBtn.disabled = (newIdx <= 0);
        if (moveDownBtn) moveDownBtn.disabled = (newIdx >= currentPrepCards.length - 1);
    }
}

function moveCardDown(cardId) {
    const idx = currentPrepCards.findIndex((c, i) => (c.id || `card-${i}`) === cardId);
    if (idx < 0 || idx >= currentPrepCards.length - 1) return;
    const temp = currentPrepCards[idx];
    currentPrepCards[idx] = currentPrepCards[idx + 1];
    currentPrepCards[idx + 1] = temp;
    renderPrepCards(currentPrepCards);
    saveCurrentBrainstormState();
    if (activeEditingCardId === cardId) {
        const moveUpBtn = document.getElementById("edit-card-move-up-btn");
        const moveDownBtn = document.getElementById("edit-card-move-down-btn");
        const newIdx = idx + 1;
        if (moveUpBtn) moveUpBtn.disabled = (newIdx <= 0);
        if (moveDownBtn) moveDownBtn.disabled = (newIdx >= currentPrepCards.length - 1);
    }
}

let cachedBattleMaps = [];

async function loadCampaignBattleMaps(campaignId) {
    if (!campaignId) {
        cachedBattleMaps = [];
        return [];
    }
    try {
        const res = await fetch(`/api/campaigns/${campaignId}/battle-maps`);
        cachedBattleMaps = res.ok ? await res.json() : [];
    } catch (e) {
        console.warn("loadCampaignBattleMaps warning:", e);
    }
    return cachedBattleMaps;
}

window.refreshPrepCardsBattleMaps = async function() {
    if (!currentCampaignId) return;
    await loadCampaignBattleMaps(currentCampaignId);
    renderPrepCards(currentPrepCards);
};

async function pushBattleMapToCloud(mapId, includeGrid = true, btnEl = null) {
    if (!currentCampaignId || !mapId) return;
    const origText = btnEl ? btnEl.innerHTML : "";
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = "⏳ Syncing...";
    }
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/battle-maps/${mapId}/upload-cloud`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ include_grid: Boolean(includeGrid) })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(data.detail || `Server returned ${res.status}`);
        }
        if (data.cloud_image_url) {
            navigator.clipboard?.writeText(data.cloud_image_url).catch(() => {});
        }
        await window.refreshPrepCardsBattleMaps();
        alert(`${data.message}${data.cloud_image_url ? `\n\nCloud URL copied to clipboard:\n${data.cloud_image_url}` : ""}`);
    } catch (err) {
        console.error("Battle map cloud upload failed:", err);
        alert("Failed to sync battle map to cloud storage: " + err.message);
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = origText || "☁️ Push Cloud";
        }
    }
}

async function revertBattleMapFromCloud(mapId, btnEl = null) {
    if (!currentCampaignId || !mapId) return;
    if (!confirm("Delete this battle map from remote Cloud Storage? Your local copy will remain intact.")) {
        return;
    }
    const origText = btnEl ? btnEl.innerHTML : "";
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = "⏳ Removing...";
    }
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/battle-maps/${mapId}/revert-cloud`, {
            method: "POST"
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(data.detail || `Server returned ${res.status}`);
        }
        await window.refreshPrepCardsBattleMaps();
        alert(data.message || "Removed remote cloud map and reverted to local storage.");
    } catch (err) {
        console.error("Battle map cloud revert failed:", err);
        alert("Failed to delete battle map from cloud storage: " + err.message);
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = origText || "🗑️ Del Cloud";
        }
    }
}

function renderPrepCards(cards) {
    currentPrepCards = Array.isArray(cards) ? cards : [];
    const container = document.getElementById("brainstorm-cards-container");
    if (!container) return;

    if (currentPrepCards.length === 0) {
        container.innerHTML = `
            <div id="storyboard-output" style="font-size: 0.85rem; color: var(--color-text-muted); font-style: italic; padding: 28px 16px; text-align: center; border: 1px dashed var(--border-color); border-radius: 8px; background: rgba(0,0,0,0.15);">
                No prep cards in this scratchpad yet.<br>
                Type overall session ideas above and click "✨ Generate Cards from Notes", or click below to build one manually.<br>
                <button type="button" class="primary" style="margin-top: 12px; font-size: 0.82rem; padding: 7px 18px; background: var(--accent-green); border-color: var(--accent-green-glow); cursor: pointer; font-weight: bold;" onclick="handleAddCard()">➕ Add Manual Card</button>
            </div>
        `;
        return;
    }

    container.innerHTML = "";

    currentPrepCards.forEach((card, index) => {
        if (!card.id) {
            card.id = `card-${Date.now()}-${index}`;
        }
        const cardEl = document.createElement("div");
        cardEl.className = "prep-card";
        const cardId = card.id;
        cardEl.setAttribute("data-card-id", cardId);

        const typeColor = getCategoryColor(card.step_type || "Potential Scene");
        cardEl.style.borderLeft = `3px solid ${typeColor}`;

        cardEl.innerHTML = `
            <div class="prep-card-header">
                <div style="display: flex; align-items: center; gap: 8px; flex: 1; flex-wrap: wrap;">
                    <select class="prep-card-category-select" style="border-color: ${typeColor}; color: ${typeColor};" title="Classify this prep beat">
                        <option value="Potential Scene" ${card.step_type === "Potential Scene" ? "selected" : ""}>🎭 Potential Scene</option>
                        <option value="Combat / Encounter" ${card.step_type === "Combat / Encounter" || card.step_type === "Random Encounter" ? "selected" : ""}>⚔️ Combat / Encounter</option>
                        <option value="Social / NPC" ${card.step_type === "Social / NPC" || card.step_type === "NPC / Obstacle" ? "selected" : ""}>🗣️ Social / NPC</option>
                        <option value="Exploration / Location" ${card.step_type === "Exploration / Location" || card.step_type === "Fantastic Location" ? "selected" : ""}>🏰 Exploration / Location</option>
                        <option value="Secret / Clue" ${card.step_type === "Secret / Clue" || card.step_type === "Secrets & Clues" ? "selected" : ""}>📜 Secret / Clue</option>
                        <option value="Hazard / Dilemma" ${card.step_type === "Hazard / Dilemma" || card.step_type === "Mechanical Dilemma" ? "selected" : ""}>⚙️ Hazard / Dilemma</option>
                        <option value="Strong Start" ${card.step_type === "Strong Start" ? "selected" : ""}>💥 Strong Start</option>
                        <option value="Side Hook" ${card.step_type === "Side Hook" || card.step_type === "Side Quest" ? "selected" : ""}>🗺️ Side Hook</option>
                        <option value="Custom / Other" ${card.step_type === "Custom / Other" ? "selected" : ""}>✨ Custom / Other</option>
                    </select>
                    <input type="text" class="prep-card-title" value="${escapeHtml(card.title || '')}" placeholder="Card Title (e.g. Crossing the Serpent Skerries)..." style="flex: 1; min-width: 200px;">
                </div>
                <div style="display: flex; align-items: center; gap: 5px;">
                    <button type="button" class="btn-card-move btn-card-move-up" title="Move card earlier in timeline" ${index === 0 ? "disabled" : ""}>▲</button>
                    <button type="button" class="btn-card-move btn-card-move-down" title="Move card later in timeline" ${index === currentPrepCards.length - 1 ? "disabled" : ""}>▼</button>
                    <button type="button" class="btn-edit-card" title="Open full card editor modal">✏️ Edit</button>
                    <button type="button" class="btn-delete-card" title="Delete Card" style="font-size: 0.9rem; background: none; border: none; color: var(--color-text-muted); cursor: pointer; padding: 4px 6px; line-height: 1;">✕</button>
                </div>
            </div>

            <!-- Per-Card AI Prompting & Fleshing Out Field -->
            <div class="prep-card-prompt-row">
                <input type="text" class="prep-card-prompt-input" value="${escapeHtml(card.prompt || '')}" placeholder="Prompt AI for specifics (e.g. 'sahuagin boarding party climbing hull', 'storm navigation DC 14')...">
                <button type="button" class="prep-card-fleshout-btn" title="Ask AI to flesh out or refine this card's narrative & mechanics">✨ Flesh Out Beat</button>
            </div>

            <div>
                <div class="prep-card-field-label">📝 Narrative & Situation</div>
                <textarea class="prep-card-desc" rows="3" placeholder="Narrative description, sensory details, and situation...">${escapeHtml(card.description || '')}</textarea>
            </div>

            <div>
                <div class="prep-card-field-label" style="color: var(--accent-gold);">⚙️ Mechanics, Checks & DCs</div>
                <textarea class="prep-card-mech" rows="2" placeholder="Mechanics, skill checks, DCs, hazards, or creature suggestions (optional)...">${escapeHtml(card.mechanical_notes || '')}</textarea>
            </div>

            <!-- Bestiary Adversaries Tray -->
            <div class="prep-card-monsters-tray" data-card-id="${cardId}">
                <span class="prep-card-monsters-label">👾 Bestiary:</span>
                <div class="prep-card-monsters-list" style="display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center;"></div>
                <button type="button" class="monster-pill-add btn-detect-monsters" title="Detect all adversaries in this beat and link/forge their stat blocks">🔍 Detect Adversaries</button>
                <button type="button" class="monster-pill-add btn-attach-bestiary-monster" title="Attach an existing NPC or monster from this campaign's Bestiary">📚 + From Bestiary</button>
                <select class="prep-bestiary-picker" style="display: none;" aria-label="Select a Bestiary creature to attach">
                    <option value="">-- Select from Bestiary --</option>
                </select>
                <button type="button" class="monster-pill-add btn-add-custom-monster" title="Manually add and forge an adversary for this card">+ Custom</button>
            </div>

            <!-- Linked Battle Maps Tray -->
            <div class="prep-card-maps-tray" data-card-id="${cardId}">
                <span class="prep-card-monsters-label">🗺️ Battle Map:</span>
                <div class="prep-card-maps-list" style="display: inline-flex; flex-wrap: wrap; gap: 8px; align-items: center;"></div>
                <button type="button" class="monster-pill-add btn-attach-card-map" title="Open Tactical Battle Map Builder linked to this story beat">+ Build / Attach Map</button>
            </div>
        `;

        const categorySelect = cardEl.querySelector(".prep-card-category-select");
        const titleInput = cardEl.querySelector(".prep-card-title");
        const promptInput = cardEl.querySelector(".prep-card-prompt-input");
        const fleshoutBtn = cardEl.querySelector(".prep-card-fleshout-btn");
        const descInput = cardEl.querySelector(".prep-card-desc");
        const mechInput = cardEl.querySelector(".prep-card-mech");
        const editBtn = cardEl.querySelector(".btn-edit-card");
        const moveUpBtn = cardEl.querySelector(".btn-card-move-up");
        const moveDownBtn = cardEl.querySelector(".btn-card-move-down");
        const deleteBtn = cardEl.querySelector(".btn-delete-card");
        const monstersListEl = cardEl.querySelector(".prep-card-monsters-list");
        const detectMonstersBtn = cardEl.querySelector(".btn-detect-monsters");
        const attachBestiaryBtn = cardEl.querySelector(".btn-attach-bestiary-monster");
        const bestiaryPicker = cardEl.querySelector(".prep-bestiary-picker");
        const addCustomMonsterBtn = cardEl.querySelector(".btn-add-custom-monster");
        const mapsListEl = cardEl.querySelector(".prep-card-maps-list");
        const attachMapBtn = cardEl.querySelector(".btn-attach-card-map");

        const renderCardBattleMaps = () => {
            if (!mapsListEl) return;
            mapsListEl.innerHTML = "";
            const normTitle = (card.title || "").trim().toLowerCase();
            const linkedMaps = (cachedBattleMaps || []).filter(m =>
                m.prep_card_id && (
                    m.prep_card_id === cardId ||
                    (normTitle && m.prep_card_id.trim().toLowerCase() === normTitle)
                )
            );
            if (linkedMaps.length === 0) {
                mapsListEl.innerHTML = `<span style="font-size: 0.72rem; color: var(--color-text-muted); font-style: italic;">No map attached</span>`;
                return;
            }
            linkedMaps.forEach(m => {
                const pill = document.createElement("div");
                pill.className = "prep-card-map-item";
                const thumbSrc = m.thumbnail_url || m.image_url || "/static/monkToken_Lvl8.png";
                const hasCloud = Boolean(m.cloud_image_url);
                const cloudActionHtml = hasCloud
                    ? `<button type="button" class="prep-card-map-btn cloud-synced btn-map-revert-cloud" title="Synced to Cloud (${escapeHtml(m.cloud_image_url)}). Click to delete remote copy and revert to local.">☁️ Cloud Synced (🗑️ Del)</button>`
                    : (m.image_url ? `<button type="button" class="prep-card-map-btn btn-map-push-cloud" style="border-color: #38bdf8; color: #38bdf8;" title="Upload this battle map to your configured Cloud Storage 'maps' folder">☁️ Push Cloud</button>` : "");
                const vttUrl = m.cloud_image_url || (m.image_url ? `${window.location.origin}${m.image_url}` : "");
                const copyBtnHtml = vttUrl
                    ? `<button type="button" class="prep-card-map-btn btn-map-copy-url" data-url="${escapeHtml(vttUrl)}" title="Copy ${hasCloud ? 'Cloud VTT' : 'local'} URL for AboveVTT / Foundry">📋 Map URL</button>`
                    : "";
                const dlBtnHtml = m.image_url
                    ? `<button type="button" class="prep-card-map-btn btn-map-download-webp" title="Download full-resolution WebP (with 5ft grid if Grid is checked)">📥 WebP</button>`
                    : "";

                pill.innerHTML = `
                    <img src="${escapeHtml(thumbSrc)}" class="prep-card-map-thumb" alt="${escapeHtml(m.name)}">
                    <span style="font-weight: 600; color: var(--accent-gold);">${escapeHtml(m.name)}</span>
                    <span style="color: var(--color-text-muted); font-size: 0.68rem;">${m.grid_width}x${m.grid_height}</span>
                    <button type="button" class="prep-card-map-btn btn-open-linked-map" title="Open '${escapeHtml(m.name)}' in Tactical Battle Map Builder">🗺️ Open</button>
                    <label style="display: inline-flex; align-items: center; gap: 3px; font-size: 0.69rem; color: var(--color-text-muted); cursor: pointer;" title="Bake crisp 5ft grid lines into downloaded and cloud-synced WebP">
                        <input type="checkbox" class="chk-map-cloud-grid" checked> Grid
                    </label>
                    ${cloudActionHtml}
                    ${copyBtnHtml}
                    ${dlBtnHtml}
                `;

                const getGridChecked = () => pill.querySelector(".chk-map-cloud-grid")?.checked ?? true;
                pill.querySelector(".btn-open-linked-map")?.addEventListener("click", () => {
                    if (window.BattleMapBuilder) window.BattleMapBuilder.open(m.id);
                });
                pill.querySelector(".btn-map-push-cloud")?.addEventListener("click", (e) => {
                    pushBattleMapToCloud(m.id, getGridChecked(), e.currentTarget);
                });
                pill.querySelector(".btn-map-revert-cloud")?.addEventListener("click", (e) => {
                    revertBattleMapFromCloud(m.id, e.currentTarget);
                });
                pill.querySelector(".btn-map-copy-url")?.addEventListener("click", (e) => {
                    const u = e.currentTarget.getAttribute("data-url");
                    if (u && navigator.clipboard) {
                        navigator.clipboard.writeText(u);
                        const orig = e.currentTarget.innerHTML;
                        e.currentTarget.innerHTML = "✅ Copied!";
                        setTimeout(() => { e.currentTarget.innerHTML = orig; }, 1500);
                    }
                });
                pill.querySelector(".btn-map-download-webp")?.addEventListener("click", () => {
                    window.location.href = `/api/campaigns/${currentCampaignId}/battle-maps/${m.id}/download?include_grid=${getGridChecked()}`;
                });

                mapsListEl.appendChild(pill);
            });
        };

        renderCardBattleMaps();

        if (attachMapBtn) {
            attachMapBtn.addEventListener("click", () => {
                if (window.BattleMapBuilder) {
                    window.BattleMapBuilder.open(null, { prepCardId: cardId, newMap: true });
                }
            });
        }

        const renderCardMonsters = () => {
            if (!monstersListEl) return;
            monstersListEl.innerHTML = "";
            const monsters = Array.isArray(card.monsters) ? card.monsters : [];
            if (monsters.length === 0) {
                monstersListEl.innerHTML = `<span style="font-size: 0.72rem; color: var(--color-text-muted); font-style: italic;">None linked yet</span>`;
                return;
            }

            monsters.forEach((m, idx) => {
                if (m.in_bestiary) {
                    const pill = document.createElement("span");
                    pill.className = "monster-pill monster-pill-existing";
                    pill.title = "Saved in Campaign Bestiary. Click to copy VTT stat sheet or select in Art Studio.";
                    pill.innerHTML = `<span>✓ ${escapeHtml(m.name)} (CR ${escapeHtml(m.cr || '1')})</span><button type="button" class="monster-pill-remove" title="Remove from this prep card" aria-label="Remove ${escapeHtml(m.name)}">&times;</button>`;
                    pill.addEventListener("click", (e) => {
                        if (e.target.closest(".monster-pill-remove")) return;
                        const ent = (cachedBestiary || []).find(b => (b.name && b.name.toLowerCase() === m.name.toLowerCase()) || b.id === m.entity_id);
                        if (ent && ent.stat_block && ent.stat_block.vtt_markdown) {
                            copyVttStatBlockToClipboard(ent.stat_block.vtt_markdown, getBestiaryCloudMediaUrls(ent));
                            alert(`Copied '${ent.name}' VTT stat block to clipboard!\nAvailable for tokens/portraits in The Artist.`);
                        } else {
                            alert(`'${m.name}' is recorded in Campaign Bestiary.`);
                        }
                    });
                    pill.querySelector(".monster-pill-remove").addEventListener("click", (e) => {
                        e.stopPropagation();
                        card.monsters.splice(idx, 1);
                        renderCardMonsters();
                        debounceSaveBrainstormState();
                    });
                    monstersListEl.appendChild(pill);
                } else {
                    const wrap = document.createElement("span");
                    wrap.className = "monster-pill-wrap";
                    const forgeBtn = document.createElement("button");
                    forgeBtn.type = "button";
                    forgeBtn.className = "monster-pill monster-pill-forge";
                    forgeBtn.title = "Click to forge standalone stat block to Bestiary DB";
                    forgeBtn.textContent = `➕ Forge ${m.name} (CR ${m.cr || '1'})`;
                    forgeBtn.addEventListener("click", async () => {
                        if (!currentCampaignId) return alert("Select an active campaign first.");
                        forgeBtn.disabled = true;
                        forgeBtn.textContent = `Forging ${m.name}...`;
                        try {
                            const res = await fetch("/api/story/brainstorm/forge-card-monster", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({
                                    campaign_id: currentCampaignId,
                                    card: card,
                                    monster_name: m.name,
                                    cr: m.cr || "1"
                                })
                            });
                            if (!res.ok) {
                                const err = await res.json().catch(() => ({}));
                                throw new Error(err.detail || "Failed to forge monster");
                            }
                            const forged = await res.json();
                            m.in_bestiary = true;
                            m.entity_id = forged.entity_id;
                            m.cr = forged.cr;
                            await loadBestiaryList(currentCampaignId);
                            renderCardMonsters();
                            debounceSaveBrainstormState();
                            alert(`Monster '${forged.name}' (CR ${forged.cr}) ${forged.reused ? 'linked from existing Bestiary' : 'forged and saved to Bestiary'}! Ready for VTT tokens in Art Studio.`);
                        } catch (err) {
                            console.error("Forge monster error:", err);
                            alert("Error forging monster: " + err.message);
                            forgeBtn.disabled = false;
                            forgeBtn.textContent = `➕ Forge ${m.name} (CR ${m.cr || '1'})`;
                        }
                    });
                    const removeBtn = document.createElement("button");
                    removeBtn.type = "button";
                    removeBtn.className = "monster-pill-remove";
                    removeBtn.title = "Remove from this prep card";
                    removeBtn.setAttribute("aria-label", `Remove ${m.name}`);
                    removeBtn.innerHTML = "&times;";
                    removeBtn.addEventListener("click", (e) => {
                        e.stopPropagation();
                        card.monsters.splice(idx, 1);
                        renderCardMonsters();
                        debounceSaveBrainstormState();
                    });
                    wrap.appendChild(forgeBtn);
                    wrap.appendChild(removeBtn);
                    monstersListEl.appendChild(wrap);
                }
            });
        };

        renderCardMonsters();

        if (detectMonstersBtn) {
            detectMonstersBtn.addEventListener("click", async () => {
                if (!currentCampaignId) return alert("Select an active campaign first.");
                detectMonstersBtn.disabled = true;
                detectMonstersBtn.textContent = "Detecting...";
                try {
                    const res = await fetch("/api/story/brainstorm/detect-monsters", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            campaign_id: currentCampaignId,
                            card: card
                        })
                    });
                    if (!res.ok) throw new Error("Failed to detect monsters");
                    const data = await res.json();
                    if (data.monsters && data.monsters.length > 0) {
                        card.monsters = data.monsters;
                        renderCardMonsters();
                        debounceSaveBrainstormState();
                    } else {
                        alert("No combat adversaries or monsters detected in this beat.");
                    }
                } catch (err) {
                    console.error("Detect error:", err);
                    alert("Adversary detection failed: " + err.message);
                } finally {
                    detectMonstersBtn.disabled = false;
                    detectMonstersBtn.textContent = "🔍 Detect Adversaries";
                }
            });
        }

        if (attachBestiaryBtn && bestiaryPicker) {
            attachBestiaryBtn.addEventListener("click", async () => {
                if (bestiaryPicker.style.display !== "none") {
                    bestiaryPicker.style.display = "none";
                    return;
                }
                if ((!cachedBestiary || cachedBestiary.length === 0) && currentCampaignId) {
                    attachBestiaryBtn.disabled = true;
                    try {
                        await loadBestiaryList(currentCampaignId);
                    } finally {
                        attachBestiaryBtn.disabled = false;
                    }
                }
                const existing = Array.isArray(card.monsters) ? card.monsters : [];
                const available = (cachedBestiary || [])
                    .filter(ent => !existing.some(m =>
                        (m.entity_id && String(m.entity_id) === String(ent.id))
                        || (m.name && ent.name && m.name.trim().toLowerCase() === ent.name.trim().toLowerCase())
                    ))
                    .slice()
                    .sort((a, b) => (a.name || "").localeCompare(b.name || ""));

                bestiaryPicker.innerHTML = "";
                const placeholderOpt = document.createElement("option");
                placeholderOpt.value = "";
                placeholderOpt.textContent = available.length > 0
                    ? "-- Select from Bestiary --"
                    : ((cachedBestiary || []).length === 0 ? "No Bestiary entries yet" : "All Bestiary entries already linked");
                bestiaryPicker.appendChild(placeholderOpt);

                available.forEach(ent => {
                    const opt = document.createElement("option");
                    opt.value = String(ent.id);
                    const crVal = (ent.stat_block && ent.stat_block.cr) || ent.cr || "—";
                    opt.textContent = `${ent.name} (CR ${crVal} · ${ent.status || "Active"})`;
                    bestiaryPicker.appendChild(opt);
                });

                bestiaryPicker.value = "";
                bestiaryPicker.style.display = "inline-block";
                bestiaryPicker.focus();
            });

            bestiaryPicker.addEventListener("change", () => {
                const chosenId = bestiaryPicker.value;
                if (!chosenId) return;
                const ent = (cachedBestiary || []).find(b => String(b.id) === String(chosenId));
                if (ent) {
                    if (!Array.isArray(card.monsters)) card.monsters = [];
                    card.monsters.push({
                        name: ent.name,
                        cr: String((ent.stat_block && ent.stat_block.cr) || ent.cr || "1"),
                        in_bestiary: true,
                        entity_id: ent.id
                    });
                    renderCardMonsters();
                    debounceSaveBrainstormState();
                }
                bestiaryPicker.value = "";
                bestiaryPicker.style.display = "none";
            });

            bestiaryPicker.addEventListener("keydown", (e) => {
                if (e.key === "Escape") {
                    bestiaryPicker.style.display = "none";
                }
            });

            bestiaryPicker.addEventListener("blur", () => {
                setTimeout(() => {
                    if (document.activeElement !== bestiaryPicker && document.activeElement !== attachBestiaryBtn) {
                        bestiaryPicker.style.display = "none";
                    }
                }, 120);
            });
        }

        if (addCustomMonsterBtn) {
            addCustomMonsterBtn.addEventListener("click", () => {
                const customName = prompt("Enter creature name to forge (e.g. 'Abyssal Siren', 'Sahuagin Priest'):");
                if (!customName || !customName.trim()) return;
                const customCr = prompt(`Enter Challenge Rating (CR) for ${customName}:`, "1") || "1";
                if (!card.monsters) card.monsters = [];
                card.monsters.push({
                    name: customName.trim(),
                    cr: customCr.trim(),
                    in_bestiary: false
                });
                renderCardMonsters();
                debounceSaveBrainstormState();
            });
        }

        if (categorySelect) {
            categorySelect.addEventListener("change", (e) => {
                card.step_type = e.target.value;
                const newColor = getCategoryColor(card.step_type);
                categorySelect.style.borderColor = newColor;
                categorySelect.style.color = newColor;
                cardEl.style.borderLeft = `3px solid ${newColor}`;
                debounceSaveBrainstormState();
            });
        }

        if (titleInput) {
            titleInput.addEventListener("input", (e) => {
                card.title = e.target.value;
                debounceSaveBrainstormState();
            });
        }

        if (promptInput) {
            promptInput.addEventListener("input", (e) => {
                card.prompt = e.target.value;
                debounceSaveBrainstormState();
            });
            promptInput.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                    e.preventDefault();
                    if (fleshoutBtn) fleshoutBtn.click();
                }
            });
        }

        if (descInput) {
            descInput.addEventListener("input", (e) => {
                card.description = e.target.value;
                autoResizeTextarea(descInput, 80);
                debounceSaveBrainstormState();
            });
            setTimeout(() => autoResizeTextarea(descInput, 80), 0);
        }

        if (mechInput) {
            mechInput.addEventListener("input", (e) => {
                card.mechanical_notes = e.target.value;
                autoResizeTextarea(mechInput, 54);
                debounceSaveBrainstormState();
            });
            setTimeout(() => autoResizeTextarea(mechInput, 54), 0);
        }

        if (deleteBtn) {
            deleteBtn.addEventListener("click", () => {
                currentPrepCards = currentPrepCards.filter((c, i) => (c.id || `card-${i}`) !== cardId);
                renderPrepCards(currentPrepCards);
                saveCurrentBrainstormState();
            });
        }

        if (editBtn) {
            editBtn.addEventListener("click", () => openEditCardModal(cardId));
        }

        if (moveUpBtn) {
            moveUpBtn.addEventListener("click", () => moveCardUp(cardId));
        }

        if (moveDownBtn) {
            moveDownBtn.addEventListener("click", () => moveCardDown(cardId));
        }

        if (fleshoutBtn) {
            fleshoutBtn.addEventListener("click", async () => {
                const promptDirective = (card.prompt || "").trim() || (card.title || "").trim() || card.step_type;
                if (!currentCampaignId) return alert("Select an active campaign first.");

                fleshoutBtn.disabled = true;
                fleshoutBtn.textContent = "Fleshing out...";

                try {
                    const res = await fetch("/api/story/brainstorm/refine", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            campaign_id: currentCampaignId,
                            card: card,
                            refinement_directive: promptDirective
                        })
                    });
                    if (!res.ok) {
                        const errData = await res.json().catch(() => ({}));
                        throw new Error(errData.detail || "Server error");
                    }
                    const data = await res.json();
                    if (data.card) {
                        card.title = data.card.title || card.title;
                        card.description = data.card.description || card.description;
                        card.mechanical_notes = data.card.mechanical_notes || card.mechanical_notes;
                        card.step_type = data.card.step_type || card.step_type;
                        renderPrepCards(currentPrepCards);
                        saveCurrentBrainstormState();

                        // Auto-detect monsters if adversaries mentioned
                        if (detectMonstersBtn && (card.mechanical_notes || "").toLowerCase().includes("cr")) {
                            setTimeout(() => {
                                const newCardEl = document.querySelector(`[data-card-id="${cardId}"]`);
                                const newDetectBtn = newCardEl?.querySelector(".btn-detect-monsters");
                                if (newDetectBtn) newDetectBtn.click();
                            }, 100);
                        }
                    }
                } catch (err) {
                    console.error("Flesh out card error:", err);
                    alert("AI flesh-out failed: " + err.message);
                } finally {
                    fleshoutBtn.disabled = false;
                    fleshoutBtn.textContent = "✨ Flesh Out Beat";
                }
            });
        }

        container.appendChild(cardEl);
    });

    requestAnimationFrame(() => {
        container.querySelectorAll(".prep-card-desc").forEach(el => autoResizeTextarea(el, 80));
        container.querySelectorAll(".prep-card-mech").forEach(el => autoResizeTextarea(el, 54));
    });
}

function debounceSaveBrainstormState() {
    clearTimeout(saveStateTimeout);
    saveStateTimeout = setTimeout(() => {
        saveCurrentBrainstormState();
    }, 1000);
}

async function saveCurrentBrainstormState() {
    if (!currentCampaignId) return;
    const notesInput = document.getElementById("storyboard-notes");
    const notes = notesInput ? notesInput.value : "";
    try {
        await fetch("/api/story/brainstorm/save-state", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                cards: currentPrepCards,
                notes: notes,
                compiled_one_pager: currentOnePagerText
            })
        });
    } catch (e) {
        console.error("saveCurrentBrainstormState error:", e);
    }
}

async function handleGenerateStoryboard() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const notesInput = document.getElementById("storyboard-notes");
    const notes = notesInput ? notesInput.value.trim() : "";
    const presetSelect = document.getElementById("prep-preset-select");
    const preset = presetSelect ? presetSelect.value : "freeform";
    const appendToggle = document.getElementById("prep-append-toggle");
    const append = appendToggle ? appendToggle.checked : false;

    const btn = document.getElementById("generate-storyboard-btn");
    const statusEl = document.getElementById("storyboard-status");
    if (btn) btn.disabled = true;
    if (btn) btn.textContent = "Generating...";
    if (statusEl) statusEl.textContent = "The Loremaster is crafting your session prep beats...";

    try {
        const res = await fetch("/api/story/storyboard", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                user_notes: notes,
                preset: preset,
                append: append
            })
        });

        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || "Failed to generate session prep cards");
        }

        const data = await res.json();
        currentPrepCards = data.cards || [];
        currentOnePagerText = data.storyboard || "";

        renderPrepCards(currentPrepCards);
        if (statusEl) {
            statusEl.textContent = `Generated ${currentPrepCards.length} cards! Ready to review and flesh out.`;
            setTimeout(() => { if (statusEl) statusEl.textContent = ""; }, 4000);
        }
    } catch (err) {
        console.error("handleGenerateStoryboard error:", err);
        if (statusEl) statusEl.textContent = "Error: " + err.message;
        alert("Failed to generate session prep cards: " + err.message);
    } finally {
        if (btn) btn.disabled = false;
        if (btn) btn.textContent = "✨ Generate Cards from Notes";
    }
}

function handleCompileOnePager() {
    if (!currentPrepCards || currentPrepCards.length === 0) {
        return alert("There are no prep cards in your scratchpad to compile. Click '➕ Add Manual Card' or generate cards first.");
    }

    const campSelect = document.getElementById("campaign-select");
    const campName = campSelect && campSelect.selectedOptions[0] ? campSelect.selectedOptions[0].textContent.split(" [")[0] : "Campaign";
    const presetSelect = document.getElementById("prep-preset-select");
    const isLazyDm = presetSelect && presetSelect.value === "lazy_dm";

    let md = `# Session Prep Notes: ${campName}\n`;
    if (isLazyDm) {
        md += `*Framework adapted from the Lazy GM's Resource Document (Sly Flourish / Michael E. Shea)*\n\n`;
    } else {
        md += `\n`;
    }

    currentPrepCards.forEach((c, idx) => {
        md += `### ${idx + 1}. [${c.step_type || 'Potential Scene'}] ${c.title || 'Untitled Beat'}\n`;
        md += `${c.description || ''}\n`;
        if (c.mechanical_notes && c.mechanical_notes.trim()) {
            md += `\n*Mechanics & Checks:* ${c.mechanical_notes.trim()}\n`;
        }
        md += `\n`;
    });

    currentOnePagerText = md.trim();

    // Populate and open the pop-out modal
    const modalContent = document.getElementById("modal-one-pager-content");
    if (modalContent) modalContent.textContent = currentOnePagerText;

    const modal = document.getElementById("one-pager-modal");
    if (modal) modal.classList.add("active");

    // Also populate inline preview if present
    const content = document.getElementById("session-one-pager-content");
    if (content) content.textContent = currentOnePagerText;
    const box = document.getElementById("session-one-pager-box");
    if (box) box.style.display = "block";

    saveCurrentBrainstormState();
}

function handleCopyOnePager() {
    const content = document.getElementById("session-one-pager-content");
    const textToCopy = content ? content.textContent : currentOnePagerText;
    if (!textToCopy) return alert("Nothing to copy. Click 'Compile One-Pager' first.");

    navigator.clipboard.writeText(textToCopy).then(() => {
        const copyBtn = document.getElementById("copy-one-pager-btn");
        if (copyBtn) {
            const orig = copyBtn.textContent;
            copyBtn.textContent = "✓ Copied!";
            copyBtn.style.background = "var(--accent-gold)";
            copyBtn.style.color = "#000";
            setTimeout(() => {
                copyBtn.textContent = orig;
                copyBtn.style.background = "var(--accent-green)";
                copyBtn.style.color = "white";
            }, 2000);
        }
    }).catch(err => {
        console.error("Clipboard copy failed:", err);
        alert("Failed to copy to clipboard.");
    });
}

function handleClearStoryboard() {
    if (currentPrepCards.length > 0) {
        if (!confirm("Clear all session prep cards from this scratchpad? This action cannot be undone.")) return;
    }
    currentPrepCards = [];
    currentOnePagerText = "";
    const box = document.getElementById("session-one-pager-box");
    if (box) box.style.display = "none";
    const modalContent = document.getElementById("modal-one-pager-content");
    if (modalContent) modalContent.textContent = "";
    
    // Dismiss any archive banner on manual clear
    const banner = document.getElementById("board-archive-banner");
    if (banner) banner.style.display = "none";

    renderPrepCards([]);
    saveCurrentBrainstormState();
}

async function loadBrainstormState(campaignId) {
    if (!campaignId) return;
    try {
        const [res] = await Promise.all([
            fetch(`/api/story/brainstorm/${campaignId}`),
            loadCampaignBattleMaps(campaignId)
        ]);
        if (!res.ok) return;
        const data = await res.json();
        
        const notesInput = document.getElementById("storyboard-notes");
        if (notesInput) {
            // If the saved notes match the old Kraken draft and there are no active cards,
            // clear it so the clean greyed-out sample placeholder displays naturally.
            const isOldKrakenDraft = Boolean(data.notes && data.notes.toLowerCase().includes("kraken") && (!data.cards || data.cards.length === 0));
            if (isOldKrakenDraft) {
                notesInput.value = "";
                saveCurrentBrainstormState();
            } else if (data.notes && !notesInput.value) {
                notesInput.value = data.notes;
            }
            autoResizeTextarea(notesInput, 120);
        }

        currentPrepCards = data.cards || [];
        currentOnePagerText = data.compiled_one_pager || "";

        renderPrepCards(currentPrepCards);

        const modalContent = document.getElementById("modal-one-pager-content");
        if (modalContent && currentOnePagerText) {
            modalContent.textContent = currentOnePagerText;
        }

        // Keep inline compiled one-pager box hidden by default until GM clicks "Compile One-Pager"
        const box = document.getElementById("session-one-pager-box");
        const content = document.getElementById("session-one-pager-content");
        if (content) {
            content.textContent = currentOnePagerText || "";
        }
        if (box) {
            box.style.display = "none";
        }

        updatePastBoardsBadge(campaignId);
    } catch (e) {
        console.error("loadBrainstormState error:", e);
    }
}

// --- Saved Prep Boards & Markdown Import ---

let lastArchivedBoardSnapshot = null;

async function updatePastBoardsBadge(campaignId) {
    if (!campaignId) return;
    try {
        const res = await fetch(`/api/story/prep-boards/${campaignId}`);
        if (!res.ok) return;
        const data = await res.json();
        const badge = document.getElementById("past-boards-count-badge");
        if (badge) {
            badge.textContent = (data.boards ? data.boards.length : 0);
        }
    } catch (e) {
        console.error("updatePastBoardsBadge error:", e);
    }
}

async function handleSaveCurrentBoard() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    if (!currentPrepCards || currentPrepCards.length === 0) {
        return alert("There are no prep cards in your scratchpad to save. Create or generate cards first.");
    }
    const defaultTitle = `Prep Board - ${new Date().toLocaleDateString()} ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
    const title = prompt("Enter a title for this saved prep board snapshot:", defaultTitle);
    if (title === null) return;

    const notesInput = document.getElementById("storyboard-notes");
    const notes = notesInput ? notesInput.value : "";

    try {
        const res = await fetch("/api/story/prep-boards/save", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                title: title.trim() || defaultTitle,
                notes: notes,
                cards: currentPrepCards,
                compiled_one_pager: currentOnePagerText
            })
        });
        if (!res.ok) throw new Error("Failed to save prep board snapshot.");
        const data = await res.json();
        updatePastBoardsBadge(currentCampaignId);

        // Cache snapshot in memory for instant "Keep Editing" / reopen action
        lastArchivedBoardSnapshot = {
            id: data.board.id,
            title: data.board.title,
            notes: notes,
            cards: [...currentPrepCards],
            compiled: currentOnePagerText
        };

        // Populate and display post-save archive banner
        const banner = document.getElementById("board-archive-banner");
        const titleSpan = document.getElementById("archived-board-title");
        const countSpan = document.getElementById("archived-board-count");
        if (titleSpan) titleSpan.textContent = data.board.title;
        if (countSpan) countSpan.textContent = String(data.board.card_count || currentPrepCards.length);
        if (banner) banner.style.display = "flex";

        // Clean slate: reset active scratchpad workspace so it does not stay open
        currentPrepCards = [];
        currentOnePagerText = "";
        if (notesInput) {
            notesInput.value = "";
            autoResizeTextarea(notesInput, 120);
        }
        const box = document.getElementById("session-one-pager-box");
        if (box) box.style.display = "none";
        renderPrepCards([]);
        saveCurrentBrainstormState();

        if (typeof showGlobalToast === "function") {
            showGlobalToast(`✓ Board "${data.board.title}" archived! Scratchpad reset for fresh prep.`, "success");
        }
    } catch (err) {
        console.error("handleSaveCurrentBoard error:", err);
        alert("Failed to save board: " + err.message);
    }
}

function handleReopenArchivedBoard() {
    if (!lastArchivedBoardSnapshot) return;
    const notesInput = document.getElementById("storyboard-notes");
    if (notesInput) {
        notesInput.value = lastArchivedBoardSnapshot.notes || "";
        autoResizeTextarea(notesInput, 120);
    }
    currentPrepCards = Array.isArray(lastArchivedBoardSnapshot.cards) ? [...lastArchivedBoardSnapshot.cards] : [];
    currentOnePagerText = lastArchivedBoardSnapshot.compiled || "";

    renderPrepCards(currentPrepCards);

    const banner = document.getElementById("board-archive-banner");
    if (banner) banner.style.display = "none";

    saveCurrentBrainstormState();
    if (typeof showGlobalToast === "function") {
        showGlobalToast(`Restored "${lastArchivedBoardSnapshot.title}" to active scratchpad.`, "info");
    }
}

function handleDismissArchiveBanner() {
    const banner = document.getElementById("board-archive-banner");
    if (banner) banner.style.display = "none";
}

function openPastBoardsModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const modal = document.getElementById("past-boards-modal");
    if (modal) {
        modal.classList.add("active");
        fetchPastBoardsList();
    }
}

function closePastBoardsModal() {
    const modal = document.getElementById("past-boards-modal");
    if (modal) modal.classList.remove("active");
}

async function fetchPastBoardsList() {
    const loadingEl = document.getElementById("past-boards-loading");
    const emptyEl = document.getElementById("past-boards-empty");
    const listEl = document.getElementById("past-boards-list");
    if (!listEl) return;

    if (loadingEl) loadingEl.style.display = "block";
    if (emptyEl) emptyEl.style.display = "none";
    listEl.innerHTML = "";

    try {
        const res = await fetch(`/api/story/prep-boards/${currentCampaignId}`);
        if (!res.ok) throw new Error("Failed to load saved prep boards.");
        const data = await res.json();
        const boards = data.boards || [];

        if (loadingEl) loadingEl.style.display = "none";
        updatePastBoardsBadge(currentCampaignId);

        if (boards.length === 0) {
            if (emptyEl) emptyEl.style.display = "block";
            return;
        }

        boards.forEach(b => {
            const card = document.createElement("div");
            card.style.cssText = "background: var(--bg-card); border: 1px solid var(--border-color); border-radius: 6px; padding: 12px 14px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;";

            const dateStr = b.created_at ? new Date(b.created_at).toLocaleString() : "Unknown date";
            const snippet = b.notes_snippet ? `<div style="font-size: 0.72rem; color: var(--color-text-muted); margin-top: 4px; font-style: italic;">Notes: "${escapeHtml(b.notes_snippet)}"</div>` : "";

            card.innerHTML = `
                <div style="flex: 1; min-width: 240px;">
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <span style="font-size: 0.92rem; font-weight: bold; color: var(--accent-gold);">${escapeHtml(b.title)}</span>
                        <span style="font-size: 0.68rem; background: rgba(59, 130, 246, 0.2); color: #60a5fa; border: 1px solid #3b82f6; padding: 1px 7px; border-radius: 10px; font-weight: bold;">${b.card_count} cards</span>
                    </div>
                    <div style="font-size: 0.72rem; color: var(--color-text-muted); margin-top: 2px;">Saved on ${dateStr}</div>
                    ${snippet}
                </div>
                <div style="display: flex; gap: 8px; align-items: center;">
                    <button type="button" class="load-board-btn" style="font-size: 0.76rem; padding: 5px 12px; background: var(--accent-green); border: none; color: white; border-radius: 4px; cursor: pointer; font-weight: bold;" title="Restore this board into the active scratchpad">▶ Load</button>
                    <button type="button" class="delete-board-btn" style="font-size: 0.76rem; padding: 5px 10px; background: rgba(239, 68, 68, 0.15); border: 1px solid #ef4444; color: #f87171; border-radius: 4px; cursor: pointer;" title="Delete this archived snapshot">🗑 Delete</button>
                </div>
            `;

            const loadBtn = card.querySelector(".load-board-btn");
            if (loadBtn) loadBtn.addEventListener("click", () => handleLoadSavedBoard(b.id, b.title));

            const delBtn = card.querySelector(".delete-board-btn");
            if (delBtn) delBtn.addEventListener("click", () => handleDeleteSavedBoard(b.id, b.title));

            listEl.appendChild(card);
        });
    } catch (err) {
        console.error("fetchPastBoardsList error:", err);
        if (loadingEl) loadingEl.textContent = "Error loading archived boards: " + err.message;
    }
}

async function handleLoadSavedBoard(boardId, boardTitle) {
    if (currentPrepCards && currentPrepCards.length > 0) {
        if (!confirm(`Restore board snapshot '${boardTitle}' into your active scratchpad?\n\nThis will replace your current scratchpad cards. Make sure you saved your current deck first if you wish to keep it.`)) {
            return;
        }
    }

    try {
        const res = await fetch("/api/story/prep-boards/load", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                board_id: boardId
            })
        });
        if (!res.ok) throw new Error("Failed to load prep board.");
        const data = await res.json();

        currentPrepCards = data.cards || [];
        currentOnePagerText = data.compiled_one_pager || "";

        const notesInput = document.getElementById("storyboard-notes");
        if (notesInput) {
            notesInput.value = data.notes || "";
            autoResizeTextarea(notesInput, 68);
        }

        renderPrepCards(currentPrepCards);

        const modalContent = document.getElementById("modal-one-pager-content");
        if (modalContent) modalContent.textContent = currentOnePagerText;

        const box = document.getElementById("session-one-pager-box");
        const content = document.getElementById("session-one-pager-content");
        if (content) content.textContent = currentOnePagerText || "";
        if (box) box.style.display = "none";

        // Dismiss archive banner if active
        const banner = document.getElementById("board-archive-banner");
        if (banner) banner.style.display = "none";

        closePastBoardsModal();
        const statusEl = document.getElementById("storyboard-status");
        if (statusEl) {
            statusEl.textContent = `✓ Loaded '${boardTitle}' (${currentPrepCards.length} cards)!`;
            setTimeout(() => { if (statusEl) statusEl.textContent = ""; }, 4000);
        }
    } catch (err) {
        console.error("handleLoadSavedBoard error:", err);
        alert("Failed to restore board: " + err.message);
    }
}

async function handleDeleteSavedBoard(boardId, boardTitle) {
    if (!confirm(`Permanently delete prep board snapshot '${boardTitle}'?\n\nThis action cannot be undone.`)) return;

    try {
        const res = await fetch(`/api/story/prep-boards/${boardId}`, { method: "DELETE" });
        if (!res.ok) throw new Error("Failed to delete prep board.");
        fetchPastBoardsList();
    } catch (err) {
        console.error("handleDeleteSavedBoard error:", err);
        alert("Failed to delete board: " + err.message);
    }
}

function openImportMarkdownModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const modal = document.getElementById("import-markdown-modal");
    if (modal) {
        const textEl = document.getElementById("import-markdown-text");
        const titleEl = document.getElementById("import-markdown-title");
        const statusEl = document.getElementById("import-markdown-status");
        if (textEl) textEl.value = "";
        if (titleEl) titleEl.value = "";
        if (statusEl) statusEl.textContent = "";
        modal.classList.add("active");
    }
}

function closeImportMarkdownModal() {
    const modal = document.getElementById("import-markdown-modal");
    if (modal) modal.classList.remove("active");
}

async function handleConfirmImportMarkdown() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const textEl = document.getElementById("import-markdown-text");
    const markdownText = textEl ? textEl.value.trim() : "";
    if (!markdownText) return alert("Please paste Markdown notes or choose a file first.");

    const titleEl = document.getElementById("import-markdown-title");
    const boardTitle = titleEl ? titleEl.value.trim() : "";

    const replaceRadio = document.getElementById("import-mode-replace");
    const isReplace = replaceRadio ? replaceRadio.checked : true;

    if (isReplace && currentPrepCards && currentPrepCards.length > 0) {
        if (!confirm("This will replace your current active scratchpad cards. Continue?")) return;
    }

    const btn = document.getElementById("confirm-import-markdown-btn");
    const statusEl = document.getElementById("import-markdown-status");
    if (btn) btn.disabled = true;
    if (btn) btn.textContent = "Importing...";
    if (statusEl) {
        statusEl.style.color = "var(--accent-gold)";
        statusEl.textContent = "Parsing Markdown into prep cards...";
    }

    try {
        const res = await fetch("/api/story/prep-boards/import-markdown", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                markdown_text: markdownText,
                board_title: boardTitle,
                replace_active: isReplace
            })
        });

        if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || "Failed to import Markdown.");
        }

        const data = await res.json();
        currentPrepCards = data.cards || [];
        currentOnePagerText = data.compiled_one_pager || "";

        renderPrepCards(currentPrepCards);

        const modalContent = document.getElementById("modal-one-pager-content");
        if (modalContent) modalContent.textContent = currentOnePagerText;

        const box = document.getElementById("session-one-pager-box");
        const content = document.getElementById("session-one-pager-content");
        if (currentOnePagerText && content) {
            content.textContent = currentOnePagerText;
            if (box) box.style.display = "block";
        }

        updatePastBoardsBadge(currentCampaignId);
        closeImportMarkdownModal();

        alert(`✓ Successfully reconstructed ${data.imported_count} cards from your Markdown! Total scratchpad cards: ${data.card_count}.`);
    } catch (err) {
        console.error("handleConfirmImportMarkdown error:", err);
        if (statusEl) {
            statusEl.style.color = "#f87171";
            statusEl.textContent = "Error: " + err.message;
        }
        alert("Import failed: " + err.message);
    } finally {
        if (btn) btn.disabled = false;
        if (btn) btn.textContent = "📥 Import Cards";
    }
}

// F. VTT Stat Block Creator
async function handleGenerateMonster() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const name = document.getElementById("monster-name").value.trim();
    const cr = document.getElementById("monster-cr").value;
    const desc = document.getElementById("monster-description").value.trim();
    
    if (!name) return alert("Please enter a monster name.");

    const btn = document.getElementById("generate-monster-btn");
    btn.disabled = true;
    btn.textContent = "Forging...";

    try {
        const res = await fetch("/api/mechanics/monsters/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                name: name,
                cr: cr,
                description: desc || "Grizzled homebrew monster."
            })
        });

        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Failed to generate monster.");
        }

        const data = await res.json();
        const vttOutput = document.getElementById("vtt-markdown-output");
        if (vttOutput) vttOutput.textContent = data.vtt_markdown;
        
        // Reset inputs
        document.getElementById("monster-name").value = "";
        document.getElementById("monster-description").value = "";
        
        // Refresh Bestiary and Memory
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
        
        alert(`Monster '${data.name}' persistent record created and saved to Campaign Bestiary!`);

    } catch (err) {
        console.error(err);
        alert("Error generating monster stat block.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Generate & Save Stat Block";
    }
}

// ==========================================================================
// Campaign Bestiary & Monster Library Handlers
// ==========================================================================
let cachedBestiary = [];

async function loadBestiaryList(campaignId) {
    if (!campaignId) return;
    const container = document.getElementById("bestiary-list-container");
    if (!container) return;

    try {
        const res = await fetch(`/api/mechanics/monsters/${campaignId}`);
        if (!res.ok) throw new Error("Failed to load monsters");
        cachedBestiary = await res.json();
        renderCachedBestiary();
        populateArtistMonsterDropdown();
    } catch (err) {
        console.error("Error loading bestiary:", err);
        container.innerHTML = `<div style="font-size: 0.8rem; color: var(--accent-red); padding: 10px;">Failed to load bestiary records.</div>`;
    }
}

function renderCachedBestiary() {
    const container = document.getElementById("bestiary-list-container");
    if (!container) return;

    const searchTerm = (document.getElementById("bestiary-search-input")?.value || "").toLowerCase().trim();
    const crFilter = document.getElementById("bestiary-cr-filter")?.value || "";

    const filtered = cachedBestiary.filter(m => {
        // Search text
        const matchesSearch = !searchTerm || 
            m.name.toLowerCase().includes(searchTerm) || 
            (m.status && m.status.toLowerCase().includes(searchTerm)) ||
            (m.description && m.description.toLowerCase().includes(searchTerm)) ||
            (m.hidden_secrets && m.hidden_secrets.toLowerCase().includes(searchTerm));

        // CR filter
        let matchesCr = true;
        if (crFilter) {
            const numCr = parseFloat(m.cr.includes("/") ? eval(m.cr) : m.cr) || 0;
            if (crFilter === "low") matchesCr = numCr <= 2;
            else if (crFilter === "mid") matchesCr = numCr >= 3 && numCr <= 7;
            else if (crFilter === "high") matchesCr = numCr >= 8 && numCr <= 12;
            else if (crFilter === "epic") matchesCr = numCr >= 13;
        }

        return matchesSearch && matchesCr;
    });

    filtered.sort((a, b) => {
        const aTime = a.created_at ? new Date(a.created_at).getTime() : 0;
        const bTime = b.created_at ? new Date(b.created_at).getTime() : 0;
        return bTime - aTime;
    });

    container.innerHTML = "";

    if (filtered.length === 0) {
        container.innerHTML = `<div style="font-size: 0.8rem; color: var(--color-text-muted); text-align: center; padding: 15px;">No monsters match your filter criteria.</div>`;
        return;
    }

    filtered.forEach(m => {
        const numCr = parseFloat(m.cr.includes("/") ? eval(m.cr) : m.cr) || 0;
        let badgeClass = "cr-low";
        if (numCr >= 13) badgeClass = "cr-epic";
        else if (numCr >= 8) badgeClass = "cr-high";
        else if (numCr >= 3) badgeClass = "cr-mid";

        const card = document.createElement("div");
        card.className = "bestiary-card";

        const descText = m.description || (m.stat_block && m.stat_block.physical_description) || "";
        const descHtml = descText 
            ? `<div class="bestiary-description-preview" style="font-size: 0.8rem; color: var(--color-text-main); margin-top: 5px; line-height: 1.35;">${escapeHtml(descText)}</div>` 
            : "";

        const secretsHtml = m.hidden_secrets 
            ? `<div class="bestiary-secrets-preview" style="font-size: 0.75rem; color: var(--color-text-muted); margin-top: 3px;">📍 ${escapeHtml(m.hidden_secrets)}</div>` 
            : "";

        const localToken = (m.stat_block && m.stat_block.local_token_url) || (m.token_url && m.token_url.startsWith("/static/") ? m.token_url : "") || (m.stat_block && m.stat_block.token_url && m.stat_block.token_url.startsWith("/static/") ? m.stat_block.token_url : "");
        const localPortrait = (m.stat_block && m.stat_block.local_portrait_url) || (m.portrait_url && m.portrait_url.startsWith("/static/") ? m.portrait_url : "") || (m.stat_block && m.stat_block.portrait_url && m.stat_block.portrait_url.startsWith("/static/") ? m.stat_block.portrait_url : "");
        const cloudToken = (m.stat_block && m.stat_block.cloud_token_url) || (m.token_url && m.token_url.startsWith("http") ? m.token_url : "") || (m.stat_block && m.stat_block.token_url && m.stat_block.token_url.startsWith("http") ? m.stat_block.token_url : "");
        const cloudPortrait = (m.stat_block && m.stat_block.cloud_portrait_url) || (m.portrait_url && m.portrait_url.startsWith("http") ? m.portrait_url : "") || (m.stat_block && m.stat_block.portrait_url && m.stat_block.portrait_url.startsWith("http") ? m.stat_block.portrait_url : "");

        const tokenUrl = localToken || cloudToken || "";
        const portraitUrl = localPortrait || cloudPortrait || "";
        const displayImgUrl = localToken || localPortrait || cloudToken || cloudPortrait || "";
        const hasPortrait = Boolean(displayImgUrl);
        const hasCloudAsset = Boolean(cloudToken || cloudPortrait);
        const hasLocalAsset = Boolean(localToken || localPortrait);

        const cloudBadgeHtml = hasCloudAsset
            ? `<span class="badge" style="font-size: 0.65rem; background: rgba(88, 166, 255, 0.15); border: 1px solid var(--accent-blue, #58a6ff); color: var(--accent-blue, #58a6ff);" title="Hosted in public cloud storage for AboveVTT">☁️ Cloud Synced</span>`
            : "";

        const thumbnailHtml = hasPortrait 
            ? `<div class="bestiary-thumbnail-container" title="Click or drag for AboveVTT token URL" draggable="true" data-url="${escapeHtml(cloudToken || displayImgUrl)}"><img src="${displayImgUrl}" alt="${escapeHtml(m.name)}" draggable="false"></div>`
            : "";

        let cloudBtnHtml = "";
        if (hasCloudAsset) {
            cloudBtnHtml = `<button class="bestiary-btn btn-revert-cloud" data-id="${m.id}" style="border-color: var(--accent-red, #ff7b72); color: var(--accent-red, #ff7b72);" title="Delete remote assets from Cloud and revert to local">🗑️ Del Cloud</button>`;
        } else if (hasLocalAsset) {
            cloudBtnHtml = `<button class="bestiary-btn btn-push-cloud" data-id="${m.id}" style="border-color: var(--accent-blue, #58a6ff); color: var(--accent-blue, #58a6ff);" title="Upload local assets to Cloud Storage">☁️ Push Cloud</button>`;
        }
        let copyTokenBtnHtml = "";
        const vttTokenUrl = cloudToken || tokenUrl;
        if (vttTokenUrl) {
            copyTokenBtnHtml = `<button class="bestiary-btn btn-copy-token" data-url="${escapeHtml(vttTokenUrl)}" title="Copy direct public token URL for AboveVTT">📋 Token URL</button>`;
        }
        let copyPortraitBtnHtml = "";
        const vttPortraitUrl = cloudPortrait || portraitUrl;
        if (vttPortraitUrl && vttPortraitUrl !== vttTokenUrl) {
            copyPortraitBtnHtml = `<button class="bestiary-btn btn-copy-portrait" data-url="${escapeHtml(vttPortraitUrl)}" title="Copy full portrait URL">🖼️ Portrait URL</button>`;
        }

        card.innerHTML = `
            <div class="bestiary-card-body">
                ${thumbnailHtml}
                <div class="bestiary-details-group">
                    <div class="bestiary-header" style="border: none; padding: 0;">
                        <div class="bestiary-title-group" style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                            <span class="bestiary-name" style="font-size: 0.9rem;">${escapeHtml(m.name)}</span>
                            <span class="cr-badge ${badgeClass}">CR ${m.cr}</span>
                            <span class="bestiary-status">(${escapeHtml(m.status || 'Active')})</span>
                            ${cloudBadgeHtml}
                        </div>
                    </div>
                    ${descHtml}
                    ${secretsHtml}
                </div>
            </div>
            <div class="bestiary-actions-bar">
                <button class="bestiary-btn btn-edit" data-id="${m.id}" title="Edit stats directly">✏️ Edit</button>
                <button class="bestiary-btn btn-ask-smith" data-name="${escapeHtml(m.name)}" title="Ask The Smith to balance or modify">💬 Ask Smith</button>
                <button class="bestiary-btn btn-visualize" data-id="${m.id}" data-name="${escapeHtml(m.name)}" title="Visualize with The Artist">🎨 Visualize</button>
                ${cloudBtnHtml}
                ${copyTokenBtnHtml}
                ${copyPortraitBtnHtml}
                <button class="bestiary-btn btn-copy-vtt" data-id="${m.id}" title="Copy VTT stat block">📋 Copy VTT</button>
                <button class="bestiary-btn btn-delete" data-id="${m.id}" data-name="${escapeHtml(m.name)}" title="Delete monster">🗑️ Delete</button>
            </div>
        `;

        // Wire event listeners on card buttons
        card.querySelector(".btn-edit").addEventListener("click", () => openMonsterEditorModal(m.id));
        card.querySelector(".btn-ask-smith").addEventListener("click", () => askSmithToModifyMonster(m.name));
        card.querySelector(".btn-visualize").addEventListener("click", () => visualizeMonsterWithArtist(m.id, m.name, m.hidden_secrets, m.description));
        card.querySelector(".btn-copy-vtt").addEventListener("click", (e) => copyMonsterVtt(m, e.currentTarget));
        card.querySelector(".btn-delete").addEventListener("click", () => openDeleteCreatureModal(m.id, m.name));

        const pushCloudBtn = card.querySelector(".btn-push-cloud");
        if (pushCloudBtn) {
            pushCloudBtn.addEventListener("click", (e) => pushCreatureToCloud(m.id, e.currentTarget));
        }

        const revertCloudBtn = card.querySelector(".btn-revert-cloud");
        if (revertCloudBtn) {
            revertCloudBtn.addEventListener("click", (e) => revertCreatureFromCloud(m.id, e.currentTarget));
        }

        const copyTokenBtn = card.querySelector(".btn-copy-token");
        if (copyTokenBtn) {
            copyTokenBtn.addEventListener("click", (e) => {
                const u = e.currentTarget.getAttribute("data-url");
                if (u) {
                    navigator.clipboard.writeText(u);
                    const orig = e.currentTarget.innerHTML;
                    e.currentTarget.innerHTML = "✅ Copied!";
                    e.currentTarget.style.color = "var(--accent-green)";
                    setTimeout(() => { e.currentTarget.innerHTML = orig; e.currentTarget.style.color = ""; }, 1500);
                }
            });
        }

        const copyPortraitBtn = card.querySelector(".btn-copy-portrait");
        if (copyPortraitBtn) {
            copyPortraitBtn.addEventListener("click", (e) => {
                const u = e.currentTarget.getAttribute("data-url");
                if (u) {
                    navigator.clipboard.writeText(u);
                    const orig = e.currentTarget.innerHTML;
                    e.currentTarget.innerHTML = "✅ Copied!";
                    e.currentTarget.style.color = "var(--accent-green)";
                    setTimeout(() => { e.currentTarget.innerHTML = orig; e.currentTarget.style.color = ""; }, 1500);
                }
            });
        }

        const thumbEl = card.querySelector(".bestiary-thumbnail-container");
        if (thumbEl && displayImgUrl) {
            thumbEl.addEventListener("dragstart", (e) => {
                e.dataTransfer.setData("text/plain", displayImgUrl);
                e.dataTransfer.setData("text/uri-list", displayImgUrl);
            });
            thumbEl.addEventListener("click", () => {
                navigator.clipboard.writeText(displayImgUrl);
                alert(`Copied image URL to clipboard for AboveVTT:\n${displayImgUrl}`);
            });
        }

        container.appendChild(card);
    });
}

function escapeHtml(str) {
    if (!str) return "";
    return str.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function formatInlineStatBlockMarkdown(rawLine) {
    let s = escapeHtml(rawLine || "");
    // Strictly allowlist AboveVTT custom-stat <b> tags with no extra attributes
    s = s.replace(
        /&lt;b class=&quot;(custom-(?:name|image|ac|avghp|hp-roll|initiative|challenge-rating) custom-stat)&quot;&gt;((?:(?!&lt;).)*)&lt;\/b&gt;/gi,
        '<b class="$1">$2</b>'
    );
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*\*([^*]+)\*\*\*/g, "<em><strong>$1</strong></em>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
    return s;
}

function isAboveVttPresetActive() {
    if (!Array.isArray(currentDirectiveBadges)) return false;
    return currentDirectiveBadges.some(
        b => b.is_active
            && b.agent_name === "the_smith"
            && b.conflict_group === "vtt_format"
            && (b.title || "").toLowerCase().includes("abovevtt")
    );
}

function getBestiaryCloudMediaUrls(monster) {
    const empty = { tokenUrl: "", portraitUrl: "" };
    if (!monster) return empty;
    const sb = monster.stat_block || {};
    const isHttp = (u) => (typeof u === "string" && /^https?:\/\//i.test(u.trim()) ? u.trim() : "");
    const rawToken = isHttp(sb.cloud_token_url) || isHttp(monster.token_url);
    const rawPortrait = isHttp(sb.cloud_portrait_url) || isHttp(monster.portrait_url);
    const tokenUrl = rawToken || rawPortrait;
    const portraitUrl = rawPortrait && rawPortrait !== tokenUrl ? rawPortrait : "";
    return { tokenUrl, portraitUrl };
}

function findBestiaryCloudMediaByName(rawName) {
    const clean = String(rawName || "").replace(/<[^>]+>/g, "").trim().toLowerCase();
    if (!clean || !Array.isArray(cachedBestiary)) return { tokenUrl: "", portraitUrl: "" };
    const ent = cachedBestiary.find(m => (m.name || "").trim().toLowerCase() === clean);
    return getBestiaryCloudMediaUrls(ent);
}

function markdownToStatBlockHtml(rawText, options = {}) {
    const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let i = 0;
    const aboveVttMeta = Boolean(options.aboveVttMeta);
    let taggedFirstHeading = false;

    const isTableSep = (line) => /^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$/.test(line);
    const parseTableRow = (line) =>
        line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => formatInlineStatBlockMarkdown(c.trim()));

    while (i < lines.length) {
        const line = lines[i];
        const trimmed = line.trim();

        if (!trimmed) {
            i++;
            continue;
        }
        const tokenImgMatch = trimmed.match(/^!\[[^\]]*\]\((https?:\/\/[^)\s]+)\)\s*$/i);
        if (tokenImgMatch) {
            const safeUrl = escapeHtml(tokenImgMatch[1]);
            out.push(`<p><b class="custom-image custom-stat"><img src="${safeUrl}" alt="Token"></b></p>`);
            i++;
            continue;
        }
        if (/^(?:___|---|\*\*\*)\s*$/.test(trimmed)) {
            out.push("<hr>");
            i++;
            continue;
        }
        const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
        if (headingMatch) {
            const level = headingMatch[1].length;
            let inner = formatInlineStatBlockMarkdown(headingMatch[2].trim());
            if (aboveVttMeta && !taggedFirstHeading && !/class="custom-name custom-stat"/i.test(inner)) {
                inner = `<b class="custom-name custom-stat">${inner}</b>`;
            }
            taggedFirstHeading = true;
            out.push(`<h${level}>${inner}</h${level}>`);
            i++;
            continue;
        }
        if (trimmed.startsWith("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
            const headers = parseTableRow(trimmed);
            i += 2;
            const rows = [];
            while (i < lines.length && lines[i].trim().startsWith("|")) {
                rows.push(parseTableRow(lines[i].trim()));
                i++;
            }
            const thead = `<thead><tr>${headers.map(h => `<th>${h}</th>`).join("")}</tr></thead>`;
            const tbody = `<tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody>`;
            out.push(`<table>${thead}${tbody}</table>`);
            continue;
        }
        if (/^[-*+]\s+/.test(trimmed)) {
            const items = [];
            while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
                items.push(`<li>${formatInlineStatBlockMarkdown(lines[i].trim().replace(/^[-*+]\s+/, ""))}</li>`);
                i++;
            }
            out.push(`<ul>${items.join("")}</ul>`);
            continue;
        }

        const paraLines = [];
        while (i < lines.length) {
            const cur = lines[i].trim();
            if (
                !cur
                || /^(?:___|---|\*\*\*)\s*$/.test(cur)
                || /^#{1,4}\s+/.test(cur)
                || /^[-*+]\s+/.test(cur)
                || /^!\[[^\]]*\]\((https?:\/\/[^)\s]+)\)\s*$/i.test(cur)
                || (cur.startsWith("|") && i + 1 < lines.length && isTableSep(lines[i + 1]))
                || (paraLines.length > 0 && /^\*{3}[^*]+\*{3}/.test(cur))
            ) {
                break;
            }
            paraLines.push(formatInlineStatBlockMarkdown(cur));
            i++;
        }
        if (paraLines.length > 0) {
            out.push(`<p>${paraLines.join("<br>")}</p>`);
        }
    }

    let html = out.join("\n");
    const tokenUrl = typeof options.tokenUrl === "string" ? options.tokenUrl.trim() : "";
    const portraitUrl = typeof options.portraitUrl === "string" ? options.portraitUrl.trim() : "";
    if (aboveVttMeta && /^https?:\/\//i.test(tokenUrl) && !/class="custom-image custom-stat"/i.test(html)) {
        html += `\n<p><b class="custom-image custom-stat"><img src="${escapeHtml(tokenUrl)}" alt="Token" style="max-width: 64px;"></b></p>`;
    }
    if (aboveVttMeta && /^https?:\/\//i.test(portraitUrl) && portraitUrl !== tokenUrl && !html.includes(escapeHtml(portraitUrl))) {
        html += `\n<p><img class="monster-image" src="${escapeHtml(portraitUrl)}" alt="Portrait" style="max-width: 100%;"></p>`;
    }
    return html;
}

function hasMarkdownStatBlockFormatting(rawText) {
    const s = String(rawText || "");
    return /^#{1,4}\s+/m.test(s)
        || /\*\*[^*]+\*\*/.test(s)
        || /^\|.+\|\s*$/m.test(s)
        || /^(?:___|---)\s*$/m.test(s);
}

async function copyVttStatBlockToClipboard(rawText, options = {}) {
    const plain = String(rawText || "");
    const aboveVttMeta = options.aboveVttMeta !== undefined
        ? Boolean(options.aboveVttMeta)
        : (isAboveVttPresetActive() || /class=["']custom-name custom-stat["']/i.test(plain));
    if (
        hasMarkdownStatBlockFormatting(plain)
        && typeof ClipboardItem !== "undefined"
        && navigator.clipboard
        && typeof navigator.clipboard.write === "function"
    ) {
        try {
            const html = markdownToStatBlockHtml(plain, {
                aboveVttMeta,
                tokenUrl: options.tokenUrl || "",
                portraitUrl: options.portraitUrl || "",
            });
            const item = new ClipboardItem({
                "text/html": new Blob([html], { type: "text/html" }),
                "text/plain": new Blob([plain], { type: "text/plain" }),
            });
            await navigator.clipboard.write([item]);
            return;
        } catch (err) {
            // Fall back to plain-text clipboard write when rich ClipboardItem is blocked
        }
    }
    await navigator.clipboard.writeText(plain);
}

function copyMonsterVtt(monster, btnEl) {
    const text = monster.vtt_markdown || JSON.stringify(monster.stat_block, null, 2);
    copyVttStatBlockToClipboard(text, getBestiaryCloudMediaUrls(monster)).then(() => {
        const orig = btnEl.innerHTML;
        btnEl.innerHTML = "✅ Copied!";
        btnEl.style.color = "var(--accent-green)";
        setTimeout(() => {
            btnEl.innerHTML = orig;
            btnEl.style.color = "";
        }, 1500);
    });
}

const CLOSED_STATUS_TOKENS = new Set([
    "dead", "slain", "killed", "defeated", "destroyed", "resolved", "completed",
    "archived", "inactive", "retired", "departed", "banished", "consumed",
    "sold", "lost", "abandoned", "cleared", "exorcised", "cured", "secured", "grounded"
]);

const WORKBENCH_STATUS_TOKENS = new Set([
    "prepped", "workbench", "staged", "draft", "unplayed"
]);

function tokenizeStatus(statusStr) {
    if (!statusStr) return [];
    return (String(statusStr).toLowerCase().match(/\b\w+\b/g) || []);
}

function isClosedRecordStatus(statusStr) {
    const tokens = tokenizeStatus(statusStr);
    return tokens.some(t => CLOSED_STATUS_TOKENS.has(t));
}

function isPreppedRecordStatus(statusStr) {
    const tokens = tokenizeStatus(statusStr);
    return tokens.some(t => WORKBENCH_STATUS_TOKENS.has(t));
}

function isNpcEntityRecord(m) {
    if (!m) return false;
    const sb = m.stat_block || {};
    if (sb.entity_type === "npc") return true;
    if (sb.entity_type === "monster") return false;
    const statusLower = (m.status || "").toLowerCase();
    if (statusLower.includes("npc") || statusLower.includes("ally") || statusLower.includes("friendly") || statusLower.includes("merchant") || statusLower.includes("employed")) {
        return true;
    }
    const vtt = String(sb.vtt_markdown || "");
    const hasActions = Array.isArray(sb.actions) && sb.actions.length > 0;
    const hasRealStats = hasActions || vtt.includes("Armor Class") || vtt.includes("Hit Points") || vtt.includes("Challenge");
    if (!hasRealStats) {
        return true;
    }
    return false;
}

function populateArtistMonsterDropdown() {
    const select = document.getElementById("artist-monster-select");
    const forgeSelect = document.getElementById("forge-monster-select");
    const subjectType = document.getElementById("artist-subject-type")?.value || "Monster";
    
    const sortedBestiary = [...cachedBestiary].sort((a, b) => {
        const aTime = a.created_at ? new Date(a.created_at).getTime() : 0;
        const bTime = b.created_at ? new Date(b.created_at).getTime() : 0;
        return bTime - aTime;
    });

    if (select) {
        const prevValue = select.value;
        select.innerHTML = '<option value="">-- Or type a custom description below --</option>';

        if (subjectType === "Player") {
            const players = (window.currentCampaignData && window.currentCampaignData.players) || [];
            players.forEach(p => {
                const opt = document.createElement("option");
                opt.value = `player:${p.id}`;
                opt.textContent = `🛡️ ${p.character_name} (${p.race ? p.race + ' ' : ''}${p.class_level || 'PC'})`;
                select.appendChild(opt);
            });
            const pcEntities = sortedBestiary.filter(m => (m.status || "").toLowerCase().includes("player") || (m.status || "").toLowerCase().includes("pc"));
            pcEntities.forEach(m => {
                const opt = document.createElement("option");
                opt.value = m.id;
                opt.textContent = `🛡️ ${m.name} (Bestiary Token Record)`;
                select.appendChild(opt);
            });
        } else {
            const npcs = sortedBestiary.filter(m => isNpcEntityRecord(m));
            const monsters = sortedBestiary.filter(m => !isNpcEntityRecord(m));
            const primaryList = subjectType === "NPC" ? npcs : monsters;
            const secondaryList = subjectType === "NPC" ? monsters : npcs;
            const primaryLabel = subjectType === "NPC" ? "👤 Campaign NPCs" : "👾 Monsters & Adversaries";
            const secondaryLabel = subjectType === "NPC" ? "👾 Monsters & Adversaries" : "👤 Campaign NPCs";

            if (primaryList.length > 0 && secondaryList.length > 0) {
                const grp1 = document.createElement("optgroup");
                grp1.label = primaryLabel;
                primaryList.forEach(m => {
                    const opt = document.createElement("option");
                    opt.value = m.id;
                    opt.textContent = `${m.name} (CR ${m.cr})`;
                    grp1.appendChild(opt);
                });
                select.appendChild(grp1);

                const grp2 = document.createElement("optgroup");
                grp2.label = secondaryLabel;
                secondaryList.forEach(m => {
                    const opt = document.createElement("option");
                    opt.value = m.id;
                    opt.textContent = `${m.name} (CR ${m.cr})`;
                    grp2.appendChild(opt);
                });
                select.appendChild(grp2);
            } else {
                sortedBestiary.forEach(m => {
                    const opt = document.createElement("option");
                    opt.value = m.id;
                    opt.textContent = `${m.name} (CR ${m.cr})`;
                    select.appendChild(opt);
                });
            }
        }
        if (prevValue && Array.from(select.options).some(o => o.value === prevValue)) {
            select.value = prevValue;
        }
    }
    
    if (forgeSelect) {
        const prevForgeValue = forgeSelect.value;
        forgeSelect.innerHTML = '<option value="">-- Load a Past Creature --</option>';
        sortedBestiary.forEach(m => {
            const opt = document.createElement("option");
            opt.value = m.id;
            opt.textContent = `${m.name} (CR ${m.cr})`;
            forgeSelect.appendChild(opt);
        });
        if (prevForgeValue) forgeSelect.value = prevForgeValue;
    }
}

function handleForgeMonsterSelect(e) {
    const entityId = e.target.value;
    if (!entityId) {
        document.getElementById("monster-name").value = "";
        document.getElementById("monster-cr").value = "";
        document.getElementById("monster-description").value = "";
        document.getElementById("vtt-markdown-output").textContent = "Stat blocks formatted for VTT import will appear here.";
        document.getElementById("forge-monster-portrait-container").style.display = "none";
        return;
    }
    const m = cachedBestiary.find(x => x.id === entityId);
    if (!m) return;
    
    document.getElementById("monster-name").value = m.name || "";
    document.getElementById("monster-cr").value = m.cr || "";
    document.getElementById("monster-description").value = m.description || (m.stat_block && m.stat_block.physical_description) || m.hidden_secrets || m.status || "";
    
    if (m.stat_block && m.stat_block.vtt_markdown) {
        document.getElementById("vtt-markdown-output").textContent = m.stat_block.vtt_markdown;
    } else {
        document.getElementById("vtt-markdown-output").textContent = "No VTT markdown saved for this creature.";
    }
    
    const portraitImg = document.getElementById("forge-monster-portrait");
    const portraitContainer = document.getElementById("forge-monster-portrait-container");
    if (m.token_url || m.portrait_url) {
        portraitImg.src = m.token_url || m.portrait_url;
        portraitContainer.style.display = "flex";
    } else {
        portraitContainer.style.display = "none";
    }
}


function handleArtistMonsterSelect(e) {
    const entityId = e.target.value;
    
    const descInput = document.getElementById("art-description");
    const tokenCard = document.getElementById("token-derivation-card");
    const finalBox = document.getElementById("final-preview-box");
    const portraitImg = document.getElementById("final-portrait-img");
    const tokenImg = document.getElementById("final-token-img");
    const saveBtn = document.getElementById("save-bestiary-assets-btn");
    
    // Clear selections by default
    selectedOptionUrl = null;
    selectedTokenUrl = null;
    lastSavedPortraitUrl = null;
    lastSavedTokenUrl = null;
    const cancelBtn = document.getElementById("cancel-assets-btn");
    if (cancelBtn) cancelBtn.style.display = "none";
    const optionsCard = document.getElementById("options-generation-card");
    if (optionsCard) optionsCard.style.display = "none";

    if (!entityId) {
        if (descInput) descInput.value = "";
        if (tokenCard) tokenCard.style.display = "none";
        if (finalBox) finalBox.style.display = "none";
        setArtStudioSaveDisabled(true);
        return;
    }

    if (entityId.startsWith("player:")) {
        const playerId = entityId.replace("player:", "");
        const players = (window.currentCampaignData && window.currentCampaignData.players) || [];
        const p = players.find(x => String(x.id) === String(playerId));
        if (p && descInput) {
            const parts = [p.character_name];
            if (p.race) parts.push(p.race);
            if (p.class_level) parts.push(p.class_level);
            if (p.subclasses) parts.push(`(${p.subclasses})`);
            descInput.value = parts.join(", ");
        }
        const matchedEntity = p ? cachedBestiary.find(m => m.name.toLowerCase() === (p.character_name || "").toLowerCase()) : null;
        if (matchedEntity) {
            const portraitUrl = matchedEntity.portrait_url || (matchedEntity.stat_block && matchedEntity.stat_block.portrait_url);
            const tokenUrl = matchedEntity.token_url || (matchedEntity.stat_block && matchedEntity.stat_block.token_url);
            if (portraitUrl || tokenUrl) {
                selectedOptionUrl = portraitUrl;
                selectedTokenUrl = tokenUrl;
                lastSavedPortraitUrl = portraitUrl || null;
                lastSavedTokenUrl = tokenUrl || null;
                if (portraitImg) portraitImg.src = portraitUrl || "";
                if (tokenImg) tokenImg.src = tokenUrl || "";
                if (tokenCard) tokenCard.style.display = "block";
                if (finalBox) finalBox.style.display = "flex";
            }
        }
        setArtStudioSaveDisabled(true);
        return;
    }

    const monster = cachedBestiary.find(m => m.id === entityId);
    if (!monster) return;

    if (descInput) {
        let desc = monster.name;
        const creatureDesc = monster.description || (monster.stat_block && monster.stat_block.physical_description);
        if (creatureDesc && creatureDesc.trim() && !creatureDesc.includes("Encounter adversary from prep beat")) {
            desc += `, ${creatureDesc.trim()}`;
        } else if (monster.hidden_secrets && !monster.hidden_secrets.startsWith("Prep Card:")) {
            desc += `, ${monster.hidden_secrets.trim()}`;
        }
        descInput.value = desc;
    }

    // Check if monster already has saved visual assets (local-first)
    const sb = monster.stat_block || {};
    const portraitUrl = sb.local_portrait_url || monster.portrait_url || sb.portrait_url;
    const tokenUrl = sb.local_token_url || monster.token_url || sb.token_url;

    lastSavedPortraitUrl = portraitUrl || null;
    lastSavedTokenUrl = tokenUrl || null;

    if (portraitUrl || tokenUrl) {
        selectedOptionUrl = portraitUrl;
        selectedTokenUrl = tokenUrl;

        if (portraitImg) portraitImg.src = portraitUrl || "";
        if (tokenImg) tokenImg.src = tokenUrl || "";
        
        if (tokenCard) tokenCard.style.display = "block";
        if (finalBox) finalBox.style.display = "flex";
        setArtStudioSaveDisabled(true); // Disabled initially because it matches current DB state
    } else {
        if (tokenCard) tokenCard.style.display = "none";
        if (finalBox) finalBox.style.display = "none";
        setArtStudioSaveDisabled(true);
    }
}

// 1-Click Action: Ask Smith to Modify Monster in Chat
function askSmithToModifyMonster(monsterName) {
    // Switch to The Smith tab
    const tabBtn = document.querySelector('.tab-btn[data-tab="the_smith"]');
    if (tabBtn) tabBtn.click();

    const chatInput = document.getElementById("chat-input-the_smith");
    if (chatInput) {
        chatInput.value = `Please modify ${monsterName}: `;
        chatInput.focus();
        chatInput.style.height = "auto";
        chatInput.style.height = chatInput.scrollHeight + "px";
    }
}

// 1-Click Action: Visualize Monster with Artist
function visualizeMonsterWithArtist(entityId, monsterName, secrets, description = null) {
    // Switch to The Artist tab
    const tabBtn = document.querySelector('.tab-btn[data-tab="the_artist"]');
    if (tabBtn) tabBtn.click();

    const modeSelect = document.getElementById("artist-asset-mode");
    if (modeSelect && modeSelect.value !== "token") {
        modeSelect.value = "token";
        handleAssetModeChange();
    }

    const matched = cachedBestiary.find(x => x.id === entityId);
    const subjSelect = document.getElementById("artist-subject-type");
    if (subjSelect && matched) {
        const targetSubj = isNpcEntityRecord(matched) ? "NPC" : "Monster";
        if (subjSelect.value !== targetSubj) {
            subjSelect.value = targetSubj;
            populateArtistMonsterDropdown();
        }
    }

    const select = document.getElementById("artist-monster-select");
    if (select) select.value = entityId;

    // Reset downstream options and token previews from previous creature
    const optionsCard = document.getElementById("options-generation-card");
    if (optionsCard) optionsCard.style.display = "none";
    const previewGrid = document.getElementById("options-preview-grid");
    if (previewGrid) previewGrid.innerHTML = "";

    const tokenCard = document.getElementById("token-derivation-card");
    if (tokenCard) tokenCard.style.display = "none";
    const finalBox = document.getElementById("final-preview-box");
    if (finalBox) finalBox.style.display = "none";
    const portraitImg = document.getElementById("final-portrait-img");
    if (portraitImg) portraitImg.src = "";
    const tokenImg = document.getElementById("final-token-img");
    if (tokenImg) tokenImg.src = "";
    setArtStudioSaveDisabled(true);
    const cancelBtn = document.getElementById("cancel-assets-btn");
    if (cancelBtn) cancelBtn.style.display = "none";

    selectedOptionUrl = null;
    selectedTokenUrl = null;
    selectedConcept = null;

    const descInput = document.getElementById("art-description");
    if (descInput) {
        let text = monsterName;
        const resolvedDesc = description || (matched && (matched.description || (matched.stat_block && matched.stat_block.physical_description)));
        if (resolvedDesc && resolvedDesc.trim() && !resolvedDesc.includes("Encounter adversary from prep beat")) {
            text += `, ${resolvedDesc.trim()}`;
        } else if (secrets && secrets.trim() && !secrets.startsWith("Prep Card:")) {
            text += `, ${secrets.trim()}`;
        }
        descInput.value = text;
    }

    // Automatically trigger drafting concepts
    handleGenerateConcepts();
}

// --- Modal Direct Editor Handlers ---

function bindMonsterModalPresets() {
    document.querySelectorAll(".monster-status-preset").forEach(btn => {
        btn.onclick = () => {
            const st = btn.getAttribute("data-status");
            const input = document.getElementById("edit-monster-status");
            if (input && st) input.value = st;
        };
    });
}

function openAddMonsterModal() {
    bindMonsterModalPresets();
    document.getElementById("monster-editor-modal-title").textContent = "Add Custom Monster / NPC";
    document.getElementById("edit-monster-id").value = "";
    document.getElementById("edit-monster-name").value = "";
    const typeSelect = document.getElementById("edit-monster-entity-type");
    if (typeSelect) typeSelect.value = "monster";
    document.getElementById("edit-monster-cr").value = "1";
    document.getElementById("edit-monster-status").value = "Prepped";
    document.getElementById("edit-monster-description").value = "";
    document.getElementById("edit-monster-secrets").value = "";
    document.getElementById("edit-monster-vtt").value = "";
    document.getElementById("delete-monster-btn").style.display = "none";
    
    // Reset images and hide crop btn
    document.getElementById("edit-monster-portrait-img").style.display = "none";
    document.getElementById("edit-monster-portrait-placeholder").style.display = "block";
    document.getElementById("edit-monster-token-img").style.display = "none";
    document.getElementById("edit-monster-token-placeholder").style.display = "block";
    document.getElementById("modal-recrop-btn").style.display = "none";

    document.getElementById("monster-editor-modal").classList.add("active");
}

function openMonsterEditorModal(entityOrId) {
    bindMonsterModalPresets();
    let monster = typeof entityOrId === 'object' && entityOrId !== null ? entityOrId : cachedBestiary.find(m => m.id === entityOrId);
    if (!monster && window.currentCampaignData && window.currentCampaignData.entities) {
        monster = window.currentCampaignData.entities.find(e => e.id === entityOrId);
    }
    if (!monster) return;

    let crVal = monster.cr;
    if (!crVal && monster.stat_block && typeof monster.stat_block === 'object') {
        crVal = monster.stat_block.cr;
    }

    let vttVal = monster.vtt_markdown;
    if (!vttVal && monster.stat_block && typeof monster.stat_block === 'object') {
        vttVal = monster.stat_block.vtt_markdown;
    }

    const editDesc = monster.description || (monster.stat_block && monster.stat_block.physical_description) || "";
    const inferredType = isNpcEntityRecord(monster) ? "npc" : "monster";

    document.getElementById("monster-editor-modal-title").textContent = `Edit ${inferredType === "npc" ? "Story NPC" : "Monster"}: ${monster.name}`;
    document.getElementById("edit-monster-id").value = monster.id;
    document.getElementById("edit-monster-name").value = monster.name || "";
    const typeSelect = document.getElementById("edit-monster-entity-type");
    if (typeSelect) typeSelect.value = inferredType;
    document.getElementById("edit-monster-cr").value = crVal || "1";
    document.getElementById("edit-monster-status").value = monster.status || "Active";
    document.getElementById("edit-monster-description").value = editDesc;
    document.getElementById("edit-monster-secrets").value = monster.hidden_secrets || "";
    document.getElementById("edit-monster-vtt").value = vttVal || "";
    document.getElementById("delete-monster-btn").style.display = "block";

    // Local-first image previews
    const localPortrait = (monster.stat_block && monster.stat_block.local_portrait_url) || (monster.portrait_url && monster.portrait_url.startsWith("/static/") ? monster.portrait_url : "") || (monster.stat_block && monster.stat_block.portrait_url && monster.stat_block.portrait_url.startsWith("/static/") ? monster.stat_block.portrait_url : "");
    const localToken = (monster.stat_block && monster.stat_block.local_token_url) || (monster.token_url && monster.token_url.startsWith("/static/") ? monster.token_url : "") || (monster.stat_block && monster.stat_block.token_url && monster.stat_block.token_url.startsWith("/static/") ? monster.stat_block.token_url : "");
    const cloudPortrait = (monster.stat_block && monster.stat_block.cloud_portrait_url) || (monster.portrait_url && monster.portrait_url.startsWith("http") ? monster.portrait_url : "") || (monster.stat_block && monster.stat_block.portrait_url && monster.stat_block.portrait_url.startsWith("http") ? monster.stat_block.portrait_url : "");
    const cloudToken = (monster.stat_block && monster.stat_block.cloud_token_url) || (monster.token_url && monster.token_url.startsWith("http") ? monster.token_url : "") || (monster.stat_block && monster.stat_block.token_url && monster.stat_block.token_url.startsWith("http") ? monster.stat_block.token_url : "");

    const portraitUrl = localPortrait || cloudPortrait || "";
    const tokenUrl = localToken || cloudToken || "";
    const hasCloudAsset = Boolean(cloudToken || cloudPortrait);
    const hasLocalAsset = Boolean(localToken || localPortrait);

    // Set portrait preview
    const portraitImg = document.getElementById("edit-monster-portrait-img");
    const portraitPlaceholder = document.getElementById("edit-monster-portrait-placeholder");
    if (portraitUrl) {
        portraitImg.src = portraitUrl;
        portraitImg.style.display = "block";
        portraitPlaceholder.style.display = "none";
    } else {
        portraitImg.style.display = "none";
        portraitPlaceholder.style.display = "block";
    }

    // Set token preview
    const tokenImg = document.getElementById("edit-monster-token-img");
    const tokenPlaceholder = document.getElementById("edit-monster-token-placeholder");
    if (tokenUrl) {
        tokenImg.src = tokenUrl;
        tokenImg.style.display = "block";
        tokenPlaceholder.style.display = "none";
    } else {
        tokenImg.style.display = "none";
        tokenPlaceholder.style.display = "block";
    }

    // Re-crop button display
    const recropBtn = document.getElementById("modal-recrop-btn");
    if (recropBtn) {
        recropBtn.style.display = portraitUrl ? "block" : "none";
    }

    // Cloud push & revert buttons
    const pushCloudBtn = document.getElementById("modal-push-cloud-btn");
    if (pushCloudBtn) {
        if (!hasCloudAsset && hasLocalAsset) {
            pushCloudBtn.style.display = "block";
            pushCloudBtn.onclick = () => pushCreatureToCloud(monster.id, pushCloudBtn);
        } else {
            pushCloudBtn.style.display = "none";
        }
    }

    const revertCloudBtn = document.getElementById("modal-revert-cloud-btn");
    if (revertCloudBtn) {
        if (hasCloudAsset) {
            revertCloudBtn.style.display = "block";
            revertCloudBtn.onclick = () => revertCreatureFromCloud(monster.id, revertCloudBtn);
        } else {
            revertCloudBtn.style.display = "none";
        }
    }

    const copyTokenBtn = document.getElementById("modal-copy-token-url-btn");
    if (copyTokenBtn) {
        const vttUrl = cloudToken || tokenUrl;
        if (vttUrl) {
            copyTokenBtn.style.display = "block";
            copyTokenBtn.onclick = () => {
                navigator.clipboard.writeText(vttUrl);
                const orig = copyTokenBtn.innerHTML;
                copyTokenBtn.innerHTML = "✅ Copied AboveVTT Token URL!";
                copyTokenBtn.style.color = "var(--accent-green)";
                setTimeout(() => {
                    copyTokenBtn.innerHTML = orig;
                    copyTokenBtn.style.color = "";
                }, 1500);
            };
        } else {
            copyTokenBtn.style.display = "none";
        }
    }

    document.getElementById("monster-editor-modal").classList.add("active");
}

async function saveMonsterFromModal() {
    if (!currentCampaignId) return;

    const entityId = document.getElementById("edit-monster-id").value;
    const name = document.getElementById("edit-monster-name").value.trim();
    const entityType = document.getElementById("edit-monster-entity-type")?.value || "monster";
    const cr = document.getElementById("edit-monster-cr").value.trim();
    const status = document.getElementById("edit-monster-status").value.trim();
    const description = document.getElementById("edit-monster-description").value.trim();
    const secrets = document.getElementById("edit-monster-secrets").value.trim();
    const vtt = document.getElementById("edit-monster-vtt").value.trim();

    if (!name) return alert("Monster name is required.");

    const btn = document.getElementById("save-monster-edit-btn");
    btn.disabled = true;
    btn.textContent = "Saving...";

    try {
        if (entityId) {
            // Update existing
            const res = await fetch(`/api/mechanics/monsters/${entityId}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    name: name,
                    entity_type: entityType,
                    cr: cr,
                    status: status,
                    description: description,
                    hidden_secrets: secrets,
                    vtt_markdown: vtt
                })
            });
            if (!res.ok) throw new Error("Failed to update monster");
        } else {
            // Create new
            const res = await fetch("/api/mechanics/monsters", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    campaign_id: currentCampaignId,
                    name: name,
                    entity_type: entityType,
                    cr: cr,
                    status: status || "Prepped",
                    description: description,
                    hidden_secrets: secrets,
                    vtt_markdown: vtt
                })
            });
            if (!res.ok) throw new Error("Failed to create monster");
        }

        document.getElementById("monster-editor-modal").classList.remove("active");
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Save monster error:", err);
        alert("Failed to save monster changes.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Save Changes";
    }
}

async function deleteMonsterFromModal() {
    const entityId = document.getElementById("edit-monster-id").value;
    const name = document.getElementById("edit-monster-name").value;
    if (!entityId) return;
    openDeleteCreatureModal(entityId, name);
}

async function deleteMonsterDirect(entityId, name) {
    if (!entityId) return;
    openDeleteCreatureModal(entityId, name);
}

function openDeleteCreatureModal(entityId, name) {
    const modal = document.getElementById("delete-creature-modal");
    if (!modal) return;
    const targetInput = document.getElementById("delete-creature-target-id");
    if (targetInput) targetInput.value = entityId;
    const msgEl = document.getElementById("delete-creature-msg");
    if (msgEl) msgEl.textContent = `Are you sure you want to permanently delete '${name || 'this creature'}' from the Bestiary?`;
    const cloudCheck = document.getElementById("delete-creature-cloud-check");
    if (cloudCheck) cloudCheck.checked = true;
    modal.classList.add("active");
}

function closeDeleteCreatureModal() {
    const modal = document.getElementById("delete-creature-modal");
    if (modal) modal.classList.remove("active");
}
window.closeDeleteCreatureModal = closeDeleteCreatureModal;

async function handleConfirmDeleteCreature() {
    const targetInput = document.getElementById("delete-creature-target-id");
    const entityId = targetInput ? targetInput.value : null;
    if (!entityId) return;

    const cloudCheck = document.getElementById("delete-creature-cloud-check");
    const deleteCloud = cloudCheck ? cloudCheck.checked : false;

    const confirmBtn = document.getElementById("confirm-delete-creature-btn");
    if (confirmBtn) {
        confirmBtn.disabled = true;
        confirmBtn.textContent = "Deleting...";
    }

    try {
        const url = `/api/mechanics/monsters/${entityId}?delete_cloud_assets=${deleteCloud}`;
        const res = await fetch(url, { method: "DELETE" });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "Failed to delete creature");
        }

        closeDeleteCreatureModal();
        const monsterEditModal = document.getElementById("monster-editor-modal");
        if (monsterEditModal && monsterEditModal.classList.contains("active")) {
            monsterEditModal.classList.remove("active");
        }
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Delete monster error:", err);
        alert("Error deleting monster: " + err.message);
    } finally {
        if (confirmBtn) {
            confirmBtn.disabled = false;
            confirmBtn.textContent = "Delete Creature";
        }
    }
}

async function pushCreatureToCloud(entityId, btnEl) {
    if (!entityId) return;
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = "⏳ Uploading...";
    }
    try {
        const res = await fetch("/api/assets/upload-creature-cloud", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ entity_id: entityId })
        });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || "Upload failed");
        }
        if (btnEl) {
            btnEl.innerHTML = "✅ Uploaded!";
            btnEl.style.color = "var(--accent-green)";
        }
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
        alert(`Successfully pushed assets to cloud storage!\nToken URL: ${data.token_url || 'N/A'}\nPortrait URL: ${data.portrait_url || 'N/A'}`);
    } catch (err) {
        console.error("Cloud push failed:", err);
        alert("Failed to push creature to cloud storage: " + err.message);
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = "☁️ Push Cloud";
            btnEl.style.color = "var(--accent-blue, #58a6ff)";
        }
    }
}

async function revertCreatureFromCloud(entityId, btnEl) {
    if (!entityId) return;
    if (!confirm("Are you sure you want to delete this creature's assets from cloud storage and revert to local storage?")) return;
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = "⏳ Removing...";
    }
    try {
        const res = await fetch("/api/assets/revert-creature-cloud", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ entity_id: entityId })
        });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || "Revert failed");
        }
        if (btnEl) {
            btnEl.innerHTML = "✅ Reverted!";
            btnEl.style.color = "var(--accent-green)";
        }
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
        const modal = document.getElementById("monster-editor-modal");
        if (modal && modal.classList.contains("active")) {
            const editId = document.getElementById("edit-monster-id")?.value;
            if (editId === entityId) {
                openMonsterEditorModal(entityId);
            }
        }
        alert(data.message || "Successfully removed assets from cloud storage!");
    } catch (err) {
        console.error("Cloud revert failed:", err);
        alert("Failed to revert cloud storage: " + err.message);
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = "🗑️ Del Cloud";
            btnEl.style.color = "var(--accent-red, #ff7b72)";
        }
    }
}

// Category Conversion for Monster / NPC
async function convertMonsterCategory() {
    const entityId = document.getElementById("edit-monster-id").value;
    const targetType = document.getElementById("edit-monster-convert-select").value;
    if (!entityId) return alert("No entity selected.");
    if (!confirm(`Are you sure you want to convert this record to a ${targetType}?`)) return;

    try {
        const res = await fetch(`/api/mechanics/entities/${entityId}/convert`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ target_type: targetType })
        });
        if (!res.ok) throw new Error("Conversion failed.");
        const data = await res.json();
        document.getElementById("monster-editor-modal").classList.remove("active");
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
        alert(`Successfully converted entity to ${data.converted_to}!`);
    } catch (err) {
        console.error("Convert error:", err);
        alert("Failed to convert category.");
    }
}

// Discuss Memory Record with the Loremaster with Full Context Priming
function openDiscussWithLoremaster(recordType, record) {
    const lmTabBtn = document.querySelector('.tab-btn[data-tab="loremaster"]');
    if (lmTabBtn) {
        lmTabBtn.click();
    }
    const input = document.getElementById("chat-input-loremaster");
    if (input) {
        let details = "";
        if (record.hidden_secrets) details = `Details: ${record.hidden_secrets.slice(0, 140)}`;
        else if (record.description) details = `Description: ${record.description.slice(0, 140)}`;
        else if (record.stat_sheet) details = `Stat Sheet: ${record.stat_sheet.slice(0, 100)}`;
        
        input.value = `Regarding ${recordType} "${record.name || record.character_name}" (Status: ${record.status || 'Active'}${details ? ' | ' + details : ''}): `;
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
    }
}

// Lore Proposals Management
let cachedPendingLore = [];

async function checkPendingLoreProposals(campaignId) {
    if (!campaignId) return;
    try {
        const res = await fetch(`/api/campaigns/${campaignId}/pending-lore`);
        if (!res.ok) return;
        const data = await res.json();
        cachedPendingLore = data.pending || [];
        
        let totalCount = 0;
        cachedPendingLore.forEach(p => {
            const su = (p.proposals && p.proposals.status_updates) ? p.proposals.status_updates.length : 0;
            const nd = (p.proposals && p.proposals.new_discoveries) ? p.proposals.new_discoveries.length : 0;
            totalCount += (su + nd);
        });

        const recapBtn = document.getElementById("open-recap-lore-proposals-btn");
        const memoryBtn = document.getElementById("open-memory-lore-proposals-btn");
        const recapCount = document.getElementById("recap-lore-proposals-count");
        const memoryCount = document.getElementById("memory-lore-proposals-count");

        if (totalCount > 0) {
            if (recapBtn) recapBtn.style.display = "inline-block";
            if (memoryBtn) memoryBtn.style.display = "inline-block";
            if (recapCount) recapCount.textContent = totalCount;
            if (memoryCount) memoryCount.textContent = totalCount;
        } else {
            if (recapBtn) recapBtn.style.display = "none";
            if (memoryBtn) memoryBtn.style.display = "none";
        }
    } catch (err) {
        console.error("Check pending lore error:", err);
    }
}

function syncFullReviewToSessionEditor() {
    const sessionModal = document.getElementById("session-editor-modal");
    if (!sessionModal || !sessionModal.classList.contains("active")) return;
    const activeSessionNum = document.getElementById("edit-recap-session-select")?.value;
    if (!activeSessionNum) return;

    const reviewCards = document.querySelectorAll("#lore-proposals-container .lore-proposal-card");
    reviewCards.forEach(rc => {
        if (String(rc.dataset.session) === String(activeSessionNum)) {
            const type = rc.dataset.type;
            const idx = rc.dataset.index;
            const isChecked = rc.querySelector(".lore-prop-check")?.checked || false;
            const statusVal = rc.querySelector(".lore-prop-status")?.value;
            const noteVal = rc.querySelector(".lore-prop-note")?.value;
            const descVal = rc.querySelector(".lore-prop-desc")?.value;

            const editorCard = document.querySelector(`#session-editor-lore-list .inline-lore-card[data-type="${type}"][data-idx="${idx}"]`);
            if (editorCard) {
                const editorCb = editorCard.querySelector(".session-editor-lore-check");
                if (editorCb) editorCb.checked = isChecked;
                const editorStatus = editorCard.querySelector(".inline-lore-status");
                if (editorStatus && statusVal !== undefined) editorStatus.value = statusVal;
                if (type === "status_update") {
                    const editorNote = editorCard.querySelector(".inline-lore-note");
                    if (editorNote && noteVal !== undefined) editorNote.value = noteVal;
                } else {
                    const editorDesc = editorCard.querySelector(".inline-lore-desc");
                    if (editorDesc && descVal !== undefined) editorDesc.value = descVal;
                }
            }
        }
    });

    const loreCountEl = document.getElementById("session-editor-lore-count");
    if (loreCountEl) {
        const checkboxes = document.querySelectorAll("#session-editor-lore-list .session-editor-lore-check");
        const total = checkboxes.length;
        const checkedCount = Array.from(checkboxes).filter(cb => cb.checked).length;
        loreCountEl.textContent = total > 0 ? `${checkedCount} of ${total} selected` : "0";
    }
}

let activeScannedDocContext = null;

function openLoreProposalsModal() {
    activeScannedDocContext = null;
    const titleEl = document.getElementById("lore-proposal-modal-title");
    if (titleEl) titleEl.textContent = "Review Proposed Lore Updates";

    const container = document.getElementById("lore-proposals-container");
    if (!container) return;
    container.innerHTML = "";

    const counterEl = document.getElementById("lore-proposal-modal-counter");

    if (!cachedPendingLore || cachedPendingLore.length === 0) {
        container.innerHTML = "<p style='color: var(--color-text-muted); font-size: 0.85rem;'>No pending lore proposals found.</p>";
        if (counterEl) counterEl.textContent = "0 of 0 selected";
        document.getElementById("lore-proposal-modal").classList.add("active");
        return;
    }

    const sessionModal = document.getElementById("session-editor-modal");
    const isSessionEditorOpen = sessionModal && sessionModal.classList.contains("active");
    const activeSessionNum = isSessionEditorOpen ? document.getElementById("edit-recap-session-select")?.value : null;

    cachedPendingLore.forEach(item => {
        const sNum = item.session_number;
        const props = item.proposals || {};
        const statusUpdates = props.status_updates || [];
        const newDiscoveries = props.new_discoveries || [];

        statusUpdates.forEach((su, idx) => {
            let isChecked = false;
            let proposedStatus = su.proposed_status || '';
            let chronoNote = su.chronological_note || '';

            if (isSessionEditorOpen && String(activeSessionNum) === String(sNum)) {
                const editorCard = document.querySelector(`#session-editor-lore-list .inline-lore-card[data-type="status_update"][data-idx="${idx}"]`);
                if (editorCard) {
                    isChecked = editorCard.querySelector(".session-editor-lore-check")?.checked || false;
                    const editorStatus = editorCard.querySelector(".inline-lore-status")?.value;
                    const editorNote = editorCard.querySelector(".inline-lore-note")?.value;
                    if (editorStatus !== undefined) proposedStatus = editorStatus;
                    if (editorNote !== undefined) chronoNote = editorNote;
                }
            }

            const card = document.createElement("div");
            card.className = "memory-card lore-proposal-card";
            card.dataset.session = sNum;
            card.dataset.type = "status_update";
            card.dataset.index = idx;
            card.style.cssText = "background: rgba(217, 119, 6, 0.08); border: 1px solid rgba(217, 119, 6, 0.45); border-radius: 6px; padding: 10px; margin-bottom: 10px;";

            card.innerHTML = `
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; flex-wrap: wrap; gap: 8px;">
                    <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; min-width: 0; margin-bottom: 0;">
                        <input type="checkbox" class="lore-prop-check" ${isChecked ? "checked" : ""} style="accent-color: var(--accent-gold); cursor: pointer;">
                        <span style="background: rgba(217, 119, 6, 0.25); color: #fbbf24; border: 1px solid #d97706; padding: 2px 6px; border-radius: 4px; font-size: 0.65rem; font-weight: bold; text-transform: uppercase;">🔄 ALTERATION</span>
                        <strong style="color: #fef3c7; font-size: 0.85rem;">[${escapeHtml(su.target_type || 'Entity')}] ${escapeHtml(su.target_name)}</strong>
                        <span class="badge" style="font-size: 0.6rem; background: var(--bg-darker); border: 1px solid var(--border-color);">Session ${sNum}</span>
                    </label>
                    <div style="display: flex; align-items: center; gap: 6px;">
                        <span style="font-size: 0.75rem; color: var(--color-text-muted); text-decoration: line-through;">Current: ${escapeHtml(su.current_status || 'Unknown')}</span>
                        <span style="font-size: 0.75rem; color: var(--accent-gold);">&rarr;</span>
                        <input type="text" class="lore-prop-status" value="${escapeHtml(proposedStatus)}" placeholder="Proposed Status" style="font-size: 0.75rem; padding: 3px 6px; width: 110px; background: rgba(0,0,0,0.4); border: 1px solid #d97706; color: #fbbf24; border-radius: 4px; font-weight: bold;">
                    </div>
                </div>
                <div style="font-size: 0.78rem; margin-bottom: 4px;">
                    <div style="display: flex; justify-content: space-between; font-size: 0.7rem; color: var(--color-text-muted); margin-bottom: 2px;">
                        <strong>Chronological Event Note (Appends to Record):</strong>
                        <span style="color: #fbbf24; font-style: italic;">Modifies existing entry</span>
                    </div>
                    <input type="text" class="lore-prop-note" value="${escapeHtml(chronoNote)}" placeholder="Note..." style="width: 100%; font-size: 0.75rem; padding: 4px 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; box-sizing: border-box;">
                </div>
                ${su.evidence_quote ? `<div style="font-size: 0.72rem; color: var(--color-text-muted); font-style: italic; margin-top: 4px;">"${escapeHtml(su.evidence_quote)}"</div>` : ''}
            `;
            container.appendChild(card);
        });

        newDiscoveries.forEach((nd, idx) => {
            let isChecked = false;
            let proposedStatus = nd.proposed_status || 'Active';
            let entryDesc = nd.description || '';

            if (isSessionEditorOpen && String(activeSessionNum) === String(sNum)) {
                const editorCard = document.querySelector(`#session-editor-lore-list .inline-lore-card[data-type="new_discovery"][data-idx="${idx}"]`);
                if (editorCard) {
                    isChecked = editorCard.querySelector(".session-editor-lore-check")?.checked || false;
                    const editorStatus = editorCard.querySelector(".inline-lore-status")?.value;
                    const editorDesc = editorCard.querySelector(".inline-lore-desc")?.value;
                    if (editorStatus !== undefined) proposedStatus = editorStatus;
                    if (editorDesc !== undefined) entryDesc = editorDesc;
                }
            }

            const card = document.createElement("div");
            card.className = "memory-card lore-proposal-card";
            card.dataset.session = sNum;
            card.dataset.type = "new_discovery";
            card.dataset.index = idx;
            card.style.cssText = "background: rgba(46, 160, 67, 0.08); border: 1px solid rgba(46, 160, 67, 0.45); border-radius: 6px; padding: 10px; margin-bottom: 10px;";

            card.innerHTML = `
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; flex-wrap: wrap; gap: 8px;">
                    <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; min-width: 0; margin-bottom: 0;">
                        <input type="checkbox" class="lore-prop-check" ${isChecked ? "checked" : ""} style="accent-color: var(--accent-green); cursor: pointer;">
                        <span style="background: rgba(46, 160, 67, 0.25); color: #6ee7b7; border: 1px solid #059669; padding: 2px 6px; border-radius: 4px; font-size: 0.65rem; font-weight: bold; text-transform: uppercase;">✨ NEW ENTRY</span>
                        <strong style="color: #ecfdf5; font-size: 0.85rem;">[New ${escapeHtml(nd.category || 'Asset')}] ${escapeHtml(nd.name)}</strong>
                        <span class="badge" style="font-size: 0.6rem; background: var(--bg-darker); border: 1px solid var(--border-color);">Session ${sNum}</span>
                    </label>
                    <div style="display: flex; align-items: center; gap: 6px;">
                        <span style="font-size: 0.75rem; color: var(--color-text-muted);">Initial Status:</span>
                        <input type="text" class="lore-prop-status" value="${escapeHtml(proposedStatus)}" placeholder="Initial Status" style="font-size: 0.75rem; padding: 3px 6px; width: 110px; background: rgba(0,0,0,0.4); border: 1px solid #059669; color: #6ee7b7; border-radius: 4px; font-weight: bold;">
                    </div>
                </div>
                <div style="font-size: 0.78rem; margin-bottom: 4px;">
                    <div style="display: flex; justify-content: space-between; font-size: 0.7rem; color: var(--color-text-muted); margin-bottom: 2px;">
                        <strong>Discovery Description:</strong>
                        <span style="color: #6ee7b7; font-style: italic;">Creates new campaign entry</span>
                    </div>
                    <textarea class="lore-prop-desc" placeholder="Entry description..." style="width: 100%; height: 50px; font-size: 0.75rem; padding: 4px 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; box-sizing: border-box; resize: vertical;">${escapeHtml(entryDesc)}</textarea>
                </div>
                ${nd.evidence_quote ? `<div style="font-size: 0.72rem; color: var(--color-text-muted); font-style: italic; margin-top: 4px;">"${escapeHtml(nd.evidence_quote)}"</div>` : ''}
            `;
            container.appendChild(card);
        });
    });

    const updateFullReviewModalLoreCount = () => {
        const checkboxes = document.querySelectorAll("#lore-proposals-container .lore-prop-check");
        const total = checkboxes.length;
        const checkedCount = Array.from(checkboxes).filter(cb => cb.checked).length;
        if (counterEl) {
            counterEl.textContent = total > 0 ? `${checkedCount} of ${total} selected` : "0";
        }
        const applyBtn = document.getElementById("apply-selected-lore-proposals-btn");
        if (applyBtn) {
            applyBtn.textContent = checkedCount > 0 ? `Apply Selected Updates (${checkedCount})` : "Apply Selected Updates";
        }
    };

    container.querySelectorAll(".lore-prop-check").forEach(cb => {
        cb.addEventListener("change", () => {
            updateFullReviewModalLoreCount();
            syncFullReviewToSessionEditor();
        });
    });

    container.querySelectorAll(".lore-prop-status, .lore-prop-note, .lore-prop-desc").forEach(inp => {
        inp.addEventListener("input", syncFullReviewToSessionEditor);
    });

    const toggleAllReviewBtn = document.getElementById("toggle-all-lore-modal-btn");
    if (toggleAllReviewBtn) {
        toggleAllReviewBtn.onclick = () => {
            const checkboxes = document.querySelectorAll("#lore-proposals-container .lore-prop-check");
            if (checkboxes.length === 0) return;
            const anyUnchecked = Array.from(checkboxes).some(cb => !cb.checked);
            checkboxes.forEach(cb => cb.checked = anyUnchecked);
            updateFullReviewModalLoreCount();
            syncFullReviewToSessionEditor();
        };
    }

    updateFullReviewModalLoreCount();
    document.getElementById("lore-proposal-modal").classList.add("active");
}

async function applySelectedLoreProposals() {
    if (!currentCampaignId) return;

    if (activeScannedDocContext) {
        const approved = activeScannedDocContext.entities.filter(e => e._selected !== false).map(e => ({
            name: e.name,
            category: e.category,
            status: e.status || "Active",
            details: e.details || "",
            is_major: Boolean(e.is_major)
        }));

        if (approved.length === 0) {
            return alert("Please select at least one proposed memory to apply.");
        }

        const applyBtn = document.getElementById("apply-selected-lore-proposals-btn");
        if (applyBtn) {
            applyBtn.disabled = true;
            applyBtn.textContent = "Applying...";
        }

        try {
            const res = await fetch(`/api/campaigns/${currentCampaignId}/commit-scanned-entities`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ approved_entities: approved })
            });

            if (!res.ok) {
                const err = await res.json();
                throw new Error(err.detail || "Failed to commit memories.");
            }

            const data = await res.json();
            document.getElementById("lore-proposal-modal").classList.remove("active");
            activeScannedDocContext = null;
            await loadCampaignMemory(currentCampaignId);
            alert(`🎉 Successfully committed ${data.added_count} memories from source document to campaign memory!`);
        } catch (err) {
            console.error("Commit scanned entities error:", err);
            alert("Failed to commit entities: " + err.message);
        } finally {
            if (applyBtn) {
                applyBtn.disabled = false;
                applyBtn.textContent = "Apply Selected Updates";
            }
        }
        return;
    }

    const cards = document.querySelectorAll("#lore-proposals-container .lore-proposal-card");
    const checkedCards = document.querySelectorAll("#lore-proposals-container .lore-prop-check:checked");
    if (checkedCards.length === 0) {
        return alert("Please select at least one proposal to apply.");
    }

    const sessionMap = {};

    cards.forEach(card => {
        const checked = card.querySelector(".lore-prop-check").checked;
        if (!checked) return;

        const sNum = card.dataset.session;
        const type = card.dataset.type;
        const idx = parseInt(card.dataset.index, 10);
        
        if (!sessionMap[sNum]) {
            sessionMap[sNum] = { updates: [], discoveries: [] };
        }

        const sessionItem = cachedPendingLore.find(p => String(p.session_number) === String(sNum));
        if (!sessionItem) return;

        if (type === "status_update") {
            const original = sessionItem.proposals.status_updates[idx];
            const editedStatus = card.querySelector(".lore-prop-status").value.trim();
            const editedNote = card.querySelector(".lore-prop-note").value.trim();
            sessionMap[sNum].updates.push({
                ...original,
                proposed_status: editedStatus || original.proposed_status,
                chronological_note: editedNote || original.chronological_note,
                session_number: sNum
            });
        } else if (type === "new_discovery") {
            const original = sessionItem.proposals.new_discoveries[idx];
            const editedStatus = card.querySelector(".lore-prop-status").value.trim();
            const editedDesc = card.querySelector(".lore-prop-desc").value.trim();
            sessionMap[sNum].discoveries.push({
                ...original,
                proposed_status: editedStatus || original.proposed_status,
                description: editedDesc || original.description
            });
        }
    });

    const applyBtn = document.getElementById("apply-selected-lore-proposals-btn");
    applyBtn.disabled = true;
    applyBtn.textContent = "Applying...";

    try {
        let totalApplied = 0;
        for (const [sNum, data] of Object.entries(sessionMap)) {
            const res = await fetch(`/api/campaigns/${currentCampaignId}/apply-lore-proposals`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    session_number: sNum,
                    approved_updates: data.updates,
                    approved_discoveries: data.discoveries
                })
            });
            if (res.ok) {
                const out = await res.json();
                totalApplied += (out.applied_count || 0);
            }
        }

        document.getElementById("lore-proposal-modal").classList.remove("active");
        await loadCampaignMemory(currentCampaignId);
        await checkPendingLoreProposals(currentCampaignId);
        const sessionModal = document.getElementById("session-editor-modal");
        if (sessionModal && sessionModal.classList.contains("active")) {
            await handleSessionSelectChange();
        }
        alert(`Successfully applied ${totalApplied} lore updates to campaign memory!`);
    } catch (err) {
        console.error("Apply lore error:", err);
        alert("Failed to apply lore proposals.");
    } finally {
        applyBtn.disabled = false;
        applyBtn.textContent = "Apply Selected Updates";
    }
}

async function dismissAllLoreProposals() {
    if (activeScannedDocContext) {
        if (!confirm("Are you sure you want to dismiss all proposed memories from this document scan?")) return;
        activeScannedDocContext = null;
        document.getElementById("lore-proposal-modal").classList.remove("active");
        return;
    }
    if (!currentCampaignId || !confirm("Are you sure you want to dismiss all pending lore proposals?")) return;
    try {
        for (const item of cachedPendingLore) {
            await fetch(`/api/campaigns/${currentCampaignId}/apply-lore-proposals`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    session_number: item.session_number,
                    approved_updates: [],
                    approved_discoveries: [],
                    dismiss_all: true
                })
            });
        }
        document.getElementById("lore-proposal-modal").classList.remove("active");
        await checkPendingLoreProposals(currentCampaignId);
        const sessionModal = document.getElementById("session-editor-modal");
        if (sessionModal && sessionModal.classList.contains("active")) {
            await handleSessionSelectChange();
        }
    } catch (err) {
        console.error("Dismiss lore error:", err);
    }
}

// G. Copy to Clipboard
function handleCopyToClipboard() {
    const pre = document.getElementById("vtt-markdown-output");
    const forgeSelectId = document.getElementById("forge-monster-select")?.value;
    const forgeName = document.getElementById("monster-name")?.value;
    const forgeEnt = (forgeSelectId && Array.isArray(cachedBestiary))
        ? cachedBestiary.find(m => m.id === forgeSelectId)
        : null;
    const mediaUrls = forgeEnt ? getBestiaryCloudMediaUrls(forgeEnt) : findBestiaryCloudMediaByName(forgeName);
    copyVttStatBlockToClipboard(pre.textContent, mediaUrls).then(() => {
        const copyBtn = document.getElementById("copy-vtt-btn");
        const originalText = copyBtn.textContent;
        copyBtn.textContent = "Copied!";
        copyBtn.style.color = "var(--accent-green)";
        
        setTimeout(() => {
            copyBtn.textContent = originalText;
            copyBtn.style.color = "";
        }, 1500);
    });
}

// H. Art Concept Drafting (handled by unified handleGenerateConcepts in Visual Asset Pipeline)



// J. Agent Interview (Self-Audit modal)
async function handleAgentInterview(agentName) {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/agents/${agentName}/interview`, { method: "POST" });
        if (!res.ok) return alert("Failed to fetch interview questions.");
        
        const data = await res.json();
        
        // Set modal title
        const agentLabel = agentName.replace("_", " ");
        document.getElementById("modal-agent-title").textContent = `The ${agentLabel.toUpperCase()} - Focus Checklist`;
        
        // Populate modal body
        const container = document.getElementById("modal-checklist-container");
        container.innerHTML = "";
        
        data.questions.forEach((q, idx) => {
            const row = document.createElement("div");
            row.className = "checklist-item";
            row.innerHTML = `
                <input type="checkbox" id="q-${idx}">
                <label for="q-${idx}"><strong>Request:</strong> ${q}</label>
            `;
            container.appendChild(row);
        });

        // Open modal
        document.getElementById("interview-modal").classList.add("active");

    } catch (err) {
        console.error(err);
    }
}

// K. Export Campaign (Save File)
async function handleExportCampaign() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/export`);
        const data = await res.json();
        
        // Trigger browser file download
        const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(data, null, 2));
        const downloadAnchor = document.createElement("a");
        downloadAnchor.setAttribute("href", dataStr);
        
        const campaignName = document.getElementById("campaign-select").selectedOptions[0].textContent;
        const cleanName = campaignName.replace(/[^a-z0-9]/gi, '_').toLowerCase();
        
        downloadAnchor.setAttribute("download", `${cleanName}_save_state.json`);
        document.body.appendChild(downloadAnchor);
        downloadAnchor.click();
        downloadAnchor.remove();

    } catch (err) {
        console.error(err);
    }
}

// L. Import Campaign (Load File)
function handleImportCampaign(e) {
    const file = e.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = async function(evt) {
        try {
            const payload = JSON.parse(evt.target.result);
            // Pass the clean file name as campaign name
            payload.file_name = file.name.replace(/\.json$/i, '');
            
            const res = await fetch("/api/campaigns/import", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });

            if (!res.ok) {
                const err = await res.json();
                return alert(err.detail || "Import failed.");
            }

            const data = await res.json();
            alert(`Campaign state loaded successfully! Imported as: '${data.campaign_name}'`);
            
            // Reload list and select the newly imported campaign
            await loadCampaigns(data.campaign_id);

        } catch (err) {
            alert("Error parsing JSON file. Make sure it is a valid campaign save state.");
            console.error(err);
        }
    };
    reader.readAsText(file);
}

// === CHATBOT & MEMORY SYSTEM IMPLEMENTATION ===

// 1. Load chat logs for all 3 agents
function loadAllChatHistories(campaignId) {
    ["loremaster", "the_smith", "the_artist"].forEach(agent => {
        loadChatHistory(campaignId, agent);
    });
}

// 2. Fetch and render chat history for a specific agent
async function loadChatHistory(campaignId, agentName) {
    const container = document.getElementById(`chat-messages-${agentName}`);
    if (!container) return;

    try {
        const res = await fetch(`/api/chat/${campaignId}/${agentName}`);
        if (!res.ok) return;
        const messages = await res.ok ? await res.json() : [];

        // Base greetings when conversation is empty
        const greetings = {
            loremaster: "Hello, GM. I am the Loremaster. Ask me anything about our story, NPC motivations, or campaign lore.",
            the_smith: "Greetings. I am The Smith. I maintain the combat systems and rules validation. Ask me questions about monster stats, encounter mechanics, or rule balances.",
            the_artist: "Hello, GM. I am The Artist. I convert your scenes or monsters into visual prompts. Ask me to design token styles, map themes, or visual descriptions."
        };

        const avatarLabels = {
            loremaster: "LM",
            the_smith: "TS",
            the_artist: "TA"
        };

        // Clear container and append messages
        container.innerHTML = "";
        
        // Always append initial greeting first
        const greetingBubble = document.createElement("div");
        greetingBubble.className = "chat-bubble agent";
        greetingBubble.innerHTML = `
            <div class="chat-avatar">${avatarLabels[agentName]}</div>
            <div class="chat-text">${greetings[agentName]}</div>
        `;
        container.appendChild(greetingBubble);

        messages.forEach(msg => {
            const bubble = document.createElement("div");
            bubble.className = `chat-bubble ${msg.sender === "user" ? "user" : "agent"}`;
            const avatar = msg.sender === "user" ? "GM" : avatarLabels[agentName];
            
            let debugInfo = "";
            if (msg.error_details) {
                debugInfo = `<div class="chat-debug-info" title="Gemini API failed during this turn and fell back to offline response.">⚠️ API Fallback active: ${msg.error_details}</div>`;
            }

            let proposalsHtml = "";
            if (msg.proposals && msg.proposals.length > 0) {
                proposalsHtml = renderMessageProposalsHtml(msg.id, msg.proposals);
            }
            
            bubble.innerHTML = `
                <div class="chat-avatar">${avatar}</div>
                <div class="chat-text">
                    ${formatMarkdown(msg.content)}
                    ${debugInfo}
                    ${proposalsHtml}
                    <button class="delete-msg-btn" data-msg-id="${msg.id}" title="Delete message">&times;</button>
                </div>
            `;
            container.appendChild(bubble);
        });

        // Scroll to bottom immediately and after layout paint
        container.scrollTop = container.scrollHeight;
        setTimeout(() => {
            container.scrollTop = container.scrollHeight;
        }, 60);

    } catch (err) {
        console.error(`Error loading chat history for ${agentName}:`, err);
    }
}

function renderMessageProposalsHtml(messageId, proposals) {
    if (!proposals || proposals.length === 0) return "";
    
    const pendingCount = proposals.filter(p => p.status === "pending").length;
    let headerHtml = "";
    if (pendingCount > 1) {
        headerHtml = `
            <div class="proposals-bulk-header">
                <span>📋 <b>${pendingCount} Pending Memory Proposals</b></span>
                <button class="btn-approve-all-proposals" onclick="applyAllProposals('${messageId}', this)">✓ Approve All (${pendingCount})</button>
            </div>
        `;
    }

    const cardsHtml = proposals.map(p => {
        let statusBadge = "";
        let actionsHtml = "";
        if (p.status === "pending") {
            statusBadge = `<span class="badge-pending">Pending GM Approval</span>`;
            actionsHtml = `
                <div class="proposal-btn-group">
                    <button class="btn-approve-proposal" onclick="applyMemoryProposal('${p.id}', this)">✓ Approve & Apply to Memory</button>
                    <button class="btn-reject-proposal" onclick="rejectMemoryProposal('${p.id}', this)">✗ Decline</button>
                </div>
            `;
        } else if (p.status === "approved") {
            statusBadge = `<span class="badge-approved">✅ Approved & Saved</span>`;
            actionsHtml = `<div class="proposal-status-note">Saved to ${escapeHtml(p.target_section || "Memory")}</div>`;
        } else {
            statusBadge = `<span class="badge-rejected">❌ Declined</span>`;
            actionsHtml = `<div class="proposal-status-note">Declined by GM</div>`;
        }

        let secEmoji = "📝";
        const secLower = (p.target_section || "").toLowerCase();
        if (secLower.includes("major") || secLower.includes("core")) secEmoji = "🌟";
        else if (secLower.includes("npc") || secLower.includes("monster")) secEmoji = "⚔️";
        else if (secLower.includes("location")) secEmoji = "🏰";
        else if (secLower.includes("asset")) secEmoji = "💎";
        else if (secLower.includes("recap") || secLower.includes("session")) secEmoji = "📜";

        const actionFormatted = p.action ? (p.action.charAt(0).toUpperCase() + p.action.slice(1)) : "Update";
        const revisedBadge = p.is_revised ? `<span class="proposal-action-badge" style="background: rgba(33, 150, 243, 0.2); color: #64b5f6; border: 1px solid rgba(33, 150, 243, 0.3);">Revised Draft</span>` : "";
        const summaryText = p.summary ? `<div class="proposal-summary">${escapeHtml(p.summary)}</div>` : "";
        const previewContent = p.proposed_content ? escapeHtml(p.proposed_content) : "";

        return `
            <div class="chat-proposal-card" id="proposal-card-${p.id}">
                <div class="proposal-card-header">
                    <span class="proposal-section-badge">${secEmoji} ${escapeHtml(p.target_section || "Memory")}</span>
                    <span class="proposal-action-badge">${escapeHtml(actionFormatted)}</span>
                    ${revisedBadge}
                    ${statusBadge}
                </div>
                <div class="proposal-target-title"><b>${escapeHtml(p.target_name)}</b></div>
                ${summaryText}
                <div class="proposal-diff-box">
                    <pre><code>${previewContent}</code></pre>
                </div>
                ${actionsHtml}
            </div>
        `;
    }).join("");

    return `
        <div class="chat-proposals-container" id="proposals-container-${messageId}">
            ${headerHtml}
            ${cardsHtml}
        </div>
    `;
}

async function applyMemoryProposal(proposalId, btn) {
    if (!currentCampaignId) return;
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Applying...";
    }
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/memory-proposals/${proposalId}/apply`, {
            method: "POST"
        });
        const data = await res.json();
        if (res.ok && data.success) {
            const card = document.getElementById(`proposal-card-${proposalId}`);
            if (card) {
                const badge = card.querySelector(".badge-pending");
                if (badge) {
                    badge.className = "badge-approved";
                    badge.textContent = "✅ Approved & Saved";
                }
                const btnGroup = card.querySelector(".proposal-btn-group");
                if (btnGroup) {
                    btnGroup.innerHTML = `<div class="proposal-status-note">Saved to Campaign Memory!</div>`;
                }
            }
            loadCampaignMemory(currentCampaignId);
            try { populateSessionEditorDropdown(currentCampaignId); } catch (e) {}
        } else {
            alert(data.message || "Failed to apply proposal.");
            if (btn) {
                btn.disabled = false;
                btn.textContent = "✓ Approve & Apply to Memory";
            }
        }
    } catch (err) {
        console.error("Error applying memory proposal:", err);
        if (btn) {
            btn.disabled = false;
            btn.textContent = "✓ Approve & Apply to Memory";
        }
    }
}

async function rejectMemoryProposal(proposalId, btn) {
    if (!currentCampaignId) return;
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Declining...";
    }
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/memory-proposals/${proposalId}/reject`, {
            method: "POST"
        });
        const data = await res.json();
        if (res.ok && data.success) {
            const card = document.getElementById(`proposal-card-${proposalId}`);
            if (card) {
                const badge = card.querySelector(".badge-pending");
                if (badge) {
                    badge.className = "badge-rejected";
                    badge.textContent = "❌ Declined";
                }
                const btnGroup = card.querySelector(".proposal-btn-group");
                if (btnGroup) {
                    btnGroup.innerHTML = `<div class="proposal-status-note">Declined by GM</div>`;
                }
            }
        } else {
            alert(data.message || "Failed to decline proposal.");
            if (btn) {
                btn.disabled = false;
                btn.textContent = "✗ Decline";
            }
        }
    } catch (err) {
        console.error("Error declining memory proposal:", err);
        if (btn) {
            btn.disabled = false;
            btn.textContent = "✗ Decline";
        }
    }
}

async function applyAllProposals(messageId, btn) {
    if (!currentCampaignId) return;
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Applying all...";
    }
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/memory-proposals/message/${messageId}/apply-all`, {
            method: "POST"
        });
        const data = await res.json();
        if (res.ok && data.success) {
            const container = document.getElementById(`proposals-container-${messageId}`);
            if (container) {
                container.querySelectorAll(".chat-proposal-card").forEach(card => {
                    const badge = card.querySelector(".badge-pending");
                    if (badge) {
                        badge.className = "badge-approved";
                        badge.textContent = "✅ Approved & Saved";
                    }
                    const btnGroup = card.querySelector(".proposal-btn-group");
                    if (btnGroup) {
                        btnGroup.innerHTML = `<div class="proposal-status-note">Saved to Campaign Memory!</div>`;
                    }
                });
                const bulkHeader = container.querySelector(".proposals-bulk-header");
                if (bulkHeader) {
                    bulkHeader.innerHTML = `<span>✅ <b>All proposals approved and saved!</b></span>`;
                }
            }
            loadCampaignMemory(currentCampaignId);
            try { populateSessionEditorDropdown(currentCampaignId); } catch (e) {}
        } else {
            alert(data.message || "Failed to apply proposals.");
            if (btn) {
                btn.disabled = false;
                btn.textContent = "✓ Approve All";
            }
        }
    } catch (err) {
        console.error("Error applying all proposals:", err);
        if (btn) {
            btn.disabled = false;
            btn.textContent = "✓ Approve All";
        }
    }
}

// 3. Post a new chat message and render response
async function sendChatMessage(agentName) {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    
    const input = document.getElementById(`chat-input-${agentName}`);
    let messageText = input.value.trim();
    
    const atts = pendingAttachments[agentName] || [];
    if (atts.some(a => a.is_uploading)) {
        alert("Please wait for images to finish uploading before sending.");
        return;
    }

    const imageUrls = [];
    if (atts.length > 0) {
        const mdAttachments = atts.map((att, idx) => {
            if (att.is_image) {
                imageUrls.push(att.local_url);
                return `![Image ${idx + 1}: ${att.filename}](${att.local_url})`;
            } else {
                return `[${att.filename}](${att.local_url})`;
            }
        }).join("\n\n");
        messageText = messageText ? `${messageText}\n\n${mdAttachments}` : mdAttachments;
    }
    
    if (!messageText) return;

    // Clear input immediately
    input.value = "";
    input.style.height = "auto";
    
    // Clear pending attachments
    pendingAttachments[agentName] = [];
    renderAttachmentPreview(agentName);

    const container = document.getElementById(`chat-messages-${agentName}`);
    
    // Append user bubble on screen immediately
    const userBubble = document.createElement("div");
    userBubble.className = "chat-bubble user";
    userBubble.innerHTML = `
        <div class="chat-avatar">GM</div>
        <div class="chat-text">${formatMarkdown(messageText)}</div>
    `;
    container.appendChild(userBubble);
    container.scrollTop = container.scrollHeight;

    // Show temporary "thinking" bubble from the agent
    const avatarLabels = {
        loremaster: "LM",
        the_smith: "TS",
        the_artist: "TA"
    };

    const thinkingBubble = document.createElement("div");
    thinkingBubble.className = "chat-bubble agent thinking-bubble";
    thinkingBubble.innerHTML = `
        <div class="chat-avatar">${avatarLabels[agentName] || "AI"}</div>
        <div class="chat-text"><i>Thinking...</i></div>
    `;
    container.appendChild(thinkingBubble);
    container.scrollTop = container.scrollHeight;

    try {
        const res = await fetch(`/api/chat/${currentCampaignId}/${agentName}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ content: messageText, image_urls: imageUrls })
        });

        // Remove thinking bubble
        thinkingBubble.remove();

        if (!res.ok) {
            let errorText = "Failed to reach the agent. Please verify network or key config.";
            try {
                const errData = await res.json();
                if (errData && errData.detail) {
                    errorText = `Error: ${errData.detail}`;
                }
            } catch (e) {
                errorText = `Error ${res.status}: ${res.statusText || 'Failed to reach the agent.'}`;
            }
            const errBubble = document.createElement("div");
            errBubble.className = "chat-bubble agent";
            errBubble.innerHTML = `
                <div class="chat-avatar">${avatarLabels[agentName]}</div>
                <div class="chat-text" style="color: var(--accent-red)">
                    ${errorText}
                    <button class="delete-msg-btn" data-msg-id="" title="Clear error">&times;</button>
                </div>
            `;
            container.appendChild(errBubble);
            container.scrollTop = container.scrollHeight;
            return;
        }

        const data = await res.json();
        
        // Reload history so both user and agent bubbles get their proper database IDs and delete buttons
        loadChatHistory(currentCampaignId, agentName);

        // Intercept Artist image generation trigger
        if ((agentName === "the_artist" || agentName === "loremaster") && data.options && data.options.length >= 1) {
            if (typeof renderArtistOptionsGrid === "function") {
                renderArtistOptionsGrid(data.options);
            }
        }

        // Reload GUI memory dashboard, directives, bestiary, and VTT assets list in case the chat command created/modified them!
        loadCampaignMemory(currentCampaignId);
        loadDirectives(currentCampaignId);
        loadBestiaryList(currentCampaignId);
        loadVttAssetsList(currentCampaignId);

    } catch (err) {
        thinkingBubble.remove();
        console.error(`Error sending message to ${agentName}:`, err);
        const errBubble = document.createElement("div");
        errBubble.className = "chat-bubble agent";
        errBubble.innerHTML = `
            <div class="chat-avatar">${avatarLabels[agentName]}</div>
            <div class="chat-text" style="color: var(--accent-red)">
                Connection failed: ${err.message || 'Check local server status.'}
                <button class="delete-msg-btn" data-msg-id="" title="Clear error">&times;</button>
            </div>
        `;
        container.appendChild(errBubble);
        container.scrollTop = container.scrollHeight;
    }
}

// === MEMORY DASHBOARD & DIRECTIVES WORKSPACE CONTROLS ===
function setupMemoryDashboardControls() {
    // 1. Sub-nav Switcher between Campaign Memory and Settings & Directives
    const memSubBtn = document.getElementById("memory-subnav-memory-btn");
    const setSubBtn = document.getElementById("memory-subnav-settings-btn");
    const memWorkspace = document.getElementById("memory-view-workspace");
    const setWorkspace = document.getElementById("settings-view-workspace");

    if (memSubBtn && setSubBtn) {
        memSubBtn.addEventListener("click", () => {
            memSubBtn.classList.add("active");
            setSubBtn.classList.remove("active");
            if (memWorkspace) memWorkspace.classList.add("active");
            if (setWorkspace) setWorkspace.classList.remove("active");
        });
        setSubBtn.addEventListener("click", () => {
            setSubBtn.classList.add("active");
            memSubBtn.classList.remove("active");
            if (setWorkspace) setWorkspace.classList.add("active");
            if (memWorkspace) memWorkspace.classList.remove("active");
        });
    }

    // 2. Category Filter Pills (Event delegation ensuring clicks on child text/spans register reliably)
    const pillsContainer = document.getElementById("memory-category-pills");
    if (pillsContainer) {
        pillsContainer.addEventListener("click", (e) => {
            const pill = e.target.closest(".memory-cat-pill");
            if (!pill) return;
            document.querySelectorAll(".memory-cat-pill").forEach(p => p.classList.remove("active"));
            pill.classList.add("active");
            const cat = pill.getAttribute("data-cat") || "all";
            if (cat === "recaps") {
                setRecapsSectionCollapsed(false);
            }
            filterMemoryDashboard(cat);
        });
    }

    // 3. Search Box with Instant Filtering
    const searchInput = document.getElementById("memory-search-input");
    if (searchInput) {
        searchInput.addEventListener("input", () => {
            const activePill = document.querySelector(".memory-cat-pill.active");
            const cat = activePill ? activePill.getAttribute("data-cat") : "all";
            filterMemoryDashboard(cat);
        });
    }

    // 4. Directive Agent Switcher Tabs (Loremaster, The Smith, The Artist)
    const agentTabs = document.querySelectorAll(".directive-agent-tab");
    agentTabs.forEach(tab => {
        tab.addEventListener("click", () => {
            agentTabs.forEach(t => t.classList.remove("active"));
            tab.classList.add("active");
            const agent = tab.getAttribute("data-agent");
            currentStudioAgent = agent || "loremaster";
            renderDirectiveStudio(currentStudioAgent);
        });
    });

    // 5. NPCs & Bestiary Sub-filter Pills
    const npcSubfilters = document.getElementById("npc-bestiary-subfilters");
    if (npcSubfilters) {
        npcSubfilters.addEventListener("click", (e) => {
            const pill = e.target.closest(".npc-subfilter-pill");
            if (!pill) return;
            npcSubfilters.querySelectorAll(".npc-subfilter-pill").forEach(p => {
                p.classList.remove("active");
                p.style.borderColor = "";
                p.style.color = "";
                p.style.background = "";
            });
            pill.classList.add("active");
            pill.style.borderColor = "var(--accent-gold)";
            pill.style.color = "var(--accent-gold)";
            pill.style.background = "rgba(212,175,55,0.15)";
            currentNpcSubfilter = pill.getAttribute("data-subfilter") || "active";
            const activeCatPill = document.querySelector(".memory-cat-pill.active");
            filterMemoryDashboard(activeCatPill ? activeCatPill.getAttribute("data-cat") : "all");
        });
    }

    // 6. Chronological Session Recaps Collapsible Section
    const recapsSectionHeader = document.getElementById("memory-recaps-section-header");
    const recapsToggleBtn = document.getElementById("memory-recaps-toggle-btn");
    const toggleRecapsHandler = (e) => {
        if (e) e.stopPropagation();
        const section = document.querySelector('.memory-section-card[data-section="recaps"]');
        if (!section) return;
        const isCollapsed = section.classList.contains("collapsed");
        setRecapsSectionCollapsed(!isCollapsed);
    };
    if (recapsSectionHeader) {
        recapsSectionHeader.addEventListener("click", () => {
            const section = document.querySelector('.memory-section-card[data-section="recaps"]');
            if (!section) return;
            const isCollapsed = section.classList.contains("collapsed");
            setRecapsSectionCollapsed(!isCollapsed);
        });
    }
    if (recapsToggleBtn) {
        recapsToggleBtn.addEventListener("click", toggleRecapsHandler);
    }
}

let currentNpcSubfilter = "active";

async function quickUpdateEntityStatus(entityId, newStatus) {
    if (!currentCampaignId || !entityId) return;
    try {
        const res = await fetch(`/api/mechanics/monsters/${entityId}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: newStatus })
        });
        if (!res.ok) throw new Error("Failed to update status");
        await loadBestiaryList(currentCampaignId);
        await loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Quick status update error:", err);
        alert("Failed to update status.");
    }
}

function filterMemoryDashboard(category = "all") {
    const query = (document.getElementById("memory-search-input")?.value || "").toLowerCase().trim();
    const sections = document.querySelectorAll(".memory-section-card");
    let totalVisible = 0;

    sections.forEach(section => {
        const secCat = section.getAttribute("data-section");
        const categoryMatch = (category === "all" || category === secCat);

        if (!categoryMatch) {
            section.classList.add("hidden");
            return;
        }

        const isNpcSection = (secCat === "npcs");
        const cards = section.querySelectorAll(".memory-card");
        let visibleCardsInSection = 0;

        cards.forEach(card => {
            const text = card.textContent.toLowerCase();
            const matchesQuery = !query || text.includes(query);
            let matchesSubfilter = true;

            if (isNpcSection && !query) {
                const eType = card.getAttribute("data-entity-type") || "npc";
                const lifecycle = card.getAttribute("data-lifecycle") || "active";
                if (currentNpcSubfilter === "npc") {
                    matchesSubfilter = (eType === "npc");
                } else if (currentNpcSubfilter === "monster") {
                    matchesSubfilter = (eType === "monster");
                } else if (currentNpcSubfilter === "prepped") {
                    matchesSubfilter = (lifecycle === "prepped");
                } else if (currentNpcSubfilter === "archived") {
                    matchesSubfilter = (lifecycle === "archived");
                }
            }

            if (matchesQuery && matchesSubfilter) {
                card.classList.remove("hidden");
                visibleCardsInSection++;
            } else {
                card.classList.add("hidden");
            }
        });

        // Handle collapsible drawers inside the section
        const drawers = section.querySelectorAll("details.memory-archive-drawer");
        drawers.forEach(drawer => {
            const drawerType = drawer.getAttribute("data-drawer-type") || "archived";
            const visibleInDrawer = drawer.querySelectorAll(".memory-card:not(.hidden)").length;
            const badgeEl = drawer.querySelector(".drawer-count-badge");
            if (badgeEl) {
                badgeEl.textContent = String(visibleInDrawer);
            }

            if (visibleInDrawer === 0) {
                drawer.style.display = "none";
            } else {
                drawer.style.display = "block";
                if (query) {
                    drawer.open = true;
                } else if (isNpcSection) {
                    if (currentNpcSubfilter === "prepped" && drawerType === "prepped") {
                        drawer.open = true;
                    } else if (currentNpcSubfilter === "archived" && drawerType === "archived") {
                        drawer.open = true;
                    } else if (currentNpcSubfilter === "all") {
                        drawer.open = true;
                    } else if (currentNpcSubfilter === "active") {
                        drawer.open = false;
                    }
                }
            }
        });

        // If a search query is active and this section has no matching cards, hide the section header
        if (query && visibleCardsInSection === 0) {
            section.classList.add("hidden");
        } else {
            section.classList.remove("hidden");
            if (secCat === "recaps" && query && visibleCardsInSection > 0) {
                setRecapsSectionCollapsed(false);
            }
        }

        totalVisible += visibleCardsInSection;
    });

    const noMatches = document.getElementById("memory-no-matches");
    if (noMatches) {
        noMatches.style.display = (totalVisible === 0) ? "block" : "none";
    }
}

function setRecapsSectionCollapsed(collapsed) {
    const section = document.querySelector('.memory-section-card[data-section="recaps"]');
    if (!section) return;
    const btn = document.getElementById("memory-recaps-toggle-btn");
    const chevron = document.getElementById("memory-recaps-chevron");
    const container = document.getElementById("memory-recaps-container");
    const countBadge = document.getElementById("memory-recaps-count-badge");
    const countText = countBadge ? countBadge.textContent.replace(/\D+/g, "") : "";

    if (collapsed) {
        section.classList.add("collapsed");
        if (container) container.style.display = "none";
        if (btn) btn.textContent = countText ? `▶ Expand Recaps (${countText})` : "▶ Expand Recaps";
        if (chevron) chevron.textContent = "▶";
    } else {
        section.classList.remove("collapsed");
        if (container) container.style.display = "grid";
        if (btn) btn.textContent = "▼ Collapse Recaps";
        if (chevron) chevron.textContent = "▼";
    }
}

function createCollapsibleMemoryDrawer(titleText, iconEmoji, count, drawerType = "archived", accentColor = "var(--color-text-muted)") {
    const details = document.createElement("details");
    details.className = "memory-archive-drawer";
    details.setAttribute("data-drawer-type", drawerType);
    details.style.cssText = "margin-top: 10px; border: 1px dashed var(--border-color); border-radius: 6px; background: rgba(0, 0, 0, 0.22); overflow: hidden;";

    const summary = document.createElement("summary");
    summary.style.cssText = `cursor: pointer; padding: 8px 12px; font-size: 0.78rem; font-weight: 600; color: ${accentColor}; display: flex; align-items: center; justify-content: space-between; user-select: none; background: rgba(255, 255, 255, 0.02);`;
    summary.innerHTML = `
        <span style="display: flex; align-items: center; gap: 6px;">
            <span>${iconEmoji}</span>
            <span>${escapeHtml(titleText)}</span>
        </span>
        <span class="badge drawer-count-badge" style="font-size: 0.68rem; background: var(--bg-darker); border: 1px solid var(--border-color); color: ${accentColor};">${count}</span>
    `;

    const body = document.createElement("div");
    body.className = "memory-drawer-body";
    body.style.cssText = "padding: 8px 10px; display: flex; flex-direction: column; gap: 8px; border-top: 1px dashed rgba(255,255,255,0.06);";

    details.appendChild(summary);
    details.appendChild(body);
    return { details, body };
}

// 4. Fetch campaign export and render Memory Dashboard (Story, Characters, Entities)
async function loadCampaignMemory(campaignId) {
    const docsContainer = document.getElementById("memory-documents-container");
    const majorInfoContainer = document.getElementById("memory-major-info-container");
    const recapsContainer = document.getElementById("memory-recaps-container");
    const savedRecapsList = document.getElementById("saved-session-recaps-list");
    const savedRecapsCount = document.getElementById("saved-recaps-count");
    const nodesContainer = document.getElementById("memory-nodes-container");
    const playersContainer = document.getElementById("memory-players-container");
    const entitiesContainer = document.getElementById("memory-entities-container");
    
    if (!nodesContainer || !playersContainer || !entitiesContainer) return;

    try {
        const res = await fetch(`/api/campaigns/${campaignId}/export`);
        if (!res.ok) return;
        const data = await res.json();
        window.currentCampaignData = data;
        populateArtistMonsterDropdown();
        checkPendingLoreProposals(campaignId);
        const sessionModal = document.getElementById("session-editor-modal");
        if (sessionModal && sessionModal.classList.contains("active")) {
            try { populateSessionEditorDropdown(campaignId); } catch (e) {}
        }

        const sessionLogsList = [...(data.session_logs || [])].sort((a, b) => {
            const numA = parseInt(String(a.session_number || "0").match(/^\d+/)?.[0] || "0", 10);
            const numB = parseInt(String(b.session_number || "0").match(/^\d+/)?.[0] || "0", 10);
            if (numB !== numA) return numB - numA;
            return String(b.session_number || "").localeCompare(String(a.session_number || ""));
        });

        const renderRecapsFeed = (targetEl, emptyText) => {
            if (!targetEl) return;
            targetEl.innerHTML = "";
            if (sessionLogsList.length === 0) {
                targetEl.innerHTML = `<p class='panel-subtitle'>${emptyText}</p>`;
                return;
            }
            const recentSessions = sessionLogsList.slice(0, 5);
            const olderSessions = sessionLogsList.slice(5);
            recentSessions.forEach(s => {
                targetEl.appendChild(buildInlineSessionRecapCard(s));
            });
            if (olderSessions.length > 0) {
                const { details, body } = createCollapsibleMemoryDrawer(
                    "Older Session Recaps (Layer 3 Archive)",
                    "🗄️",
                    olderSessions.length,
                    "archived"
                );
                olderSessions.forEach(s => {
                    body.appendChild(buildInlineSessionRecapCard(s));
                });
                targetEl.appendChild(details);
            }
        };

        if (savedRecapsCount) {
            savedRecapsCount.textContent = String(sessionLogsList.length);
        }
        const recapsCountBadge = document.getElementById("memory-recaps-count-badge");
        if (recapsCountBadge) {
            recapsCountBadge.textContent = `${sessionLogsList.length} Recap${sessionLogsList.length === 1 ? "" : "s"}`;
        }
        const recapsSec = document.querySelector('.memory-section-card[data-section="recaps"]');
        const recapsToggleBtn = document.getElementById("memory-recaps-toggle-btn");
        if (recapsToggleBtn && recapsSec) {
            const isCollapsed = recapsSec.classList.contains("collapsed");
            recapsToggleBtn.textContent = isCollapsed 
                ? `▶ Expand Recaps (${sessionLogsList.length})` 
                : "▼ Collapse Recaps";
        }
        renderRecapsFeed(savedRecapsList, "No session recaps recorded yet.");
        renderRecapsFeed(recapsContainer, "No session recaps recorded yet. Generate a recap in the Loremaster workspace.");

        const sortMemoryRecords = (list) => {
            return [...(list || [])].sort((a, b) => {
                const aMajor = a.is_major ? 1 : 0;
                const bMajor = b.is_major ? 1 : 0;
                if (bMajor !== aMajor) return bMajor - aMajor;
                const aTime = a.created_at ? new Date(a.created_at).getTime() : 0;
                const bTime = b.created_at ? new Date(b.created_at).getTime() : 0;
                return bTime - aTime;
            });
        };

        const allMajorNodes = data.major_info_nodes || [];
        const docList = allMajorNodes.filter(m => m.category === "Campaign Document").sort((a, b) => {
            const aTime = a.created_at ? new Date(a.created_at).getTime() : 0;
            const bTime = b.created_at ? new Date(b.created_at).getTime() : 0;
            return bTime - aTime;
        });
        const majorInfoList = allMajorNodes.filter(m => m.category !== "Campaign Document").sort((a, b) => {
            const aTime = a.created_at ? new Date(a.created_at).getTime() : 0;
            const bTime = b.created_at ? new Date(b.created_at).getTime() : 0;
            return bTime - aTime;
        });

        // 0a. Render Stored Campaign Documents & World Dossiers
        if (docsContainer) {
            docsContainer.innerHTML = "";
            if (docList.length === 0) {
                docsContainer.innerHTML = "<p class='panel-subtitle'>No campaign source documents or dossiers stored yet. Click + Add Campaign Document above or upload files in the Campaign Wizard.</p>";
            } else {
                docList.forEach(doc => {
                    const card = document.createElement("div");
                    card.className = "memory-card";
                    const words = (doc.content || "").split(/\s+/).filter(Boolean).length;
                    const preview = (doc.content || "").slice(0, 260) + ((doc.content || "").length > 260 ? "..." : "");
                    card.innerHTML = `
                        <div class="memory-card-header">
                            <div class="memory-card-title-wrap">
                                <h4>
                                    <span style="color: var(--accent-gold); font-size: 1.1rem; margin-right: 4px;">📚</span>
                                    ${escapeHtml(doc.title)}
                                    <span class="badge" style="background: rgba(56,189,248,0.15); border: 1px solid #38bdf8; color: #38bdf8; font-size: 0.65rem;">Source Document</span>
                                    <span style="font-size: 0.7rem; color: var(--color-text-muted); font-family: monospace;">(${words} words)</span>
                                </h4>
                            </div>
                            <div class="memory-card-actions" style="display: flex; gap: 6px; align-items: center;">
                                <button class="scan-doc-memories-btn bestiary-btn" style="font-size: 0.68rem; padding: 2px 8px; border-color: var(--accent-gold); color: var(--accent-gold); background: rgba(212,175,55,0.1);" title="Scan this document to extract NPCs, locations, and lore memories">✨ Scan &amp; Extract Memories</button>
                                <button class="edit-doc-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                                <button class="discuss-doc-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this document with the Loremaster">💬 Discuss</button>
                                <button class="delete-doc-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; color: #f87171;" title="Delete this document">&times;</button>
                            </div>
                        </div>
                        <p style="white-space: pre-wrap; font-size: 0.78rem; color: var(--color-text-muted); line-height: 1.4;">${escapeHtml(preview)}</p>
                    `;
                    card.querySelector(".scan-doc-memories-btn").addEventListener("click", (e) => scanDocumentAndReviewMemories(doc.id, doc.title, e.target));
                    card.querySelector(".edit-doc-card-btn").addEventListener("click", () => openMajorInfoEditorModal(doc));
                    card.querySelector(".discuss-doc-btn").addEventListener("click", () => openDiscussWithLoremaster("Campaign Lore Document", { name: doc.title, status: "Campaign Document", hidden_secrets: doc.content }));
                    card.querySelector(".delete-doc-btn").addEventListener("click", async () => {
                        if (confirm(`Are you sure you want to delete campaign document '${doc.title}'?`)) {
                            try {
                                await fetch(`/api/story/major-info/${doc.id}`, { method: "DELETE" });
                                loadCampaignMemory(currentCampaignId);
                            } catch (err) {
                                alert("Failed to delete document: " + err.message);
                            }
                        }
                    });
                    docsContainer.appendChild(card);
                });
            }
        }

        // 0b. Render Major Campaign Info Nodes
        if (majorInfoContainer) {
            majorInfoContainer.innerHTML = "";
            if (majorInfoList.length === 0) {
                majorInfoContainer.innerHTML = "<p class='panel-subtitle'>No major campaign information nodes registered yet. Click + Add Major Info Node above.</p>";
            } else {
                majorInfoList.forEach(mi => {
                    const card = document.createElement("div");
                    card.className = "memory-card";
                    card.innerHTML = `
                        <div class="memory-card-header">
                            <div class="memory-card-title-wrap">
                                <h4><span style="color: var(--accent-gold); font-size: 1.1rem; margin-right: 4px;" title="Major Campaign Information is permanently kept in the AI's core memory.">&#9733;</span> ${escapeHtml(mi.title)} <span class="badge badge-rules" style="color: var(--accent-gold); border-color: var(--accent-gold);">${escapeHtml(mi.category || 'Setting')}</span></h4>
                            </div>
                            <div class="memory-card-actions">
                                <button class="edit-major-info-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                                <button class="discuss-major-info-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this record with the Loremaster">💬 Discuss</button>
                            </div>
                        </div>
                        <p style="white-space: pre-wrap;">${escapeHtml(mi.content || '')}</p>
                    `;
                    card.querySelector(".edit-major-info-card-btn").addEventListener("click", () => openMajorInfoEditorModal(mi));
                    card.querySelector(".discuss-major-info-btn").addEventListener("click", () => openDiscussWithLoremaster("Major Story Info", { name: mi.title, status: mi.category, hidden_secrets: mi.content }));
                    majorInfoContainer.appendChild(card);
                });
            }
        }

        // A. Render Locations & Story Nodes (excluding Party Assets) with Archive Drawer
        const allStoryNodes = data.story_nodes || [];
        const locNodes = sortMemoryRecords(allStoryNodes.filter(sn => sn.region !== "Party Assets"));
        const assetNodes = sortMemoryRecords(allStoryNodes.filter(sn => sn.region === "Party Assets"));

        const buildLocationCard = (sn) => {
            const card = document.createElement("div");
            card.className = "memory-card";
            const threats = (sn.active_threats || []).map(t => typeof t === 'object' ? t.threat : t).join(", ");
            card.innerHTML = `
                <div class="memory-card-header">
                    <div class="memory-card-title-wrap">
                        <h4>
                          <span class="major-toggle-star" data-id="${sn.id}" data-type="story/nodes" data-val="${sn.is_major}" style="cursor: pointer; color: ${sn.is_major ? 'var(--accent-gold)' : 'var(--color-text-muted)'}; font-size: 1.1rem; margin-right: 4px;" title="Toggle Major Story Element. Starred items are permanently kept in the AI's core memory.">${sn.is_major ? '&#9733;' : '&#9734;'}</span>
                          ${escapeHtml(sn.name)} <span class="badge badge-rules">${escapeHtml(sn.status || 'Active')}</span>
                        </h4>
                    </div>
                    <div class="memory-card-actions">
                        <button class="edit-story-node-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                        <button class="discuss-story-node-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this record with the Loremaster">💬 Discuss</button>
                    </div>
                </div>
                <p><strong>Region</strong>: ${escapeHtml(sn.region || 'Unknown')}</p>
                <p style="white-space: pre-wrap;"><strong>Description/Overhead Blurb</strong>: ${escapeHtml(sn.description || 'No description recorded.')}</p>
                <span class="memory-card-meta">Threats: ${escapeHtml(threats || 'None')}</span>
            `;
            card.querySelector(".edit-story-node-card-btn").addEventListener("click", () => openStoryNodeEditorModal(sn));
            card.querySelector(".discuss-story-node-btn").addEventListener("click", () => openDiscussWithLoremaster("Location/Story Node", sn));
            return card;
        };

        // Handle World Map Cartography Star Badge in Locations Header & Top Summary Card
        const mapStarBadge = document.getElementById("locations-map-star-badge");
        let rawMapData = data.campaign?.extracted_map_data || window.currentCampaignData?.campaign?.extracted_map_data;
        if (!rawMapData) {
            const selectEl = document.getElementById("campaign-select");
            const opt = selectEl?.options[selectEl.selectedIndex];
            const optMap = opt?.getAttribute("data-extracted-map");
            if (optMap) {
                try { rawMapData = JSON.parse(optMap); } catch (e) {}
            }
        }
        let parsedMapData = rawMapData;
        if (typeof parsedMapData === "string") {
            try { parsedMapData = JSON.parse(parsedMapData); } catch (e) {}
        }

        const hasMapLabels = parsedMapData && typeof parsedMapData === "object" && Object.keys(parsedMapData).length > 0 &&
            (parsedMapData.cities_and_settlements?.length || parsedMapData.regions_and_territories?.length || parsedMapData.landmarks_and_poi?.length || parsedMapData.geographical_features?.length || parsedMapData.map_notes);

        if (mapStarBadge) {
            if (hasMapLabels) {
                mapStarBadge.style.display = "inline-flex";
                const cCount = parsedMapData.cities_and_settlements?.length || 0;
                const rCount = parsedMapData.regions_and_territories?.length || 0;
                const pCount = parsedMapData.landmarks_and_poi?.length || 0;
                mapStarBadge.title = `★ Tier 1 Core Memory: All ${cCount} settlements, ${rCount} regions, and ${pCount} landmarks from your World Map are active in Core Memory across chat and session recaps.`;
                mapStarBadge.textContent = cCount > 0 ? `★ World Map Cartography Active (${cCount} Settlements)` : "★ World Map Cartography Active";
            } else {
                mapStarBadge.style.display = "none";
            }
        }

        nodesContainer.innerHTML = "";

        // Prepend World Map Cartography Core Memory banner card if map data exists
        if (hasMapLabels) {
            const banner = document.createElement("div");
            banner.className = "memory-card cartography-card";
            banner.style.cssText = "border-color: rgba(212, 175, 55, 0.4); background: rgba(212, 175, 55, 0.05); margin-bottom: 8px;";
            const settlementsList = (parsedMapData.cities_and_settlements || []).join(", ");
            const regionsList = (parsedMapData.regions_and_territories || []).join(", ");
            const landmarksList = (parsedMapData.landmarks_and_poi || []).join(", ");
            const geoList = (parsedMapData.geographical_features || []).join(", ");
            banner.innerHTML = `
                <div class="memory-card-header">
                    <div class="memory-card-title-wrap">
                        <h4>
                            <span style="color: var(--accent-gold); font-size: 1.1rem; margin-right: 4px;" title="Tier 1 Core Memory: Grounded in permanent context across chat, Faster-Whisper audio transcription, and session recaps.">★</span>
                            World Map Cartography &amp; Settlements
                            <span class="badge" style="background: rgba(212, 175, 55, 0.2); border: 1px solid var(--accent-gold); color: var(--accent-gold); font-size: 0.65rem;">Tier 1 Core Memory</span>
                        </h4>
                    </div>
                    <div class="memory-card-actions">
                        <button type="button" class="bestiary-btn view-map-settings-btn" style="font-size: 0.65rem; padding: 2px 8px; color: var(--accent-gold); border-color: rgba(212, 175, 55, 0.4); cursor: pointer;" title="View and edit map labels in Campaign Settings">🗺️ View Map</button>
                    </div>
                </div>
                ${parsedMapData.map_notes ? `<p style="margin: 4px 0; font-size: 0.74rem; color: var(--color-text);"><em>${escapeHtml(parsedMapData.map_notes)}</em></p>` : ''}
                ${settlementsList ? `<p style="margin: 3px 0; font-size: 0.72rem;"><strong>Settlements (${parsedMapData.cities_and_settlements.length})</strong>: ${escapeHtml(settlementsList)}</p>` : ''}
                ${regionsList ? `<p style="margin: 3px 0; font-size: 0.72rem;"><strong>Regions (${parsedMapData.regions_and_territories.length})</strong>: ${escapeHtml(regionsList)}</p>` : ''}
                ${landmarksList ? `<p style="margin: 3px 0; font-size: 0.72rem;"><strong>Landmarks &amp; POIs (${parsedMapData.landmarks_and_poi.length})</strong>: ${escapeHtml(landmarksList)}</p>` : ''}
                ${geoList ? `<p style="margin: 3px 0; font-size: 0.72rem;"><strong>Geographical Features</strong>: ${escapeHtml(geoList)}</p>` : ''}
            `;
            banner.querySelector(".view-map-settings-btn")?.addEventListener("click", () => {
                const settingsTabBtn = document.querySelector('.tab-btn[data-tab="settings"]');
                if (settingsTabBtn) settingsTabBtn.click();
                const mapSection = document.getElementById("world-map-preview-container");
                if (mapSection) mapSection.scrollIntoView({ behavior: 'smooth' });
            });
            nodesContainer.appendChild(banner);
        }

        if (locNodes.length === 0) {
            if (!hasMapLabels) {
                nodesContainer.innerHTML = "<p class='panel-subtitle'>No locations are registered in memory yet. Click + Add Location / Node above.</p>";
            }
        } else {
            const activeLocs = locNodes.filter(sn => sn.is_major || !isClosedRecordStatus(sn.status));
            const archivedLocs = locNodes.filter(sn => !sn.is_major && isClosedRecordStatus(sn.status));

            activeLocs.forEach(sn => nodesContainer.appendChild(buildLocationCard(sn)));

            if (archivedLocs.length > 0) {
                const { details, body } = createCollapsibleMemoryDrawer(
                    "Resolved & Archived Locations (Layer 3 Archive)",
                    "🗄️",
                    archivedLocs.length,
                    "archived"
                );
                archivedLocs.forEach(sn => body.appendChild(buildLocationCard(sn)));
                nodesContainer.appendChild(details);
            }
        }

        // A2. Render Party Assets & Notable Loot with Archive Drawer
        const assetsContainer = document.getElementById("memory-assets-container");
        if (assetsContainer) {
            assetsContainer.innerHTML = "";
            if (assetNodes.length === 0) {
                assetsContainer.innerHTML = "<p class='panel-subtitle'>No party assets or loot recorded yet. Click 📦 Shared Stash or + Add Party Asset above.</p>";
            } else {
                const buildAssetCard = (an) => {
                    const card = document.createElement("div");
                    card.className = "memory-card";
                    const isStash = (an.name || "").toLowerCase().includes("stash") || (an.name || "").toLowerCase().includes("munitions");
                    const icon = isStash ? "📦" : "💎";
                    const threats = (an.active_threats || []).map(t => typeof t === 'object' ? t.threat : t).join(", ");

                    card.innerHTML = `
                        <div class="memory-card-header">
                            <div class="memory-card-title-wrap">
                                <h4>
                                  <span class="major-toggle-star" data-id="${an.id}" data-type="story/nodes" data-val="${an.is_major}" style="cursor: pointer; color: ${an.is_major ? 'var(--accent-gold)' : 'var(--color-text-muted)'}; font-size: 1.1rem; margin-right: 4px;" title="Toggle Major Story Element. Starred items are permanently kept in the AI's core memory.">${an.is_major ? '&#9733;' : '&#9734;'}</span>
                                  ${icon} ${escapeHtml(an.name)} <span class="badge badge-rules">${escapeHtml(an.status || 'In Possession')}</span>
                                </h4>
                            </div>
                            <div class="memory-card-actions">
                                <button class="edit-story-node-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                                <button class="discuss-story-node-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this asset with the Loremaster">💬 Discuss</button>
                            </div>
                        </div>
                        <p style="white-space: pre-wrap;"><strong>Details/Manifest</strong>: ${escapeHtml(an.description || 'No asset details recorded.')}</p>
                        ${threats ? `<span class="memory-card-meta">Notes / Properties: ${escapeHtml(threats)}</span>` : ''}
                    `;
                    card.querySelector(".edit-story-node-card-btn").addEventListener("click", () => openStoryNodeEditorModal(an));
                    card.querySelector(".discuss-story-node-btn").addEventListener("click", () => openDiscussWithLoremaster("Party Asset / Loot", an));
                    return card;
                };

                const activeAssets = assetNodes.filter(an => an.is_major || !isClosedRecordStatus(an.status));
                const archivedAssets = assetNodes.filter(an => !an.is_major && isClosedRecordStatus(an.status));

                activeAssets.forEach(an => assetsContainer.appendChild(buildAssetCard(an)));

                if (archivedAssets.length > 0) {
                    const { details, body } = createCollapsibleMemoryDrawer(
                        "Expended, Sold & Archived Assets",
                        "🗄️",
                        archivedAssets.length,
                        "archived"
                    );
                    archivedAssets.forEach(an => body.appendChild(buildAssetCard(an)));
                    assetsContainer.appendChild(details);
                }
            }
        }


        // B. Render Party Characters
        playersContainer.innerHTML = "";
        if (data.players.length === 0) {
            playersContainer.innerHTML = "<p class='panel-subtitle'>No characters are registered in memory yet.</p>";
        } else {
            data.players.forEach(p => {
                const card = document.createElement("div");
                card.className = "memory-card";
                
                const invItems = (p.inventory || []).map(item => typeof item === 'object' ? (item.item || item.name || `Status: ${item.active_state}`) : String(item)).join(", ");
                const raceStr = p.race ? ` (${p.race})` : '';
                const subStr = p.subclasses ? `<p><strong>Subclass(es)</strong>: ${p.subclasses}</p>` : '';
                const discordStr = p.discord_handle ? `<span class="badge badge-rules" style="font-size: 0.6rem; background: var(--bg-darker); border: 1px solid var(--accent-gold); color: var(--accent-gold); font-family: sans-serif;">Player: ${p.discord_handle}</span>` : '';

                card.innerHTML = `
                    <div class="memory-card-header">
                        <div class="memory-card-title-wrap">
                            <h4><span style="color: var(--accent-gold); font-size: 1.1rem; margin-right: 4px;" title="Player Characters are permanently kept in the AI's core memory.">&#9733;</span> ${escapeHtml(p.character_name)}${raceStr} <span class="badge badge-level" style="font-size: 0.6rem;">${p.class_level}</span> ${discordStr}</h4>
                        </div>
                        <div class="memory-card-actions">
                            <button class="edit-player-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                            <button class="discuss-player-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this character with the Loremaster">💬 Discuss</button>
                        </div>
                    </div>
                    ${subStr}
                    <p><strong>Vault</strong>: ${p.gold || 0} gp</p>
                    <p><strong>Inventory/Active Effects</strong>: ${invItems || 'Empty'}</p>
                `;

                card.querySelector(".edit-player-card-btn").addEventListener("click", () => openPlayerEditorModal(p));
                card.querySelector(".discuss-player-btn").addEventListener("click", () => openDiscussWithLoremaster("Player Character", p));
                playersContainer.appendChild(card);
            });
        }

        // C. Render Party Companions & Pets
        const companionsContainer = document.getElementById("memory-companions-container");
        if (companionsContainer) {
            companionsContainer.innerHTML = "";
            const companionsList = sortMemoryRecords(data.companions || []);
            if (companionsList.length === 0) {
                companionsContainer.innerHTML = "<p class='panel-subtitle'>No party companions or pets registered in memory yet.</p>";
            } else {
                companionsList.forEach(c => {
                    const card = document.createElement("div");
                    card.className = "memory-card";
                    card.innerHTML = `
                        <div class="memory-card-header">
                            <div class="memory-card-title-wrap">
                                <h4 style="margin: 0; color: var(--accent-gold);">
                                  <span class="major-toggle-star" data-id="${c.id}" data-type="mechanics/companions" data-val="${c.is_major}" style="cursor: pointer; color: ${c.is_major ? 'var(--accent-gold)' : 'var(--color-text-muted)'}; font-size: 1.1rem; margin-right: 4px;" title="Toggle Major Story Element. Starred items are permanently kept in the AI's core memory.">${c.is_major ? '&#9733;' : '&#9734;'}</span>
                                  ${escapeHtml(c.name)}
                                </h4>
                            </div>
                            <div class="memory-card-actions">
                                <button class="edit-companion-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                                <button class="discuss-companion-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this companion with the Loremaster">💬 Discuss</button>
                            </div>
                        </div>
                        <div style="font-size: 0.78rem; background: var(--bg-darker); padding: 6px 8px; border-radius: 4px; border: 1px solid var(--border-color); font-family: monospace; white-space: pre-wrap; max-height: 120px; overflow-y: auto; color: var(--color-text-muted);">${c.stat_sheet || 'No stat sheet recorded.'}</div>
                    `;

                    card.querySelector(".edit-companion-card-btn").addEventListener("click", () => openCompanionEditorModal(c));
                    card.querySelector(".discuss-companion-btn").addEventListener("click", () => openDiscussWithLoremaster("Party Companion", c));
                    companionsContainer.appendChild(card);
                });
            }
        }

        // C2. Render NPCs & Bestiary (Partitioned into Active Story Memory, Prepped Bestiary Workbench, and Resolved Archive)
        entitiesContainer.innerHTML = "";
        const entitiesList = sortMemoryRecords(data.entities || []);
        if (entitiesList.length === 0) {
            entitiesContainer.innerHTML = "<p class='panel-subtitle'>No NPCs or creatures are registered in memory yet.</p>";
        } else {
            const buildEntityMemoryCard = (e, lifecycle) => {
                const card = document.createElement("div");
                card.className = "memory-card";
                const isNpc = isNpcEntityRecord(e);
                const eType = isNpc ? "npc" : "monster";
                card.setAttribute("data-entity-type", eType);
                card.setAttribute("data-lifecycle", lifecycle);
                
                let detailsStr = "";
                if (e.stat_block) {
                    const sb = e.stat_block;
                    if (sb.adjusted_hp) {
                        detailsStr = `HP: ${sb.adjusted_hp} | AC: ${sb.adjusted_ac} | Atk: ${sb.adjusted_attack} | DPR: ${sb.adjusted_dpr}`;
                    } else if (sb.hp_avg) {
                        detailsStr = `HP: ${sb.hp_avg} (${sb.hp_range}) | AC: ${sb.ac} | Atk: ${sb.attack_bonus}`;
                    } else if (sb.location) {
                        detailsStr = `Location: ${sb.location} | Role: ${sb.role || 'NPC'}`;
                    }
                }
                
                const typeBadgeHtml = isNpc
                    ? `<span class="badge" style="font-size: 0.58rem; background: rgba(88, 166, 255, 0.12); border: 1px solid rgba(88, 166, 255, 0.4); color: #58a6ff;">👤 NPC</span>`
                    : `<span class="badge" style="font-size: 0.58rem; background: rgba(248, 113, 113, 0.12); border: 1px solid rgba(248, 113, 113, 0.4); color: #f87171;">👹 Monster (CR ${(e.stat_block && e.stat_block.cr) || '1'})</span>`;

                let statusBadgeStyle = "font-size: 0.6rem;";
                if (lifecycle === "prepped") {
                    statusBadgeStyle = "font-size: 0.6rem; background: rgba(212, 175, 55, 0.15); border-color: var(--accent-gold); color: var(--accent-gold);";
                } else if (lifecycle === "archived") {
                    statusBadgeStyle = "font-size: 0.6rem; background: rgba(255, 255, 255, 0.05); border-color: var(--border-color); color: var(--color-text-muted);";
                }

                let quickActionBtnHtml = "";
                if (lifecycle === "prepped") {
                    quickActionBtnHtml = `<button class="promote-prepped-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; border-color: var(--accent-green); color: var(--accent-green);" title="Promote from Prepped Workbench into Active Story Memory">⚔️ Mark Encountered</button>`;
                } else if (lifecycle === "active" && !e.is_major) {
                    quickActionBtnHtml = `<button class="quick-archive-entity-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; color: var(--color-text-muted);" title="Move to Resolved/Dead Archive">🗄️ Archive</button>`;
                }

                const descHtml = e.description ? `<p style="margin: 4px 0 6px 0; font-size: 0.8rem; color: var(--color-text);"><strong style="color: var(--color-text-muted);">Appearance:</strong> ${escapeHtml(e.description)}</p>` : '';
                const statSummaryHtml = detailsStr ? `<p><strong>Database Stat Summary</strong>: ${detailsStr}</p>` : '';
                const secretsHtml = e.hidden_secrets ? `<span class="memory-card-meta" style="color: var(--accent-gold); white-space: pre-wrap;">Secrets/History:\n${escapeHtml(e.hidden_secrets)}</span>` : '';

                card.innerHTML = `
                    <div class="memory-card-header">
                        <div class="memory-card-title-wrap">
                            <h4 style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                              <span class="major-toggle-star" data-id="${e.id}" data-type="mechanics/monsters" data-val="${e.is_major}" style="cursor: pointer; color: ${e.is_major ? 'var(--accent-gold)' : 'var(--color-text-muted)'}; font-size: 1.1rem;" title="Toggle Major Story Element. Starred items are permanently kept in the AI's core memory.">${e.is_major ? '&#9733;' : '&#9734;'}</span>
                              <span>${escapeHtml(e.name)}</span>
                              ${typeBadgeHtml}
                              <span class="badge badge-rules" style="${statusBadgeStyle}">${escapeHtml(e.status || 'Active')}</span>
                            </h4>
                        </div>
                        <div class="memory-card-actions">
                            ${quickActionBtnHtml}
                            <button class="edit-entity-card-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px;">Edit</button>
                            <button class="discuss-entity-btn bestiary-btn" style="font-size: 0.65rem; padding: 2px 6px; background-color: var(--bg-darker); border-color: var(--border-color);" title="Discuss this record with the Loremaster">💬 Discuss</button>
                        </div>
                    </div>
                    ${descHtml}
                    ${statSummaryHtml}
                    ${secretsHtml}
                `;
                card.querySelector(".edit-entity-card-btn").addEventListener("click", () => openMonsterEditorModal(e));
                card.querySelector(".discuss-entity-btn").addEventListener("click", () => openDiscussWithLoremaster("NPC / Bestiary Record", e));
                const promoteBtn = card.querySelector(".promote-prepped-btn");
                if (promoteBtn) {
                    promoteBtn.addEventListener("click", () => quickUpdateEntityStatus(e.id, isNpc ? "Active" : "Alive, Hostile"));
                }
                const archiveBtn = card.querySelector(".quick-archive-entity-btn");
                if (archiveBtn) {
                    archiveBtn.addEventListener("click", () => quickUpdateEntityStatus(e.id, isNpc ? "Resolved" : "Dead"));
                }
                return card;
            };

            const activeEntities = [];
            const preppedEntities = [];
            const archivedEntities = [];

            entitiesList.forEach(e => {
                if (e.is_major) {
                    activeEntities.push(e);
                } else if (isPreppedRecordStatus(e.status)) {
                    preppedEntities.push(e);
                } else if (isClosedRecordStatus(e.status)) {
                    archivedEntities.push(e);
                } else {
                    activeEntities.push(e);
                }
            });

            activeEntities.forEach(e => entitiesContainer.appendChild(buildEntityMemoryCard(e, "active")));

            if (preppedEntities.length > 0) {
                const { details, body } = createCollapsibleMemoryDrawer(
                    "Prepped Bestiary Workbench (Forged / Unplayed Creatures — Hidden from Loremaster until encountered)",
                    "🛠️",
                    preppedEntities.length,
                    "prepped",
                    "var(--accent-gold)"
                );
                preppedEntities.forEach(e => body.appendChild(buildEntityMemoryCard(e, "prepped")));
                entitiesContainer.appendChild(details);
            }

            if (archivedEntities.length > 0) {
                const { details, body } = createCollapsibleMemoryDrawer(
                    "Resolved & Dispatched Archive (Dead, Defeated & Completed — Layer 3 Searchable)",
                    "🗄️",
                    archivedEntities.length,
                    "archived",
                    "var(--color-text-muted)"
                );
                archivedEntities.forEach(e => body.appendChild(buildEntityMemoryCard(e, "archived")));
                entitiesContainer.appendChild(details);
            }
        }

        // D. Populate active Forge workspace state if present
        if (data.campaign && data.campaign.forge_state) {
            try {
                const fs = JSON.parse(data.campaign.forge_state);
                if (fs) {
                    const nameInput = document.getElementById("monster-name");
                    const crInput = document.getElementById("monster-cr");
                    const descInput = document.getElementById("monster-description");
                    const outputBox = document.getElementById("vtt-markdown-output");
                    
                    if (nameInput && document.activeElement !== nameInput) {
                        nameInput.value = fs.name || "";
                    }
                    if (crInput && document.activeElement !== crInput) {
                        crInput.value = fs.cr || "1/4";
                    }
                    if (descInput && document.activeElement !== descInput) {
                        descInput.value = fs.description || "";
                    }
                    if (outputBox) {
                        outputBox.textContent = fs.vtt_markdown || "";
                    }
                }
            } catch (e) {
                console.error("Error parsing forge_state in GUI:", e);
            }
        }

        // E. Update category badge counts on filter pills
        const docCount = docList.length;
        const majorCount = majorInfoList.length;
        const recapCount = sessionLogsList.length;
        const locCount = locNodes.length;
        const assetCount = assetNodes.length;
        const playerCount = (data.players || []).length;
        const compCount = (data.companions || []).length;
        const entCount = (data.entities || []).length;
        const totalCount = docCount + majorCount + recapCount + locCount + assetCount + playerCount + compCount + entCount;

        const cAll = document.getElementById("count-all");
        const cMajor = document.getElementById("count-major");
        const cLoc = document.getElementById("count-locations");
        const cAssets = document.getElementById("count-assets");
        const cPlayers = document.getElementById("count-players");
        const cComp = document.getElementById("count-companions");
        const cNpcs = document.getElementById("count-npcs");
        const cRecaps = document.getElementById("count-recaps");
        const cDocs = document.getElementById("count-documents");

        if (cAll) cAll.textContent = totalCount;
        if (cMajor) cMajor.textContent = majorCount;
        if (cLoc) cLoc.textContent = locCount;
        if (cAssets) cAssets.textContent = assetCount;
        if (cPlayers) cPlayers.textContent = playerCount;
        if (cComp) cComp.textContent = compCount;
        if (cNpcs) cNpcs.textContent = entCount;
        if (cRecaps) cRecaps.textContent = recapCount;
        if (cDocs) cDocs.textContent = docCount;

        // F. Re-apply active category filter and search query
        const activePill = document.querySelector(".memory-cat-pill.active");
        filterMemoryDashboard(activePill ? activePill.getAttribute("data-cat") : "all");

    } catch (err) {
        console.error("Error loading campaign memory dashboard:", err);
    }
}

// === SETTINGS & API KEY CONFIGURATION ===
async function checkApiKeyStatus() {
    if (!currentCampaignId) return;
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/settings/status`);
        const data = await res.json();
        const badge = document.getElementById("api-status-badge");
        const input = document.getElementById("api-key-input");
        const vaultSelect = document.getElementById("campaign-vault-key-select");
        const clearBtn = document.getElementById("clear-api-key-btn");
        const deleteVaultBtn = document.getElementById("delete-vault-key-btn");

        if (badge) {
            if (data.api_key_configured) {
                const labelText = data.active_label || "Active";
                const hintText = data.active_hint ? ` (${data.active_hint})` : "";
                badge.textContent = `Online · ${labelText}${hintText}`;
                badge.style.backgroundColor = "var(--accent-green-glow)";
                badge.style.borderColor = "var(--accent-green)";
                badge.style.color = "var(--accent-green)";
                if (input) {
                    input.placeholder = "Paste new key to save & switch...";
                    input.value = "";
                }
            } else {
                badge.textContent = "Offline · No Key Selected";
                badge.style.backgroundColor = "var(--accent-red-glow)";
                badge.style.borderColor = "var(--accent-red)";
                badge.style.color = "var(--accent-red)";
                if (input) {
                    input.placeholder = "Paste new GEMINI_API_KEY...";
                }
            }
        }

        if (vaultSelect) {
            const profiles = Array.isArray(data.vault_profiles) ? data.vault_profiles : [];
            vaultSelect.innerHTML = `<option value="">-- Offline (No Key Selected) --</option>`;
            if (data.mode === "legacy" && data.api_key_configured) {
                const legOpt = document.createElement("option");
                legOpt.value = "__legacy__";
                legOpt.textContent = `🔑 Campaign Key (${data.active_hint || "..."})`;
                vaultSelect.appendChild(legOpt);
            }
            profiles.forEach(p => {
                const opt = document.createElement("option");
                opt.value = `vault:${p.id}`;
                opt.textContent = `🔑 ${p.label || "Gemini Key"} (${p.hint || "..."})`;
                vaultSelect.appendChild(opt);
            });
            if (data.mode === "vault" && data.active_profile_id) {
                vaultSelect.value = `vault:${data.active_profile_id}`;
            } else if (data.mode === "legacy" && data.api_key_configured) {
                vaultSelect.value = "__legacy__";
            } else {
                vaultSelect.value = "";
            }
        }

        if (clearBtn) {
            clearBtn.style.display = data.api_key_configured ? "inline-block" : "none";
        }
        if (deleteVaultBtn && vaultSelect) {
            deleteVaultBtn.style.display = vaultSelect.value.startsWith("vault:") ? "inline-block" : "none";
        }

        await checkSystemSecurityStatus();
    } catch (err) {
        console.error("Error checking API key status:", err);
    }
}

async function checkSystemSecurityStatus() {
    try {
        const res = await fetch("/api/system/security-status");
        if (!res.ok) return;
        const data = await res.json();
        const badge = document.getElementById("keychain-security-badge");
        const banner = document.getElementById("keychain-warning-banner");
        if (badge) {
            if (data.keychain_available) {
                badge.textContent = `🔒 OS Keyring Active (${data.backend_name || 'Windows Credential Manager'})`;
                badge.style.background = "rgba(46, 160, 67, 0.15)";
                badge.style.borderColor = "var(--accent-green)";
                badge.style.color = "var(--accent-green)";
                if (banner) banner.style.display = "none";
            } else {
                badge.textContent = "⚠️ Plaintext Fallback Mode";
                badge.style.background = "rgba(212, 175, 55, 0.15)";
                badge.style.borderColor = "var(--accent-gold)";
                badge.style.color = "var(--accent-gold)";
                if (banner) {
                    banner.style.display = "block";
                    banner.textContent = data.warning || "OS Keyring unavailable. Secrets are stored unencrypted in local environment files.";
                }
            }
        }
    } catch (e) {
        console.error("Error checking system security status:", e);
    }
}


async function handleSaveApiKey() {
    if (!currentCampaignId) return;
    const input = document.getElementById("api-key-input");
    const labelInput = document.getElementById("api-key-label-input");
    const key = input ? input.value.trim() : "";
    const label = labelInput ? labelInput.value.trim() : "";
    if (!key) return alert("Please enter a Gemini API Key.");

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/settings/api_key`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ api_key: key, label: label || null })
        });

        if (res.ok) {
            if (input) input.value = "";
            if (labelInput) labelInput.value = "";
            await checkApiKeyStatus();
        } else {
            const err = await res.json();
            alert(err.detail || "Failed to save API key.");
        }
    } catch (err) {
        console.error("Error saving API key:", err);
    }
}

async function handleSelectVaultKey() {
    if (!currentCampaignId) return;
    const vaultSelect = document.getElementById("campaign-vault-key-select");
    if (!vaultSelect) return;
    const val = vaultSelect.value;
    if (val === "__legacy__") return;

    const payload = val.startsWith("vault:")
        ? { profile_id: val.slice("vault:".length) }
        : { clear: true };

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/settings/api_key`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        if (!res.ok) {
            const err = await res.json();
            alert(err.detail || "Failed to switch campaign API key.");
        }
        await checkApiKeyStatus();
    } catch (err) {
        console.error("Error switching vault API key:", err);
    }
}

async function handleClearApiKey() {
    if (!currentCampaignId) return;
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/settings/api_key`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ clear: true })
        });
        if (res.ok) {
            await checkApiKeyStatus();
        } else {
            const err = await res.json();
            alert(err.detail || "Failed to disconnect campaign key.");
        }
    } catch (err) {
        console.error("Error clearing campaign API key:", err);
    }
}

async function handleDeleteVaultKey() {
    const vaultSelect = document.getElementById("campaign-vault-key-select");
    if (!vaultSelect || !vaultSelect.value.startsWith("vault:")) return;
    const profileId = vaultSelect.value.slice("vault:".length);
    const labelText = vaultSelect.options[vaultSelect.selectedIndex]?.textContent || "this key";
    if (!confirm(`Permanently remove ${labelText} from your OS Keyring vault? Any campaigns using it will revert to Offline.`)) {
        return;
    }

    try {
        const res = await fetch(`/api/campaigns/vault/api-keys/${encodeURIComponent(profileId)}`, {
            method: "DELETE"
        });
        if (res.ok) {
            await checkApiKeyStatus();
        } else {
            const err = await res.json();
            alert(err.detail || "Failed to delete vault API key.");
        }
    } catch (err) {
        console.error("Error deleting vault API key:", err);
    }
}

function showShutdownOverlay() {
    let overlay = document.getElementById("server-shutdown-overlay");
    if (!overlay) {
        overlay = document.createElement("div");
        overlay.id = "server-shutdown-overlay";
        overlay.style.cssText = (
            "position: fixed; inset: 0; z-index: 99999; background: rgba(10, 12, 16, 0.96); "
            + "display: flex; align-items: center; justify-content: center; padding: 24px;"
        );
        overlay.innerHTML = `
            <div style="max-width: 440px; width: 100%; background: var(--bg-panel, #161b22); border: 1px solid var(--accent-gold, #d4af37); border-radius: 10px; padding: 28px; text-align: center; box-shadow: 0 20px 50px rgba(0,0,0,0.6);">
                <div style="font-size: 2rem; margin-bottom: 10px;">✅</div>
                <h2 style="font-family: 'Cinzel', serif; color: var(--accent-gold, #d4af37); margin: 0 0 10px 0; font-size: 1.2rem;">Server Shut Down Cleanly</h2>
                <p style="color: var(--color-text, #e6edf3); font-size: 0.9rem; line-height: 1.5; margin: 0;">
                    ✅ TTRPG GM Assistant has shut down cleanly. All campaign saves are persisted on disk — you can close this browser tab.
                </p>
            </div>
        `;
        document.body.appendChild(overlay);
    }
}

async function handleQuitServer(e) {
    if (e && typeof e.preventDefault === "function") {
        e.preventDefault();
    }
    if (!confirm("Shut down TTRPG GM Assistant? All saved campaign changes are already persisted on disk.")) {
        return;
    }
    const btn = document.getElementById("quit-server-btn");
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Shutting down...";
    }
    try {
        const res = await fetch("/api/system/shutdown", { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            throw new Error(data.detail || "Failed to shut down server.");
        }
        showShutdownOverlay();
    } catch (err) {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = "<span>⏻ Quit</span>";
        }
        alert("Could not shut down server: " + err.message);
    }
}

// Markdown formatter utility to parse Markdown-like strings into HTML structures
    function formatMarkdown(text) {
        if (!text) return "";
        
        // Escape HTML to prevent code/XSS injections
        let escaped = text
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");
            
        // Parse image markdown: ![alt](url) -> image rendering div
        escaped = escaped.replace(/!\[(.*?)\]\((.*?)\)/g, (match, alt, url) => {
            const caption = alt ? `<div class="chat-image-caption">${alt}</div>` : "";
            return `<div class="chat-image-attachment"><img src="${url}" alt="${alt}" />${caption}</div>`;
        });
    
        // Parse link markdown: [text](url) -> file attachment card link
        escaped = escaped.replace(/\[(.*?)\]\((.*?)\)/g, (match, linkText, url) => {
            return `<a href="${url}" target="_blank" class="chat-file-attachment">📄 ${linkText}</a>`;
        });

    // Code blocks with copy buttons
    // Matches ```[lang]\n[content]```
    escaped = escaped.replace(/```(?:[a-zA-Z0-9_\-\+]+)?\n([\s\S]*?)\n```/g, (match, codeContent) => {
        const uniqueId = "code-" + Math.random().toString(36).substr(2, 9);
        return `
            <div class="chat-code-block">
                <div class="chat-code-block-header">
                    <span>Code Block</span>
                    <button class="chat-code-block-copy-btn" onclick="copyCodeBlock('${uniqueId}')">Copy</button>
                </div>
                <pre><code id="${uniqueId}">${codeContent}</code></pre>
            </div>
        `;
    });

    // Inline code: `code` -> <code>code</code>
    escaped = escaped.replace(/`([^`\n]+)`/g, "<code>$1</code>");

    // Bold: **text** -> <strong>text</strong>
    escaped = escaped.replace(/\*\*([\s\S]+?)\*\*/g, "<strong>$1</strong>");

    // Italics: *text* -> <em>text</em>
    escaped = escaped.replace(/\*([\s\S]+?)\*/g, "<em>$1</em>");

    // Handle bullet lists: lines starting with "- " or "* "
    const lines = escaped.split("\n");
    let inList = false;
    let formattedLines = [];

    for (let i = 0; i < lines.length; i++) {
        let line = lines[i];
        const listMatch = line.match(/^(\s*)([-*]|\d+\.)\s+(.*)$/);
        
        if (listMatch) {
            if (!inList) {
                formattedLines.push("<ul>");
                inList = true;
            }
            formattedLines.push(`<li>${listMatch[3]}</li>`);
        } else {
            if (inList) {
                formattedLines.push("</ul>");
                inList = false;
            }
            formattedLines.push(line);
        }
    }
    if (inList) {
        formattedLines.push("</ul>");
    }

    let finalHtml = formattedLines.join("\n");
    
    // Paragraph splitting for single newlines outside of code blocks/uls
    const paragraphs = finalHtml.split(/\n{2,}/);
    finalHtml = paragraphs.map(p => {
        const trimmed = p.trim();
        if (trimmed.startsWith("<div class=\"chat-code-block\"") || trimmed.startsWith("<ul>") || trimmed.startsWith("<li>") || trimmed.endsWith("</div>") || trimmed.endsWith("</ul>")) {
            return p;
        }
        return `<p>${p.replace(/\n/g, "<br>")}</p>`;
    }).join("");

    return finalHtml;
}

// Global copy button handler for code blocks
window.copyCodeBlock = function(id) {
    const codeEl = document.getElementById(id);
    if (!codeEl) return;

    // Extract rendered plain text without any inner HTML tags (e.g. <em>, <strong>, <p>, <br>)
    // Matches the exact text format obtained when manually selecting and copying from the screen
    let textToCopy = "";
    if (typeof codeEl.innerText === "string" && codeEl.innerText.trim().length > 0) {
        textToCopy = codeEl.innerText;
    } else {
        // Defensive fallback for detached, hidden, or non-rendered element states
        const rawContent = codeEl.innerHTML || codeEl.textContent || "";
        const cleanContent = rawContent.replace(/<[^>]+>/g, "");
        const tempTextArea = document.createElement("textarea");
        tempTextArea.innerHTML = cleanContent;
        textToCopy = tempTextArea.value;
    }

    // Normalize line endings to standard Unix line feeds (\n) to prevent double spacing in VTTs
    textToCopy = textToCopy.replace(/\r\n/g, "\n");

    const btn = codeEl.closest('.chat-code-block')?.querySelector('.chat-code-block-copy-btn');
    const isStatBlockCode = /(?:Armor Class|Hit Points|Challenge|\|\s*STR\s*\|)/i.test(textToCopy)
        && hasMarkdownStatBlockFormatting(textToCopy);
    let chatMedia = { tokenUrl: "", portraitUrl: "" };
    if (isStatBlockCode) {
        const titleMatch = textToCopy.match(/^\s*#{1,4}\s+([^\n\r]+)/m);
        if (titleMatch) {
            chatMedia = findBestiaryCloudMediaByName(titleMatch[1]);
        }
    }
    const copyPromise = isStatBlockCode
        ? copyVttStatBlockToClipboard(textToCopy, chatMedia)
        : navigator.clipboard.writeText(textToCopy);

    copyPromise.then(() => {
        if (btn) {
            const origText = btn.textContent;
            btn.textContent = "Copied!";
            btn.style.color = "var(--accent-green)";
            setTimeout(() => {
                btn.textContent = origText;
                btn.style.color = "";
            }, 1500);
        }
    }).catch(err => {
        console.error("Failed to copy text:", err);
        // Fallback copy using execCommand if navigator.clipboard is unavailable
        try {
            const textArea = document.createElement("textarea");
            textArea.value = textToCopy;
            textArea.style.position = "fixed";
            textArea.style.opacity = "0";
            document.body.appendChild(textArea);
            textArea.select();
            document.execCommand("copy");
            document.body.removeChild(textArea);
            if (btn) {
                const origText = btn.textContent;
                btn.textContent = "Copied!";
                btn.style.color = "var(--accent-green)";
                setTimeout(() => {
                    btn.textContent = origText;
                    btn.style.color = "";
                }, 1500);
            }
        } catch (fallbackErr) {
            console.error("Fallback clipboard copy failed:", fallbackErr);
            alert("Failed to copy to clipboard.");
        }
    });
};

// O. Save Campaign Settings Handler
async function handleSaveCampaignSettings() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    
    const nameInput = document.getElementById("edit-campaign-name");
    const rulesetInput = document.getElementById("edit-campaign-ruleset");
    const levelInput = document.getElementById("edit-campaign-level");
    
    const name = nameInput.value.trim();
    const ruleset = rulesetInput.value.trim();
    const level = levelInput.value.trim();
    
    if (!name) return alert("Campaign name cannot be empty.");
    
    const btn = document.getElementById("save-campaign-settings-btn");
    btn.disabled = true;
    btn.textContent = "Saving...";
    
    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                name: name,
                active_ruleset: ruleset,
                party_level: level
            })
        });
        
        if (!res.ok) {
            const err = await res.json();
            alert(err.detail || "Failed to update campaign settings.");
            return;
        }
        
        alert("Campaign settings updated and synced to disk successfully!");
        // Reload campaigns dropdown and select the updated campaign
        await loadCampaigns(currentCampaignId);
    } catch (err) {
        console.error("Error saving campaign settings:", err);
    } finally {
        btn.disabled = false;
        btn.textContent = "Save Settings";
    }
}

// --- Media & File Upload Helper Functions ---

async function uploadChatFile(file, agentName) {
    if (!Array.isArray(pendingAttachments[agentName])) {
        pendingAttachments[agentName] = [];
    }
    
    const attId = "att_" + Date.now() + "_" + Math.random().toString(36).substr(2, 6);
    const isImage = file.type ? file.type.startsWith("image/") : (/\.(png|jpe?g|webp|gif)$/i.test(file.name));
    
    // Add placeholder chip immediately so UI displays thumbnail and sequence
    const placeholder = {
        id: attId,
        filename: file.name || "pasted_image.png",
        local_url: null,
        is_image: isImage,
        is_uploading: true
    };
    pendingAttachments[agentName].push(placeholder);
    renderAttachmentPreview(agentName);
    
    const formData = new FormData();
    formData.append("file", file);
    
    try {
        const res = await fetch("/api/assets/upload", {
            method: "POST",
            body: formData
        });
        
        if (!res.ok) throw new Error("Upload failed");
        const data = await res.json();
        
        placeholder.filename = data.filename;
        placeholder.local_url = data.local_url;
        placeholder.is_uploading = false;
        renderAttachmentPreview(agentName);
    } catch (err) {
        console.error("Upload error:", err);
        pendingAttachments[agentName] = pendingAttachments[agentName].filter(a => a.id !== attId);
        renderAttachmentPreview(agentName);
        alert(`Failed to upload ${file.name || 'image'}: ${err.message || err}`);
    }
}

// --- DND Campaign Visual Asset Pipeline Handlers ---
let selectedOptionUrl = null;
let pristineOptionUrl = null;
let selectedTokenUrl = null;
let lastSavedPortraitUrl = null;
let lastSavedTokenUrl = null;
let cachedVttAssets = [];
let activeEditingVttAssetId = null;

const VTT_ASSET_TYPE_META = {
    map_object: { label: "🪑 Map Object", placeholder: "Describe map prop (e.g. Ornate Mimic Chest, Shattered Obsidian Altar, Dwarven Ballista)..." },
    trap: { label: "🪤 Trap / Hazard", placeholder: "Describe trap/hazard (e.g. Scythe Blade Floor Slot, Arcane Fire Glyph, Acid Pit Grate)..." },
    loot_item: { label: "💎 Loot / Item", placeholder: "Describe loot/item (e.g. Sunblade Hilt, Swirling Crimson Potion, Cursed Signet Ring)..." },
    aoe_marker: { label: "✨ Spell / Marker", placeholder: "Describe spell/marker (e.g. 20ft Web Zone, Spirit Guardians Halo, Eldritch Portal)..." }
};

function setArtStudioSaveDisabled(disabled) {
    const saveBtn = document.getElementById("save-bestiary-assets-btn");
    const pruneBtn = document.getElementById("save-prune-bestiary-assets-btn");
    if (saveBtn) saveBtn.disabled = Boolean(disabled);
    if (pruneBtn) pruneBtn.disabled = Boolean(disabled);
}

function initArtistAssetControls() {
    const modeSelect = document.getElementById("artist-asset-mode");
    if (modeSelect) {
        modeSelect.addEventListener("change", handleAssetModeChange);
    }
    const cropStyleSelect = document.getElementById("artist-vtt-crop-style");
    if (cropStyleSelect) {
        cropStyleSelect.addEventListener("change", () => {
            if (!selectedOptionUrl) return;
            const mode = document.getElementById("artist-asset-mode")?.value || "token";
            if (mode !== "token") {
                const tokenWrapper = document.getElementById("final-token-preview-wrapper");
                if (cropStyleSelect.value === "square_tile") {
                    selectedTokenUrl = selectedOptionUrl;
                    if (tokenWrapper) tokenWrapper.style.display = "none";
                    setArtStudioSaveDisabled(false);
                } else {
                    if (tokenWrapper) tokenWrapper.style.display = "block";
                    handleCropToken();
                }
            }
        });
    }
    handleAssetModeChange();
}

function handleAssetModeChange() {
    const mode = document.getElementById("artist-asset-mode")?.value || "token";
    const bestiaryContainer = document.getElementById("bestiary-subject-container");
    const vttSubjectContainer = document.getElementById("vtt-asset-subject-container");
    const descInput = document.getElementById("art-description");
    const saveBtn = document.getElementById("save-bestiary-assets-btn");
    const savePruneBtn = document.getElementById("save-prune-bestiary-assets-btn");
    const derivationTitle = document.getElementById("token-derivation-title");
    const derivationDesc = document.getElementById("token-derivation-desc");
    const primaryPreviewLabel = document.getElementById("final-primary-preview-label");

    if (mode === "token") {
        activeEditingVttAssetId = null;
        if (bestiaryContainer) bestiaryContainer.style.display = "block";
        if (vttSubjectContainer) vttSubjectContainer.style.display = "none";
        if (descInput) descInput.placeholder = "Description (e.g. Grafted Horror, Sunken Shrine Guardian)...";
        if (saveBtn) saveBtn.textContent = "Save Assets to Bestiary Record";
        if (savePruneBtn) {
            savePruneBtn.textContent = "💾 Save & Purge Previews";
            savePruneBtn.title = "Saves Portrait & Token to this Bestiary creature and permanently deletes all unsaved Art Studio preview/token images from disk (keeps all saved creatures, VTT assets, and chat images).";
        }
        if (derivationTitle) derivationTitle.textContent = "Crop VTT Token & Save";
        if (derivationDesc) derivationDesc.textContent = "We will center-crop your selected portrait into a VTT-ready round token.";
        if (primaryPreviewLabel) primaryPreviewLabel.textContent = "Portrait Preview";
    } else {
        const meta = VTT_ASSET_TYPE_META[mode] || VTT_ASSET_TYPE_META.map_object;
        if (bestiaryContainer) bestiaryContainer.style.display = "none";
        if (vttSubjectContainer) vttSubjectContainer.style.display = "block";
        if (descInput) descInput.placeholder = meta.placeholder;
        if (saveBtn) saveBtn.textContent = "💾 Save to VTT Assets Library";
        if (savePruneBtn) {
            savePruneBtn.textContent = "💾 Save & Purge Previews";
            savePruneBtn.title = "Saves this VTT Map Asset to your library and permanently deletes all unsaved Art Studio preview/token images from disk (keeps all saved creatures, VTT assets, and chat images).";
        }
        if (derivationTitle) derivationTitle.textContent = "Preview & Save VTT Map Asset";
        if (derivationDesc) derivationDesc.textContent = "Save directly as a square VTT tile/overlay, or optionally generate a circular token crop.";
        if (primaryPreviewLabel) primaryPreviewLabel.textContent = "Square VTT Tile (512x512)";
    }
}

async function handleGenerateConcepts() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const mode = document.getElementById("artist-asset-mode")?.value || "token";
    const subjectType = document.getElementById("artist-subject-type")?.value || "Monster";
    const vttName = document.getElementById("artist-vtt-asset-name")?.value.trim() || "";
    const rawDesc = document.getElementById("art-description")?.value.trim() || "";
    const desc = (mode !== "token" && vttName && !rawDesc.toLowerCase().includes(vttName.toLowerCase()))
        ? (rawDesc ? `${vttName}: ${rawDesc}` : vttName)
        : (rawDesc || vttName);

    if (!desc) return alert("Please enter a description or name for the asset.");

    const activeStyleChip = document.querySelector(".art-style-chip.active");
    const styleModifier = activeStyleChip ? (activeStyleChip.getAttribute("data-modifier") || "").trim() : "";
    const fullDesc = styleModifier ? `${desc}. Visual style: ${styleModifier}.` : desc;

    const btn = document.getElementById("generate-concepts-btn");
    btn.disabled = true;
    btn.textContent = "Drafting Concepts...";

    const payload = {
        campaign_id: currentCampaignId,
        subject_description: fullDesc,
        asset_mode: mode,
        subject_type: subjectType
    };

    try {
        const res = await fetch("/api/assets/concepts", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (!data.success) throw new Error(data.detail || "Drafting concepts failed");

        const container = document.getElementById("concepts-list-container");
        container.innerHTML = "";
        selectedConcept = null;
        document.getElementById("generate-options-btn").disabled = true;

        // Reset downstream options, token crop, and final preview states
        const optionsCard = document.getElementById("options-generation-card");
        if (optionsCard) optionsCard.style.display = "none";
        const previewGrid = document.getElementById("options-preview-grid");
        if (previewGrid) previewGrid.innerHTML = "";

        const tokenCard = document.getElementById("token-derivation-card");
        if (tokenCard) tokenCard.style.display = "none";
        const finalBox = document.getElementById("final-preview-box");
        if (finalBox) finalBox.style.display = "none";
        const portraitImg = document.getElementById("final-portrait-img");
        if (portraitImg) portraitImg.src = "";
        const tokenImg = document.getElementById("final-token-img");
        if (tokenImg) tokenImg.src = "";
        setArtStudioSaveDisabled(true);
        const cancelBtn = document.getElementById("cancel-assets-btn");
        if (cancelBtn) cancelBtn.style.display = "none";

        selectedOptionUrl = null;
        selectedTokenUrl = null;

        data.concepts.forEach(c => {
            const card = document.createElement("div");
            card.className = "concept-card";
            card.innerHTML = `
                <div class="concept-title">${escapeHtml(c.name)}</div>
                <div class="concept-prompt">${escapeHtml(c.image_prompt)}</div>
            `;
            card.addEventListener("click", () => {
                document.querySelectorAll(".concept-card").forEach(el => el.classList.remove("selected"));
                card.classList.add("selected");
                selectedConcept = { prompt: c.image_prompt, name: c.name };
                document.getElementById("generate-options-btn").disabled = false;
            });
            container.appendChild(card);
        });

    } catch (err) {
        console.error("Error drafting concepts:", err);
        alert("Failed to draft art concepts.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Draft Art Concepts";
    }
}

function renderArtistOptionsGrid(options) {
    const optionsCard = document.getElementById("options-generation-card");
    if (optionsCard) optionsCard.style.display = "block";

    const grid = document.getElementById("options-preview-grid");
    if (!grid) return;
    grid.innerHTML = "";
    selectedOptionUrl = null;
    pristineOptionUrl = null;

    const tokenCard = document.getElementById("token-derivation-card");
    if (tokenCard) tokenCard.style.display = "none";
    const finalBox = document.getElementById("final-preview-box");
    if (finalBox) finalBox.style.display = "none";
    setArtStudioSaveDisabled(true);

    (options || []).forEach((optUrl, idx) => {
        const card = document.createElement("div");
        card.className = "option-preview-card";
        card.innerHTML = `
            <span class="option-badge">Option ${idx + 1}</span>
            <span class="option-selected-check">✓</span>
            <img src="${optUrl}" alt="Option ${idx + 1}">
        `;

        card.addEventListener("click", () => {
            document.querySelectorAll(".option-preview-card").forEach(el => el.classList.remove("selected"));
            card.classList.add("selected");
            selectedOptionUrl = optUrl;
            pristineOptionUrl = optUrl;

            const mode = document.getElementById("artist-asset-mode")?.value || "token";
            const cropStyle = document.getElementById("artist-vtt-crop-style")?.value || "square_tile";
            const portraitImg = document.getElementById("final-portrait-img");
            const tokenWrapper = document.getElementById("final-token-preview-wrapper");

            if (tokenCard) tokenCard.style.display = "block";

            if (mode !== "token") {
                if (portraitImg) portraitImg.src = optUrl;
                if (finalBox) finalBox.style.display = "flex";
                if (cropStyle === "square_tile") {
                    selectedTokenUrl = optUrl;
                    if (tokenWrapper) tokenWrapper.style.display = "none";
                    setArtStudioSaveDisabled(false);
                } else {
                    if (tokenWrapper) tokenWrapper.style.display = "block";
                    handleCropToken();
                }
            } else {
                if (tokenWrapper) tokenWrapper.style.display = "block";
            }

            const cancelBtn = document.getElementById("cancel-assets-btn");
            if (cancelBtn) cancelBtn.style.display = "inline-block";
        });

        grid.appendChild(card);
    });
}

async function handleGenerateOptions(promptOverride = null) {
    const mode = document.getElementById("artist-asset-mode")?.value || "token";
    const subjectType = document.getElementById("artist-subject-type")?.value || "Monster";
    const vttName = document.getElementById("artist-vtt-asset-name")?.value.trim() || "";
    const rawDesc = document.getElementById("art-description")?.value.trim() || "";
    const fallbackPrompt = (mode !== "token" && vttName && !rawDesc.toLowerCase().includes(vttName.toLowerCase()))
        ? (rawDesc ? `${vttName}: ${rawDesc}` : vttName)
        : (rawDesc || vttName);

    const promptText = promptOverride || (selectedConcept ? selectedConcept.prompt : fallbackPrompt);
    if (!promptText) return alert("Please select a concept or enter a description first.");

    const btn = document.getElementById("generate-options-btn");
    const btnMore = document.getElementById("options-generate-more-btn");

    btn.disabled = true;
    btn.textContent = "Generating 3x3 Multipane Previews...";
    if (btnMore) btnMore.disabled = true;

    try {
        const payload = {
            prompt: promptText,
            campaign_id: currentCampaignId,
            asset_mode: mode,
            subject_type: subjectType
        };

        const res = await fetch("/api/assets/generate-options", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();

        if (data.success) {
            const notice = document.getElementById("art-studio-billing-notice");
            if (notice) notice.style.display = "none";
            renderArtistOptionsGrid(data.options);
        } else if (data.billing_required) {
            const notice = document.getElementById("art-studio-billing-notice");
            if (notice) {
                notice.style.display = "block";
                notice.scrollIntoView({ behavior: "smooth", block: "nearest" });
            }
        } else {
            throw new Error(data.detail || data.error_detail || "Failed to generate options");
        }
    } catch (err) {
        console.error("Error generating options:", err);
        alert("Failed to generate option previews.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Generate Option Previews (3x3 Grid)";
        if (btnMore) btnMore.disabled = false;
    }
}

async function handleGenerateMore() {
    const refineText = document.getElementById("options-refine-input").value.trim();
    let promptBase = selectedConcept ? selectedConcept.prompt : document.getElementById("art-description").value.trim();
    
    if (refineText) {
        promptBase += `, altering: ${refineText}`;
    }
    
    await handleGenerateOptions(promptBase);
}

async function handleCropToken() {
    if (!selectedOptionUrl) return alert("Select an option preview first.");

    const btn = document.getElementById("crop-token-btn");
    btn.disabled = true;
    btn.textContent = "Cropping Token...";

    try {
        const res = await fetch("/api/assets/crop-token", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ image_path: selectedOptionUrl })
        });
        const data = await res.json();
        
        if (data.success) {
            selectedTokenUrl = data.token_url;
            
            // Show previews
            const tokenWrapper = document.getElementById("final-token-preview-wrapper");
            if (tokenWrapper) tokenWrapper.style.display = "block";
            document.getElementById("final-preview-box").style.display = "flex";
            document.getElementById("final-portrait-img").src = selectedOptionUrl;
            document.getElementById("final-token-img").src = selectedTokenUrl;
            
            // Enable save
            setArtStudioSaveDisabled(false);

            const cancelBtn = document.getElementById("cancel-assets-btn");
            if (cancelBtn) cancelBtn.style.display = "inline-block";
        }
    } catch (err) {
        console.error("Error cropping token:", err);
        alert("Failed to crop token.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Generate Circular VTT Token";
    }
}

async function handleSaveBestiaryAssets(opts = {}) {
    const pruneUnsaved = Boolean(opts && opts.pruneUnsaved === true);
    const mode = document.getElementById("artist-asset-mode")?.value || "token";
    if (mode !== "token") {
        await handleSaveVttAssetRecord(mode, { pruneUnsaved });
        return;
    }

    const select = document.getElementById("artist-monster-select");
    let entityId = select ? select.value : "";
    if (!entityId) return alert("Please select a target Bestiary creature from the dropdown (or switch Asset Mode to Map Object / Trap / Loot / Marker) to save these assets.");

    if (pruneUnsaved && !confirm("Save this creature's assets and permanently delete all unsaved Art Studio preview/token images from disk?\n\nAll saved creatures, VTT assets, and chat images stay intact.")) {
        return;
    }

    const btn = document.getElementById("save-bestiary-assets-btn");
    const pruneBtn = document.getElementById("save-prune-bestiary-assets-btn");
    setArtStudioSaveDisabled(true);
    if (pruneUnsaved && pruneBtn) {
        pruneBtn.textContent = "Saving & Purging...";
    } else if (btn) {
        btn.textContent = "Saving to Record...";
    }

    try {
        if (entityId.startsWith("player:")) {
            const playerId = entityId.replace("player:", "");
            const players = (window.currentCampaignData && window.currentCampaignData.players) || [];
            const p = players.find(x => String(x.id) === String(playerId));
            const charName = p ? p.character_name : "Player Character";
            let matchedEntity = cachedBestiary.find(m => m.name.toLowerCase() === charName.toLowerCase());
            if (!matchedEntity) {
                const createRes = await fetch("/api/mechanics/monsters", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        campaign_id: currentCampaignId,
                        name: charName,
                        cr: "0",
                        status: "Player Character (PC)",
                        description: `${p?.race || ''} ${p?.class_level || ''}`.trim(),
                        hidden_secrets: "Party Player Character token record."
                    })
                });
                if (createRes.ok) {
                    matchedEntity = await createRes.json();
                }
            }
            if (matchedEntity && matchedEntity.id) {
                entityId = matchedEntity.id;
            }
        }

        const res = await fetch("/api/assets/save-monster-assets", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                entity_id: entityId,
                portrait_url: selectedOptionUrl,
                token_url: selectedTokenUrl || selectedOptionUrl,
                prune_unsaved: pruneUnsaved
            })
        });
        const data = await res.json();
        
        if (data.success) {
            const pruneNote = pruneUnsaved
                ? (data.pruned_files > 0
                    ? `\nPurged ${data.pruned_files} unsaved preview file(s) (${(data.freed_bytes / (1024 * 1024)).toFixed(2)} MB).`
                    : "\nNo extra unsaved preview files needed deletion.")
                : "";
            alert(`Successfully saved Portrait and Token assets to the creature's Master Record!${pruneNote}`);
            lastSavedPortraitUrl = selectedOptionUrl;
            lastSavedTokenUrl = selectedTokenUrl;
            
            const cancelBtn = document.getElementById("cancel-assets-btn");
            if (cancelBtn) cancelBtn.style.display = "none";
            
            const optionsCard = document.getElementById("options-generation-card");
            if (optionsCard) optionsCard.style.display = "none";

            await loadBestiaryList(currentCampaignId);
            loadCampaignMemory(currentCampaignId);
            
            handleArtistMonsterSelect({ target: { value: entityId } });
        }
    } catch (err) {
        console.error("Save assets error:", err);
        alert("Failed to save assets to bestiary.");
    } finally {
        setArtStudioSaveDisabled(true);
        if (btn) btn.textContent = "Save Assets to Bestiary Record";
        if (pruneBtn) pruneBtn.textContent = "💾 Save & Purge Previews";
    }
}

async function handleSaveVttAssetRecord(mode, opts = {}) {
    const pruneUnsaved = Boolean(opts && opts.pruneUnsaved === true);
    if (!currentCampaignId) return alert("Select an active campaign first.");
    if (!selectedOptionUrl) return alert("Select a generated preview image first.");

    if (pruneUnsaved && !confirm("Save this VTT Map Asset and permanently delete all unsaved Art Studio preview/token images from disk?\n\nAll saved creatures, VTT assets, and chat images stay intact.")) {
        return;
    }

    const nameInput = document.getElementById("artist-vtt-asset-name");
    const descInput = document.getElementById("art-description");
    const rawName = nameInput?.value.trim() || "";
    const rawDesc = descInput?.value.trim() || "";
    const derivedName = rawName
        || (selectedConcept && selectedConcept.name ? selectedConcept.name.replace(/^[^:]+:\s*/, "").trim() : "")
        || (rawDesc ? rawDesc.split(",")[0].split(".")[0].trim().slice(0, 60) : "")
        || "VTT Map Asset";

    const btn = document.getElementById("save-bestiary-assets-btn");
    const pruneBtn = document.getElementById("save-prune-bestiary-assets-btn");
    setArtStudioSaveDisabled(true);
    if (pruneUnsaved && pruneBtn) {
        pruneBtn.textContent = "Saving & Purging...";
    } else if (btn) {
        btn.textContent = "Saving VTT Asset...";
    }

    try {
        const res = await fetch("/api/assets/vtt-assets", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                name: derivedName,
                asset_type: mode,
                description: rawDesc || derivedName,
                image_url: selectedOptionUrl,
                token_url: selectedTokenUrl || selectedOptionUrl,
                asset_id: activeEditingVttAssetId || null,
                prune_unsaved: pruneUnsaved
            })
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "Failed to save VTT asset");
        }
        const saved = await res.json();
        activeEditingVttAssetId = saved.id;
        if (nameInput && !nameInput.value.trim()) {
            nameInput.value = saved.name;
        }
        lastSavedPortraitUrl = saved.image_url;
        lastSavedTokenUrl = saved.token_url;

        const cancelBtn = document.getElementById("cancel-assets-btn");
        if (cancelBtn) cancelBtn.style.display = "none";
        const optionsCard = document.getElementById("options-generation-card");
        if (optionsCard) optionsCard.style.display = "none";

        await loadVttAssetsList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
        const pruneNote = pruneUnsaved
            ? (saved.pruned_files > 0
                ? `\nPurged ${saved.pruned_files} unsaved preview file(s) (${((saved.freed_bytes || 0) / (1024 * 1024)).toFixed(2)} MB).`
                : "\nNo extra unsaved preview files needed deletion.")
            : "";
        alert(`Saved '${saved.name}' to the Map Objects, Traps & VTT Assets Library!${pruneNote}`);
    } catch (err) {
        console.error("Save VTT asset error:", err);
        alert("Failed to save VTT asset: " + err.message);
    } finally {
        setArtStudioSaveDisabled(true);
        if (btn) btn.textContent = "💾 Save to VTT Assets Library";
        if (pruneBtn) pruneBtn.textContent = "💾 Save & Purge Previews";
    }
}

async function loadVttAssetsList(campaignId) {
    if (!campaignId) return;
    const container = document.getElementById("vtt-assets-list");
    if (!container) return;

    try {
        const res = await fetch(`/api/assets/vtt-assets/${campaignId}`);
        if (!res.ok) throw new Error("Failed to load VTT assets");
        cachedVttAssets = await res.json();
        renderCachedVttAssets();
    } catch (err) {
        console.error("Error loading VTT assets:", err);
        container.innerHTML = `<div style="font-size: 0.78rem; color: var(--accent-red); padding: 10px;">Failed to load VTT map assets.</div>`;
    }
}

function renderCachedVttAssets() {
    const container = document.getElementById("vtt-assets-list");
    const countBadge = document.getElementById("vtt-assets-count");
    if (!container) return;

    if (countBadge) {
        countBadge.textContent = `${cachedVttAssets.length} saved`;
    }

    const searchTerm = (document.getElementById("vtt-assets-search-input")?.value || "").toLowerCase().trim();
    const typeFilter = document.getElementById("vtt-assets-type-filter")?.value || "all";

    const filtered = cachedVttAssets.filter(va => {
        const matchesType = (typeFilter === "all" || va.asset_type === typeFilter);
        const matchesSearch = !searchTerm ||
            (va.name && va.name.toLowerCase().includes(searchTerm)) ||
            (va.description && va.description.toLowerCase().includes(searchTerm)) ||
            (va.asset_type && va.asset_type.toLowerCase().includes(searchTerm));
        return matchesType && matchesSearch;
    });

    container.innerHTML = "";

    if (filtered.length === 0) {
        container.innerHTML = `<div class="empty-state" style="padding: 12px; font-size: 0.75rem; color: var(--color-text-muted); text-align: center;">${cachedVttAssets.length === 0 ? "No VTT map assets saved yet. Select a Map Object, Trap, Loot, or Marker mode above to generate one!" : "No VTT map assets match your search filter."}</div>`;
        return;
    }

    filtered.forEach(va => {
        const card = document.createElement("div");
        card.className = "bestiary-card";

        const meta = VTT_ASSET_TYPE_META[va.asset_type] || VTT_ASSET_TYPE_META.map_object;
        const localImg = va.local_image_url || (va.image_url && va.image_url.startsWith("/static/") ? va.image_url : "");
        const localTok = va.local_token_url || (va.token_url && va.token_url.startsWith("/static/") ? va.token_url : "");
        const cloudImg = va.cloud_image_url || "";
        const cloudTok = va.cloud_token_url || "";

        const displayImgUrl = localTok || localImg || cloudTok || cloudImg || "";
        const hasCloudAsset = Boolean(cloudImg || cloudTok);
        const hasLocalAsset = Boolean(localImg || localTok);

        const toFullUrl = (u) => {
            if (!u) return "";
            if (u.startsWith("http://") || u.startsWith("https://")) return u;
            return `${window.location.origin}${u.startsWith("/") ? "" : "/"}${u}`;
        };

        const vttPrimaryUrl = cloudImg ? cloudImg : toFullUrl(localImg || displayImgUrl);
        const vttTokenUrl = cloudTok ? cloudTok : toFullUrl(localTok || displayImgUrl);

        const cloudBadgeHtml = hasCloudAsset
            ? `<span class="badge" style="font-size: 0.65rem; background: rgba(88, 166, 255, 0.15); border: 1px solid var(--accent-blue, #58a6ff); color: var(--accent-blue, #58a6ff);" title="Hosted in public cloud storage for VTT">☁️ Cloud Synced</span>`
            : "";

        const thumbnailHtml = displayImgUrl
            ? `<div class="bestiary-thumbnail-container" title="Click or drag for VTT URL" draggable="true" data-url="${escapeHtml(vttPrimaryUrl)}"><img src="${displayImgUrl}" alt="${escapeHtml(va.name)}" draggable="false"></div>`
            : "";

        let cloudBtnHtml = "";
        if (hasCloudAsset) {
            cloudBtnHtml = `<button class="bestiary-btn btn-vtt-revert-cloud" data-id="${va.id}" style="border-color: var(--accent-red, #ff7b72); color: var(--accent-red, #ff7b72);" title="Delete remote cloud files and revert to local">🗑️ Del Cloud</button>`;
        } else if (hasLocalAsset) {
            cloudBtnHtml = `<button class="bestiary-btn btn-vtt-push-cloud" data-id="${va.id}" style="border-color: var(--accent-blue, #58a6ff); color: var(--accent-blue, #58a6ff);" title="1-Click Upload to Cloud Storage">☁️ Push Cloud</button>`;
        }

        const hasSeparateToken = Boolean(localTok && localImg && localTok !== localImg);
        const copyTokenBtnHtml = hasSeparateToken
            ? `<button class="bestiary-btn btn-vtt-copy-token" data-url="${escapeHtml(vttTokenUrl)}" title="Copy circular token URL">⭕ Token URL</button>`
            : "";

        const descHtml = va.description
            ? `<div class="bestiary-description-preview" style="font-size: 0.76rem; color: var(--color-text-muted); margin-top: 4px; line-height: 1.3;">${escapeHtml(va.description)}</div>`
            : "";

        card.innerHTML = `
            <div class="bestiary-card-body">
                ${thumbnailHtml}
                <div class="bestiary-details-group">
                    <div class="bestiary-header" style="border: none; padding: 0;">
                        <div class="bestiary-title-group" style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                            <span class="bestiary-name" style="font-size: 0.88rem;">${escapeHtml(va.name)}</span>
                            <span class="badge" style="font-size: 0.65rem; background: rgba(212, 175, 55, 0.14); border: 1px solid rgba(212, 175, 55, 0.35); color: var(--accent-gold);">${meta.label}</span>
                            ${cloudBadgeHtml}
                        </div>
                    </div>
                    ${descHtml}
                </div>
            </div>
            <div class="bestiary-actions-bar">
                <button class="bestiary-btn btn-vtt-revisualize" data-id="${va.id}" title="Load into Art Studio controls">🎨 Edit / Re-vis</button>
                ${cloudBtnHtml}
                <button class="bestiary-btn btn-vtt-copy-tile" data-url="${escapeHtml(vttPrimaryUrl)}" title="Copy VTT Tile / Image URL">📋 Copy URL</button>
                ${copyTokenBtnHtml}
                <button class="bestiary-btn btn-vtt-delete" data-id="${va.id}" data-name="${escapeHtml(va.name)}" title="Delete VTT asset">🗑️ Delete</button>
            </div>
        `;

        card.querySelector(".btn-vtt-revisualize").addEventListener("click", () => revisualizeVttAsset(va));
        card.querySelector(".btn-vtt-delete").addEventListener("click", () => deleteVttAssetRecord(va.id, va.name));

        const pushBtn = card.querySelector(".btn-vtt-push-cloud");
        if (pushBtn) {
            pushBtn.addEventListener("click", (e) => pushVttAssetToCloud(va.id, e.currentTarget));
        }

        const revertBtn = card.querySelector(".btn-vtt-revert-cloud");
        if (revertBtn) {
            revertBtn.addEventListener("click", (e) => revertVttAssetFromCloud(va.id, e.currentTarget));
        }

        const copyTileBtn = card.querySelector(".btn-vtt-copy-tile");
        if (copyTileBtn) {
            copyTileBtn.addEventListener("click", (e) => {
                const u = e.currentTarget.getAttribute("data-url");
                if (u) {
                    navigator.clipboard.writeText(u);
                    const orig = e.currentTarget.innerHTML;
                    e.currentTarget.innerHTML = "✅ Copied!";
                    e.currentTarget.style.color = "var(--accent-green)";
                    setTimeout(() => { e.currentTarget.innerHTML = orig; e.currentTarget.style.color = ""; }, 1500);
                }
            });
        }

        const copyTokBtn = card.querySelector(".btn-vtt-copy-token");
        if (copyTokBtn) {
            copyTokBtn.addEventListener("click", (e) => {
                const u = e.currentTarget.getAttribute("data-url");
                if (u) {
                    navigator.clipboard.writeText(u);
                    const orig = e.currentTarget.innerHTML;
                    e.currentTarget.innerHTML = "✅ Copied!";
                    e.currentTarget.style.color = "var(--accent-green)";
                    setTimeout(() => { e.currentTarget.innerHTML = orig; e.currentTarget.style.color = ""; }, 1500);
                }
            });
        }

        const thumbEl = card.querySelector(".bestiary-thumbnail-container");
        if (thumbEl && vttPrimaryUrl) {
            thumbEl.addEventListener("dragstart", (e) => {
                e.dataTransfer.setData("text/plain", vttPrimaryUrl);
                e.dataTransfer.setData("text/uri-list", vttPrimaryUrl);
            });
            thumbEl.addEventListener("click", () => {
                navigator.clipboard.writeText(vttPrimaryUrl);
                alert(`Copied VTT asset URL to clipboard:\n${vttPrimaryUrl}`);
            });
        }

        container.appendChild(card);
    });
}

function revisualizeVttAsset(va) {
    const modeSelect = document.getElementById("artist-asset-mode");
    if (modeSelect) {
        modeSelect.value = va.asset_type || "map_object";
        handleAssetModeChange();
    }
    activeEditingVttAssetId = va.id;
    const nameInput = document.getElementById("artist-vtt-asset-name");
    if (nameInput) nameInput.value = va.name || "";
    const descInput = document.getElementById("art-description");
    if (descInput) descInput.value = va.description || va.name || "";

    const localImg = va.local_image_url || va.image_url || "";
    const localTok = va.local_token_url || va.token_url || localImg;
    selectedOptionUrl = localImg;
    selectedTokenUrl = localTok;
    lastSavedPortraitUrl = localImg;
    lastSavedTokenUrl = localTok;

    const tokenCard = document.getElementById("token-derivation-card");
    const finalBox = document.getElementById("final-preview-box");
    const portraitImg = document.getElementById("final-portrait-img");
    const tokenImg = document.getElementById("final-token-img");
    const tokenWrapper = document.getElementById("final-token-preview-wrapper");

    if (localImg) {
        if (portraitImg) portraitImg.src = localImg;
        if (tokenImg) tokenImg.src = localTok;
        if (tokenWrapper) tokenWrapper.style.display = (localTok && localTok !== localImg) ? "block" : "none";
        if (tokenCard) tokenCard.style.display = "block";
        if (finalBox) finalBox.style.display = "flex";
        setArtStudioSaveDisabled(true);
    }
}

async function pushVttAssetToCloud(assetId, btnEl) {
    if (!assetId) return;
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = "⏳ Uploading...";
    }
    try {
        const res = await fetch(`/api/assets/vtt-assets/${assetId}/upload-cloud`, {
            method: "POST"
        });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || "Cloud upload failed");
        }
        await loadVttAssetsList(currentCampaignId);
        const cloudUrl = data.asset?.cloud_image_url || data.asset?.cloud_token_url || "";
        if (cloudUrl) {
            navigator.clipboard.writeText(cloudUrl).catch(() => {});
        }
        alert(`${data.message}${cloudUrl ? `\nCloud URL copied to clipboard:\n${cloudUrl}` : ""}`);
    } catch (err) {
        console.error("VTT cloud push failed:", err);
        alert("Failed to push VTT asset to cloud storage: " + err.message);
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = "☁️ Push Cloud";
        }
    }
}

async function revertVttAssetFromCloud(assetId, btnEl) {
    if (!assetId) return;
    if (!confirm("Delete this VTT asset's remote files from cloud storage and revert to local storage?")) return;
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = "⏳ Removing...";
    }
    try {
        const res = await fetch(`/api/assets/vtt-assets/${assetId}/revert-cloud`, {
            method: "POST"
        });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || "Cloud revert failed");
        }
        await loadVttAssetsList(currentCampaignId);
        alert(data.message || "Removed remote cloud files and reverted to local storage.");
    } catch (err) {
        console.error("VTT cloud revert failed:", err);
        alert("Failed to revert VTT asset from cloud storage: " + err.message);
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.innerHTML = "🗑️ Del Cloud";
        }
    }
}

async function deleteVttAssetRecord(assetId, assetName) {
    if (!assetId) return;
    if (!confirm(`Delete VTT asset "${assetName}" from the library?`)) return;
    try {
        const res = await fetch(`/api/assets/vtt-assets/${assetId}`, {
            method: "DELETE"
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || "Failed to delete VTT asset");
        }
        if (activeEditingVttAssetId === assetId) {
            activeEditingVttAssetId = null;
        }
        await loadVttAssetsList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Delete VTT asset error:", err);
        alert("Failed to delete VTT asset: " + err.message);
    }
}

function handleCancelAssets() {
    const tokenCard = document.getElementById("token-derivation-card");
    const finalBox = document.getElementById("final-preview-box");
    const portraitImg = document.getElementById("final-portrait-img");
    const tokenImg = document.getElementById("final-token-img");
    const cancelBtn = document.getElementById("cancel-assets-btn");
    const optionsCard = document.getElementById("options-generation-card");

    selectedOptionUrl = lastSavedPortraitUrl;
    selectedTokenUrl = lastSavedTokenUrl;

    // Reset grid
    if (optionsCard) optionsCard.style.display = "none";

    if (lastSavedPortraitUrl || lastSavedTokenUrl) {
        if (portraitImg) portraitImg.src = lastSavedPortraitUrl || "";
        if (tokenImg) tokenImg.src = lastSavedTokenUrl || "";
        if (tokenCard) tokenCard.style.display = "block";
        if (finalBox) finalBox.style.display = "flex";
        setArtStudioSaveDisabled(true); // matches current DB state
    } else {
        if (tokenCard) tokenCard.style.display = "none";
        if (finalBox) finalBox.style.display = "none";
        setArtStudioSaveDisabled(true);
    }

    if (cancelBtn) cancelBtn.style.display = "none";
}

function modalVisualizeBtnClicked() {
    const entityId = document.getElementById("edit-monster-id").value;
    const name = document.getElementById("edit-monster-name").value;
    const secrets = document.getElementById("edit-monster-secrets").value;
    const description = document.getElementById("edit-monster-description")?.value;
    
    if (!entityId) {
        alert("Please save the custom monster first before generating art assets.");
        return;
    }
    
    // Close modal
    document.getElementById("monster-editor-modal").classList.remove("active");
    
    visualizeMonsterWithArtist(entityId, name, secrets, description);
}

async function modalRecropBtnClicked() {
    const entityId = document.getElementById("edit-monster-id").value;
    if (!entityId) return;
    const monster = cachedBestiary.find(m => m.id === entityId);
    if (!monster || !monster.portrait_url) return;

    const btn = document.getElementById("modal-recrop-btn");
    btn.disabled = true;
    btn.textContent = "Cropping...";

    try {
        const res = await fetch("/api/assets/crop-token", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ image_path: monster.portrait_url })
        });
        if (!res.ok) throw new Error("Crop failed");
        const data = await res.json();
        
        // Save cropped token url back to the monster
        const saveRes = await fetch("/api/assets/save-monster-assets", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                entity_id: entityId,
                token_url: data.token_url
            })
        });
        if (!saveRes.ok) throw new Error("Failed to save cropped token");

        // Reload views
        await loadBestiaryList(currentCampaignId);
        loadCampaignMemory(currentCampaignId);

        // Update modal token preview image
        document.getElementById("edit-monster-token-img").src = data.token_url;
        document.getElementById("edit-monster-token-img").style.display = "block";
        document.getElementById("edit-monster-token-placeholder").style.display = "none";
        
        alert("Successfully re-cropped VTT Token from the existing full portrait!");
    } catch (err) {
        console.error("Recrop token error:", err);
        alert("Failed to re-crop VTT token.");
    } finally {
        btn.disabled = false;
        btn.textContent = "✂️ Re-crop VTT Token";
    }
}


function renderAttachmentPreview(agentName) {
    const previewArea = document.getElementById(`chat-attachment-preview-${agentName}`);
    if (!previewArea) return;
    const atts = pendingAttachments[agentName] || [];
    
    if (!atts || atts.length === 0) {
        previewArea.style.display = "none";
        previewArea.innerHTML = "";
        return;
    }
    
    previewArea.style.display = "flex";
    previewArea.innerHTML = "";
    
    atts.forEach((att, idx) => {
        const card = document.createElement("div");
        const orderNum = idx + 1;
        if (att.is_image) {
            card.className = "chat-attachment-preview-card image-card" + (att.is_uploading ? " uploading" : "");
            const imgContent = att.is_uploading
                ? `<div style="width:100%; height:100%; display:flex; align-items:center; justify-content:center; font-size:10px; color:var(--accent-gold); background:rgba(0,0,0,0.5);">...</div>`
                : `<img src="${att.local_url}" alt="${att.filename}" />`;
            card.innerHTML = `
                <div class="att-order-badge" title="Image #${orderNum}">#${orderNum}</div>
                ${imgContent}
                <button class="remove-attachment-btn" type="button" data-id="${att.id}">&times;</button>
            `;
        } else {
            card.className = "chat-attachment-preview-card" + (att.is_uploading ? " uploading" : "");
            card.innerHTML = `
                <div class="att-order-badge" title="Attachment #${orderNum}">#${orderNum}</div>
                <span style="margin-left: 14px;">📄 ${att.filename}</span>
                <button class="remove-attachment-btn" type="button" data-id="${att.id}">&times;</button>
            `;
        }
        
        const removeBtn = card.querySelector(".remove-attachment-btn");
        if (removeBtn) {
            removeBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                removeChatAttachment(agentName, att.id);
            });
        }
        
        previewArea.appendChild(card);
    });
}

function removeChatAttachment(agentName, attId) {
    if (!pendingAttachments[agentName]) return;
    pendingAttachments[agentName] = pendingAttachments[agentName].filter(a => a.id !== attId);
    renderAttachmentPreview(agentName);
}

// --- Player Character CRUD Modal Handlers ---

function openAddPlayerModal() {
    document.getElementById("player-modal-title").textContent = "Add Player Party Character";
    document.getElementById("player-edit-id").value = "";
    document.getElementById("player-edit-name").value = "";
    document.getElementById("player-edit-race").value = "";
    document.getElementById("player-edit-class-level").value = "";
    document.getElementById("player-edit-subclasses").value = "";
    document.getElementById("player-edit-discord").value = "";
    document.getElementById("player-edit-gold").value = "0";
    document.getElementById("player-edit-inventory").value = "";
    document.getElementById("delete-player-btn").style.display = "none";
    document.getElementById("player-edit-modal").classList.add("active");
}

function openPlayerEditorModal(p) {
    document.getElementById("player-modal-title").textContent = `Edit Character: ${p.character_name}`;
    document.getElementById("player-edit-id").value = p.id || "";
    document.getElementById("player-edit-name").value = p.character_name || "";
    document.getElementById("player-edit-race").value = p.race || "";
    document.getElementById("player-edit-class-level").value = p.class_level || "";
    document.getElementById("player-edit-subclasses").value = p.subclasses || "";
    document.getElementById("player-edit-discord").value = p.discord_handle || "";
    document.getElementById("player-edit-gold").value = p.gold || 0;
    
    let invStr = "";
    if (Array.isArray(p.inventory)) {
        invStr = p.inventory.map(item => typeof item === 'object' ? (item.item || item.name || JSON.stringify(item)) : String(item)).join(", ");
    }
    document.getElementById("player-edit-inventory").value = invStr;
    
    document.getElementById("delete-player-btn").style.display = "block";
    document.getElementById("player-edit-modal").classList.add("active");
}

async function savePlayerFromModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const playerId = document.getElementById("player-edit-id").value;
    const name = document.getElementById("player-edit-name").value.trim();
    const race = document.getElementById("player-edit-race").value.trim();
    const classLevel = document.getElementById("player-edit-class-level").value.trim();
    const subclasses = document.getElementById("player-edit-subclasses").value.trim();
    const discordHandle = document.getElementById("player-edit-discord").value.trim();
    const gold = parseFloat(document.getElementById("player-edit-gold").value) || 0;
    const invStr = document.getElementById("player-edit-inventory").value.trim();
    
    if (!name || !classLevel) {
        return alert("Character Name and Class & Level are required.");
    }

    const inventory = invStr ? invStr.split(",").map(i => i.trim()).filter(i => i) : [];

    const payload = {
        campaign_id: currentCampaignId,
        character_name: name,
        race: race,
        class_level: classLevel,
        subclasses: subclasses,
        discord_handle: discordHandle,
        gold: gold,
        inventory: inventory
    };

    const btn = document.getElementById("save-player-edit-btn");
    btn.disabled = true;
    btn.textContent = "Saving...";

    try {
        let res;
        if (playerId) {
            res = await fetch(`/api/mechanics/players/${playerId}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        } else {
            res = await fetch("/api/mechanics/players", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        }

        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Failed to save player character.");
        }

        document.getElementById("player-edit-modal").classList.remove("active");
        loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Save player error:", err);
        alert("Error saving player character.");
    } finally {
        btn.disabled = false;
        btn.textContent = "Save Character";
    }
}

async function deletePlayerFromModal() {
    const playerId = document.getElementById("player-edit-id").value;
    if (!playerId) return;
    const name = document.getElementById("player-edit-name").value;

    if (!confirm(`Are you sure you want to delete character '${name}'?`)) return;

    try {
        const res = await fetch(`/api/mechanics/players/${playerId}`, { method: "DELETE" });
        if (res.ok) {
            document.getElementById("player-edit-modal").classList.remove("active");
            loadCampaignMemory(currentCampaignId);
            // Re-render speaker mappings to keep handles synced
            if (typeof renderSpeakerMappingRows === "function") {
                const sRes = await fetch(`/api/ingest/speaker-mappings/${currentCampaignId}`);
                const sData = await sRes.json();
                const pRes = await fetch(`/api/mechanics/players/${currentCampaignId}`);
                const pData = await pRes.json();
                renderSpeakerMappingRows(sData.speaker_mappings || {}, pData || []);
            }
        } else {
            alert("Failed to delete character.");
        }
    } catch (err) {
        console.error("Delete player error:", err);
        alert("Failed to delete character.");
    }
}

// --- Campaign Source Documents Modal & Scanning Handlers ---

function openAddCampaignDocModal() {
    const titleInp = document.getElementById("add-doc-title");
    const contentInp = document.getElementById("add-doc-content");
    if (titleInp) titleInp.value = "";
    if (contentInp) contentInp.value = "";
    const modal = document.getElementById("add-campaign-doc-modal");
    if (modal) modal.classList.add("active");
}

async function saveCampaignDocFromModal() {
    if (!currentCampaignId) {
        alert("No active campaign selected.");
        return;
    }
    const titleInp = document.getElementById("add-doc-title");
    const contentInp = document.getElementById("add-doc-content");
    const title = titleInp ? titleInp.value.trim() : "";
    const content = contentInp ? contentInp.value.trim() : "";

    if (!title) {
        alert("Please provide a title for the document.");
        if (titleInp) titleInp.focus();
        return;
    }
    if (!content) {
        alert("Please provide content for the document.");
        if (contentInp) contentInp.focus();
        return;
    }

    const saveBtn = document.getElementById("save-add-doc-btn");
    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Saving...";
    }

    try {
        const res = await fetch("/api/story/major-info", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                campaign_id: currentCampaignId,
                title: title,
                category: "Campaign Document",
                content: content
            })
        });

        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail || "Failed to save document.");
        }

        const modal = document.getElementById("add-campaign-doc-modal");
        if (modal) modal.classList.remove("active");
        await loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Save campaign document error:", err);
        alert("Save failed: " + err.message);
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Save Document";
        }
    }
}

async function scanDocumentAndReviewMemories(docId, docTitle, btnEl) {
    if (!currentCampaignId) return;
    if (btnEl) {
        btnEl.disabled = true;
        btnEl.textContent = "Scanning...";
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/documents/${docId}/scan-memories`, {
            method: "POST"
        });

        if (!res.ok) {
            const err = await res.json();
            throw new Error(err.detail || "Scanning failed.");
        }

        const data = await res.json();
        const entities = data.entities || [];

        if (entities.length === 0) {
            alert(`Scan complete for '${docTitle}', but no distinct campaign entities were discovered.`);
            return;
        }

        openScannedDocumentProposalsModal(docTitle, entities);
    } catch (err) {
        console.error("Scan document error:", err);
        alert("Scan document error: " + err.message);
    } finally {
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = "✨ Scan & Extract Memories";
        }
    }
}

function openScannedDocumentProposalsModal(docTitle, entities) {
    const modal = document.getElementById("lore-proposal-modal");
    const titleEl = document.getElementById("lore-proposal-modal-title");
    const container = document.getElementById("lore-proposals-container");

    if (!modal || !container) return;

    activeScannedDocContext = {
        docTitle: docTitle,
        entities: entities.map(e => ({
            ...e,
            _selected: true,
            is_major: Boolean(e.is_major)
        }))
    };

    if (titleEl) {
        titleEl.textContent = `📚 Review Discovered Lore from "${docTitle}"`;
    }

    renderScannedDocProposalCards();
    modal.classList.add("active");
}

function renderScannedDocProposalCards() {
    if (!activeScannedDocContext) return;
    const container = document.getElementById("lore-proposals-container");
    const counterEl = document.getElementById("lore-proposal-modal-counter");
    const applyBtn = document.getElementById("apply-selected-lore-proposals-btn");
    if (!container) return;

    container.innerHTML = "";
    const entities = activeScannedDocContext.entities;

    const updateCounts = () => {
        const total = entities.length;
        const selected = entities.filter(e => e._selected !== false).length;
        if (counterEl) counterEl.textContent = `${selected} of ${total} selected`;
        if (applyBtn) applyBtn.textContent = selected > 0 ? `Apply Selected Updates (${selected})` : "Apply Selected Updates";
    };

    entities.forEach((ent, idx) => {
        const card = document.createElement("div");
        card.className = "memory-card lore-proposal-card";
        card.style.cssText = "background: rgba(56,189,248,0.06); border: 1px solid rgba(56,189,248,0.4); border-radius: 6px; padding: 10px; margin-bottom: 8px;";
        if (ent.is_major) {
            card.style.borderColor = "var(--accent-gold)";
            card.style.background = "rgba(212,175,55,0.08)";
        }

        const isChecked = ent._selected !== false;
        const starGlyph = ent.is_major ? "★" : "☆";
        const starColor = ent.is_major ? "var(--accent-gold)" : "var(--color-text-muted)";

        card.innerHTML = `
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; flex-wrap: wrap; gap: 8px;">
                <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; min-width: 0; margin-bottom: 0;">
                    <input type="checkbox" class="scanned-prop-check" data-idx="${idx}" ${isChecked ? "checked" : ""} style="accent-color: var(--accent-gold); cursor: pointer;">
                    <button type="button" class="scanned-toggle-star-btn" data-idx="${idx}" style="background: none; border: none; font-size: 1.1rem; color: ${starColor}; cursor: pointer; padding: 0;" title="Toggle Core Memory (Permanently active in prompt)">${starGlyph}</button>
                    <span style="background: rgba(56,189,248,0.2); color: #38bdf8; border: 1px solid #0284c7; padding: 2px 6px; border-radius: 4px; font-size: 0.65rem; font-weight: bold; text-transform: uppercase;">✨ SOURCE DISCOVERY</span>
                    <input type="text" class="scanned-prop-name" data-idx="${idx}" value="${escapeHtml(ent.name || '')}" style="font-size: 0.85rem; font-weight: bold; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; padding: 2px 6px; width: 170px;">
                </label>
                <div style="display: flex; align-items: center; gap: 6px;">
                    <select class="scanned-prop-cat" data-idx="${idx}" style="font-size: 0.72rem; padding: 2px 4px; background: var(--bg-darker); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px;">
                        <option value="NPC" ${ent.category === 'NPC' ? 'selected' : ''}>⚔️ NPC</option>
                        <option value="Location" ${ent.category === 'Location' ? 'selected' : ''}>🏰 Location</option>
                        <option value="Party Asset" ${ent.category === 'Party Asset' ? 'selected' : ''}>💎 Party Asset</option>
                        <option value="Major Campaign Info" ${(ent.category === 'Major Campaign Info' || ent.category === 'Major Lore') ? 'selected' : ''}>🌟 Major Lore</option>
                    </select>
                    <input type="text" class="scanned-prop-status" data-idx="${idx}" value="${escapeHtml(ent.status || 'Active')}" placeholder="Status" style="font-size: 0.72rem; padding: 2px 6px; width: 80px; background: rgba(0,0,0,0.4); border: 1px solid var(--border-color); color: var(--accent-green); border-radius: 4px; font-weight: bold;">
                    <button type="button" class="scanned-del-btn" data-idx="${idx}" style="background: none; border: none; color: #f87171; cursor: pointer; font-size: 1rem; line-height: 1;" title="Discard">&times;</button>
                </div>
            </div>
            <div style="font-size: 0.78rem;">
                <textarea class="scanned-prop-desc" data-idx="${idx}" placeholder="Entity description or lore notes..." style="width: 100%; height: 46px; font-size: 0.72rem; padding: 4px 6px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 4px; box-sizing: border-box; resize: vertical;">${escapeHtml(ent.details || '')}</textarea>
            </div>
        `;

        card.querySelector(".scanned-prop-check").addEventListener("change", (e) => {
            entities[idx]._selected = e.target.checked;
            updateCounts();
        });

        card.querySelector(".scanned-toggle-star-btn").addEventListener("click", () => {
            entities[idx].is_major = !entities[idx].is_major;
            renderScannedDocProposalCards();
        });

        card.querySelector(".scanned-prop-name").addEventListener("input", (e) => {
            entities[idx].name = e.target.value.trim();
        });

        card.querySelector(".scanned-prop-cat").addEventListener("change", (e) => {
            entities[idx].category = e.target.value;
        });

        card.querySelector(".scanned-prop-status").addEventListener("input", (e) => {
            entities[idx].status = e.target.value.trim();
        });

        card.querySelector(".scanned-del-btn").addEventListener("click", () => {
            entities.splice(idx, 1);
            renderScannedDocProposalCards();
        });

        card.querySelector(".scanned-prop-desc").addEventListener("input", (e) => {
            entities[idx].details = e.target.value;
        });

        container.appendChild(card);
    });

    const toggleAllBtn = document.getElementById("toggle-all-lore-modal-btn");
    if (toggleAllBtn) {
        toggleAllBtn.onclick = () => {
            const anyUnchecked = entities.some(e => e._selected === false);
            entities.forEach(e => e._selected = anyUnchecked);
            renderScannedDocProposalCards();
        };
    }

    updateCounts();
}

// --- Major Campaign Info Nodes Modal Handlers ---

function openAddMajorInfoModal() {
    document.getElementById("major-info-modal-title").textContent = "Add Major Campaign Info Node";
    document.getElementById("major-info-edit-id").value = "";
    document.getElementById("major-info-edit-title").value = "";
    document.getElementById("major-info-edit-category").value = "Setting";
    document.getElementById("major-info-edit-content").value = "";
    document.getElementById("delete-major-info-btn").style.display = "none";
    document.getElementById("major-info-modal").classList.add("active");
}

function openMajorInfoEditorModal(info) {
    document.getElementById("major-info-modal-title").textContent = "Edit Major Campaign Info Node";
    document.getElementById("major-info-edit-id").value = info.id || "";
    document.getElementById("major-info-edit-title").value = info.title || "";
    document.getElementById("major-info-edit-category").value = info.category || "Setting";
    document.getElementById("major-info-edit-content").value = info.content || "";
    document.getElementById("delete-major-info-btn").style.display = "inline-block";
    document.getElementById("major-info-modal").classList.add("active");
}

async function saveMajorInfoFromModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const id = document.getElementById("major-info-edit-id").value;
    const title = document.getElementById("major-info-edit-title").value.trim();
    const category = document.getElementById("major-info-edit-category").value;
    const content = document.getElementById("major-info-edit-content").value.trim();

    if (!title || !content) return alert("Title and Content are required.");

    const payload = { campaign_id: currentCampaignId, title, category, content };
    const btn = document.getElementById("save-major-info-modal-btn");
    btn.disabled = true;

    try {
        let res;
        if (id) {
            res = await fetch(`/api/story/major-info/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        } else {
            res = await fetch("/api/story/major-info", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        }

        if (res.ok) {
            document.getElementById("major-info-modal").classList.remove("active");
            loadCampaignMemory(currentCampaignId);
        } else {
            alert("Failed to save major campaign info node.");
        }
    } catch (err) {
        console.error("Save major info error:", err);
        alert("Error saving major campaign info node.");
    } finally {
        btn.disabled = false;
    }
}

async function deleteMajorInfoFromModal() {
    const id = document.getElementById("major-info-edit-id").value;
    if (!id) return;
    const title = document.getElementById("major-info-edit-title").value;
    if (!confirm(`Are you sure you want to delete node '${title}'?`)) return;

    try {
        const res = await fetch(`/api/story/major-info/${id}`, { method: "DELETE" });
        if (res.ok) {
            document.getElementById("major-info-modal").classList.remove("active");
            loadCampaignMemory(currentCampaignId);
        } else {
            alert("Failed to delete major campaign info node.");
        }
    } catch (err) {
        console.error("Delete major info error:", err);
        alert("Failed to delete major campaign info node.");
    }
}


// --- Story Nodes / Locations & Party Assets Modal Handlers ---

function openAddStoryNodeModal() {
    document.getElementById("story-node-modal-title").textContent = "Add Location / Story Node";
    const nameLbl = document.getElementById("story-node-name-label");
    const regLbl = document.getElementById("story-node-region-label");
    const descLbl = document.getElementById("story-node-desc-label");
    if (nameLbl) nameLbl.textContent = "Location Name";
    if (regLbl) regLbl.textContent = "Region";
    if (descLbl) descLbl.textContent = "Description / Custom Location Blurb";

    document.getElementById("story-node-edit-id").value = "";
    document.getElementById("story-node-edit-name").value = "";
    document.getElementById("story-node-edit-region").value = "";
    document.getElementById("story-node-edit-status").value = "Active";
    document.getElementById("story-node-edit-description").value = "";
    document.getElementById("delete-story-node-btn").style.display = "none";
    document.getElementById("story-node-modal").classList.add("active");
}

function openAddPartyAssetModal() {
    document.getElementById("story-node-modal-title").textContent = "Add Party Asset / Notable Loot";
    const nameLbl = document.getElementById("story-node-name-label");
    const regLbl = document.getElementById("story-node-region-label");
    const descLbl = document.getElementById("story-node-desc-label");
    if (nameLbl) nameLbl.textContent = "Asset / Item Name";
    if (regLbl) regLbl.textContent = "Category / Location";
    if (descLbl) descLbl.textContent = "Item Properties / Manifest";

    document.getElementById("story-node-edit-id").value = "";
    document.getElementById("story-node-edit-name").value = "";
    document.getElementById("story-node-edit-region").value = "Party Assets";
    document.getElementById("story-node-edit-status").value = "In Possession";
    document.getElementById("story-node-edit-description").value = "";
    document.getElementById("delete-story-node-btn").style.display = "none";
    document.getElementById("story-node-modal").classList.add("active");
}

function openPartyStashModal() {
    const existingStash = (window.currentCampaignData?.story_nodes || []).find(sn => 
        sn.region === "Party Assets" && ((sn.name || "").toLowerCase().includes("stash") || (sn.name || "").toLowerCase().includes("munitions"))
    );
    if (existingStash) {
        openStoryNodeEditorModal(existingStash);
    } else {
        document.getElementById("story-node-modal-title").textContent = "Create Shared Party Stash & Munitions";
        const nameLbl = document.getElementById("story-node-name-label");
        const regLbl = document.getElementById("story-node-region-label");
        const descLbl = document.getElementById("story-node-desc-label");
        if (nameLbl) nameLbl.textContent = "Asset / Item Name";
        if (regLbl) regLbl.textContent = "Category / Location";
        if (descLbl) descLbl.textContent = "Item Properties / Manifest";

        document.getElementById("story-node-edit-id").value = "";
        document.getElementById("story-node-edit-name").value = "Party Stash & Munitions";
        document.getElementById("story-node-edit-region").value = "Party Assets";
        document.getElementById("story-node-edit-status").value = "In Possession";
        document.getElementById("story-node-edit-description").value = "Consolidated consumables, shared ammunition, rations, torches, and pooled party funds:\n- Pooled Coins: 0 gp, 0 sp, 0 cp\n- Rations: 0 days\n- Ammunition: 0 arrows, 0 bolts\n- Adventuring Gear & Consumables: None recorded";
        document.getElementById("delete-story-node-btn").style.display = "none";
        document.getElementById("story-node-modal").classList.add("active");
    }
}

function openStoryNodeEditorModal(node) {
    const isAsset = node.region === "Party Assets";
    document.getElementById("story-node-modal-title").textContent = isAsset ? "Edit Party Asset / Notable Loot" : "Edit Location / Story Node";
    const nameLbl = document.getElementById("story-node-name-label");
    const regLbl = document.getElementById("story-node-region-label");
    const descLbl = document.getElementById("story-node-desc-label");
    if (nameLbl) nameLbl.textContent = isAsset ? "Asset / Item Name" : "Location Name";
    if (regLbl) regLbl.textContent = isAsset ? "Category / Location" : "Region";
    if (descLbl) descLbl.textContent = isAsset ? "Item Properties / Manifest" : "Description / Custom Location Blurb";

    document.getElementById("story-node-edit-id").value = node.id || "";
    document.getElementById("story-node-edit-name").value = node.name || "";
    document.getElementById("story-node-edit-region").value = node.region || (isAsset ? "Party Assets" : "");
    document.getElementById("story-node-edit-status").value = node.status || (isAsset ? "In Possession" : "Active");
    document.getElementById("story-node-edit-description").value = node.description || "";
    document.getElementById("delete-story-node-btn").style.display = "inline-block";
    document.getElementById("story-node-modal").classList.add("active");
}

async function saveStoryNodeFromModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const id = document.getElementById("story-node-edit-id").value;
    const name = document.getElementById("story-node-edit-name").value.trim();
    const region = document.getElementById("story-node-edit-region").value.trim();
    const status = document.getElementById("story-node-edit-status").value.trim();
    const description = document.getElementById("story-node-edit-description").value.trim();

    if (!name) return alert("Name is required.");

    const payload = { campaign_id: currentCampaignId, name, region, status, description };
    const btn = document.getElementById("save-story-node-modal-btn");
    btn.disabled = true;

    try {
        let res;
        if (id) {
            res = await fetch(`/api/story/nodes/${id}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        } else {
            res = await fetch("/api/story/nodes", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        }

        if (res.ok) {
            document.getElementById("story-node-modal").classList.remove("active");
            loadCampaignMemory(currentCampaignId);
        } else {
            alert("Failed to save record.");
        }
    } catch (err) {
        console.error("Save record error:", err);
        alert("Error saving record.");
    } finally {
        btn.disabled = false;
    }
}

async function deleteStoryNodeFromModal() {
    const id = document.getElementById("story-node-edit-id").value;
    if (!id) return;
    const name = document.getElementById("story-node-edit-name").value;
    if (!confirm(`Are you sure you want to delete '${name}'?`)) return;

    try {
        const res = await fetch(`/api/story/nodes/${id}`, { method: "DELETE" });
        if (res.ok) {
            document.getElementById("story-node-modal").classList.remove("active");
            loadCampaignMemory(currentCampaignId);
        } else {
            alert("Failed to delete record.");
        }
    } catch (err) {
        console.error("Delete record error:", err);
        alert("Failed to delete record.");
    }
}


// --- Party Companion CRUD Modal Handlers ---

function openAddCompanionModal() {
    document.getElementById("companion-modal-title").textContent = "Add Party Companion / Pet";
    document.getElementById("companion-edit-id").value = "";
    document.getElementById("companion-edit-name").value = "";
    document.getElementById("companion-edit-statsheet").value = "";
    document.getElementById("delete-companion-btn").style.display = "none";
    document.getElementById("companion-edit-modal").classList.add("active");
}

function openCompanionEditorModal(c) {
    document.getElementById("companion-modal-title").textContent = `Edit Companion: ${c.name}`;
    document.getElementById("companion-edit-id").value = c.id || "";
    document.getElementById("companion-edit-name").value = c.name || "";
    document.getElementById("companion-edit-statsheet").value = c.stat_sheet || "";
    document.getElementById("delete-companion-btn").style.display = "block";
    document.getElementById("companion-edit-modal").classList.add("active");
}

async function saveCompanionFromModal() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const companionId = document.getElementById("companion-edit-id").value;
    const name = document.getElementById("companion-edit-name").value.trim();
    const statSheet = document.getElementById("companion-edit-statsheet").value.trim();

    if (!name) return alert("Companion name is required.");

    const payload = {
        campaign_id: currentCampaignId,
        name: name,
        stat_sheet: statSheet
    };

    const saveBtn = document.getElementById("save-companion-edit-btn");
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving...";

    try {
        let res;
        if (companionId) {
            res = await fetch(`/api/mechanics/companions/${companionId}`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        } else {
            res = await fetch("/api/mechanics/companions", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });
        }

        if (!res.ok) {
            const err = await res.json();
            return alert(err.detail || "Failed to save companion.");
        }

        document.getElementById("companion-edit-modal").classList.remove("active");
        loadCampaignMemory(currentCampaignId);
    } catch (err) {
        console.error("Save companion error:", err);
        alert("Error saving companion.");
    } finally {
        saveBtn.disabled = false;
        saveBtn.textContent = "Save Companion";
    }
}

async function deleteCompanionFromModal() {
    const companionId = document.getElementById("companion-edit-id").value;
    if (!companionId) return;
    const name = document.getElementById("companion-edit-name").value;

    if (!confirm(`Are you sure you want to delete companion '${name}'?`)) return;

    try {
        const res = await fetch(`/api/mechanics/companions/${companionId}`, { method: "DELETE" });
        if (res.ok) {
            document.getElementById("companion-edit-modal").classList.remove("active");
            loadCampaignMemory(currentCampaignId);
        } else {
            alert("Failed to delete companion.");
        }
    } catch (err) {
        console.error("Delete companion error:", err);
        alert("Failed to delete companion.");
    }
}

// --- Audio & Discord Speaker-to-Character Auto-Recap Handlers ---

let selectedSessionAudioFile = null;
let activeWhisperPollTimer = null;
let isAudioModuleInstalled = false;

async function checkAudioModuleStatus() {
    const banner = document.getElementById("audio-module-banner");
    const statusText = document.getElementById("audio-module-status-text");
    const installBtn = document.getElementById("install-audio-module-btn");
    const startWhisperBtn = document.getElementById("start-whisper-btn");
    if (!banner || !statusText) return;

    try {
        const res = await fetch("/api/ingest/audio-module-status");
        const data = await res.json();
        isAudioModuleInstalled = !!data.installed;

        if (data.installed) {
            const modelHint = data.recommended_model ? `, model: ${escapeHtml(String(data.recommended_model))}` : "";
            banner.style.display = "flex";
            banner.style.background = "rgba(46, 204, 113, 0.08)";
            banner.style.borderColor = "var(--accent-green)";
            if (data.device === "cuda") {
                statusText.innerHTML = `⚡ <strong>Hardware Accelerated:</strong> NVIDIA GPU (CUDA active${modelHint}, ~10–15m ETA).`;
                statusText.style.color = "var(--accent-green)";
            } else {
                statusText.innerHTML = `⚡ <strong>CPU Safe Mode:</strong> Low-resource background mode (${data.recommended_threads} threads${modelHint}, ~2–4h ETA, leaves system smooth).`;
                statusText.style.color = "var(--accent-gold)";
            }
            if (installBtn) installBtn.style.display = "none";
            if (startWhisperBtn && selectedSessionAudioFile) {
                startWhisperBtn.disabled = false;
            }
        } else if (data.is_installing) {
            banner.style.display = "flex";
            banner.style.background = "rgba(212, 175, 55, 0.12)";
            banner.style.borderColor = "var(--accent-gold)";
            statusText.innerHTML = `⏳ <strong>Installing Audio Module:</strong> Downloading packages in background...`;
            statusText.style.color = "var(--accent-gold)";
            if (installBtn) {
                installBtn.style.display = "inline-block";
                installBtn.disabled = true;
                installBtn.textContent = "Installing...";
            }
            setTimeout(checkAudioModuleStatus, 4000);
        } else {
            banner.style.display = "flex";
            if (data.install_error) {
                banner.style.background = "rgba(231, 76, 60, 0.12)";
                banner.style.borderColor = "#e74c3c";
                statusText.innerHTML = `⚠️ <strong>Audio module install failed:</strong> ${escapeHtml(String(data.install_error))}`;
                statusText.style.color = "#f5b7b1";
            } else {
                banner.style.background = "rgba(255, 255, 255, 0.03)";
                banner.style.borderColor = "var(--border-color)";
                statusText.innerHTML = `📦 <strong>Optional Add-On:</strong> Audio module (Whisper + FFmpeg) not installed. Core app is fully functional without it.`;
                statusText.style.color = "var(--color-text-muted)";
            }
            if (installBtn) {
                installBtn.style.display = "inline-block";
                installBtn.disabled = false;
                installBtn.textContent = data.install_error ? "Retry Install" : "Install Audio Module";
                installBtn.onclick = async () => {
                    installBtn.disabled = true;
                    installBtn.textContent = "Starting install...";
                    try {
                        const installRes = await fetch("/api/ingest/install-audio-module", { method: "POST" });
                        const installPayload = await installRes.json().catch(() => ({}));
                        if (!installRes.ok || installPayload.success === false) {
                            await checkAudioModuleStatus();
                            return;
                        }
                        checkAudioModuleStatus();
                    } catch (e) {
                        console.error("Install trigger error:", e);
                        await checkAudioModuleStatus();
                    }
                };
            }
            if (startWhisperBtn) {
                startWhisperBtn.disabled = true;
                startWhisperBtn.title = "Please install the audio module first.";
            }
        }
    } catch (e) {
        console.warn("Failed to check audio module status:", e);
    }
}

function initAudioRecapHandlers() {
    const toggleMatrixBtn = document.getElementById("toggle-speaker-matrix-btn");
    const matrixContainer = document.getElementById("speaker-matrix-container");
    const addRowBtn = document.getElementById("add-speaker-mapping-row-btn");
    const saveMappingsBtn = document.getElementById("save-speaker-mappings-btn");
    
    const selectAudioBtn = document.getElementById("upload-session-audio-btn");
    const audioInput = document.getElementById("session-audio-input");
    const startWhisperBtn = document.getElementById("start-whisper-btn");

    checkAudioModuleStatus();

    if (toggleMatrixBtn && matrixContainer) {
        toggleMatrixBtn.addEventListener("click", () => {
            if (matrixContainer.style.display === "none") {
                matrixContainer.style.display = "block";
                populateSpeakerMappingRows();
            } else {
                matrixContainer.style.display = "none";
            }
        });
    }

    if (addRowBtn) {
        addRowBtn.addEventListener("click", () => {
            appendSpeakerMappingRow("@User", "");
        });
    }

    if (saveMappingsBtn) {
        saveMappingsBtn.addEventListener("click", saveSpeakerMappings);
    }

    if (selectAudioBtn && audioInput) {
        selectAudioBtn.addEventListener("click", () => audioInput.click());
        audioInput.addEventListener("change", async (e) => {
            if (e.target.files && e.target.files[0]) {
                selectedSessionAudioFile = e.target.files[0];
                const display = document.getElementById("audio-file-name-display");
                const fname = selectedSessionAudioFile.name;
                const fsizeMB = (selectedSessionAudioFile.size / (1024 * 1024)).toFixed(1);

                if (fname.toLowerCase().endsWith(".zip")) {
                    if (display) {
                        display.textContent = `Selected: ${fname} (${fsizeMB} MB) - Inspecting Craig tracks...`;
                        display.style.color = "var(--accent-gold)";
                    }

                    const inspectForm = new FormData();
                    inspectForm.append("audio_file", selectedSessionAudioFile);
                    try {
                        const res = await fetch("/api/ingest/inspect-craig-zip", {
                            method: "POST",
                            body: inspectForm
                        });
                        const data = await res.json();
                        if (data.success && data.detected_handles && data.detected_handles.length > 0) {
                            if (matrixContainer) matrixContainer.style.display = "block";
                            await populateSpeakerMappingRows(data.detected_handles);
                            if (display) {
                                display.textContent = `Selected: ${fname} (${fsizeMB} MB) [Craig Tracks: ${data.detected_handles.join(", ")}]`;
                                display.style.color = "var(--accent-green)";
                            }
                        } else if (display) {
                            display.textContent = `Selected: ${fname} (${fsizeMB} MB)`;
                            display.style.color = "var(--accent-green)";
                        }
                    } catch (err) {
                        console.error("Inspect Craig zip error:", err);
                        if (display) {
                            display.textContent = `Selected: ${fname} (${fsizeMB} MB)`;
                            display.style.color = "var(--accent-green)";
                        }
                    }
                } else if (display) {
                    display.textContent = `Selected: ${fname} (${fsizeMB} MB)`;
                    display.style.color = "var(--accent-green)";
                }

                if (startWhisperBtn) {
                    startWhisperBtn.disabled = !isAudioModuleInstalled;
                }
            }
        });
    }

    if (startWhisperBtn) {
        startWhisperBtn.addEventListener("click", handleStartAudioTranscription);
    }

    initDiscordBotHandlers();
}


function initDiscordBotHandlers() {
    const joinBtn = document.getElementById("discord-bot-join-btn");
    const leaveBtn = document.getElementById("discord-bot-leave-btn");
    const startRecBtn = document.getElementById("discord-bot-start-record-btn");
    const stopRecBtn = document.getElementById("discord-bot-stop-record-btn");
    const badge = document.getElementById("discord-bot-status-badge");

    if (joinBtn) {
        joinBtn.addEventListener("click", async () => {
            const channelId = document.getElementById("discord-channel-id-input")?.value.trim();
            if (!channelId) return alert("Please enter a Discord Voice Channel ID.");

            joinBtn.disabled = true;
            joinBtn.textContent = "Connecting...";

            try {
                const res = await fetch("/api/discord/join-channel", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ campaign_id: currentCampaignId, channel_id: channelId })
                });
                const data = await res.json();
                if (data.success) {
                    if (badge) {
                        badge.textContent = `Status: In Channel (${channelId})`;
                        badge.style.color = "var(--accent-green)";
                    }
                    joinBtn.disabled = true;
                    if (leaveBtn) leaveBtn.disabled = false;
                    if (startRecBtn) startRecBtn.disabled = false;

                    populateSpeakerMappingRows(data.connected_users || []);
                } else {
                    alert(data.message || "Failed to join Discord voice channel.");
                    joinBtn.disabled = false;
                }
            } catch (err) {
                console.error("Join channel error:", err);
                alert("Failed to connect Discord bot. Ensure DISCORD_BOT_TOKEN is set in your environment.");
                joinBtn.disabled = false;
            } finally {
                joinBtn.textContent = "Join Channel";
            }
        });
    }

    if (leaveBtn) {
        leaveBtn.addEventListener("click", async () => {
            leaveBtn.disabled = true;
            try {
                await fetch("/api/discord/leave-channel", { method: "POST" });
                if (badge) {
                    badge.textContent = "Status: Disconnected";
                    badge.style.color = "var(--color-text-muted)";
                }
                if (joinBtn) joinBtn.disabled = false;
                if (startRecBtn) startRecBtn.disabled = true;
                if (stopRecBtn) stopRecBtn.disabled = true;
            } catch (err) {
                console.error("Leave channel error:", err);
            } finally {
                leaveBtn.disabled = false;
            }
        });
    }

    if (startRecBtn) {
        startRecBtn.addEventListener("click", async () => {
            startRecBtn.disabled = true;
            try {
                const res = await fetch("/api/discord/start-recording", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ campaign_id: currentCampaignId })
                });
                const data = await res.json();
                if (data.success) {
                    if (badge) {
                        badge.textContent = "Status: 🔴 RECORDING LIVE";
                        badge.style.color = "var(--accent-red)";
                    }
                    if (stopRecBtn) stopRecBtn.disabled = false;
                } else {
                    alert(data.message || "Failed to start recording.");
                    startRecBtn.disabled = false;
                }
            } catch (err) {
                console.error("Start recording error:", err);
                startRecBtn.disabled = false;
            }
        });
    }

    if (stopRecBtn) {
        stopRecBtn.addEventListener("click", async () => {
            stopRecBtn.disabled = true;
            const sessNum = document.getElementById("session-num")?.value.trim() || "1";

            try {
                const res = await fetch("/api/discord/stop-recording", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ campaign_id: currentCampaignId, session_number: sessNum })
                });
                const data = await res.json();
                if (data.success) {
                    if (badge) {
                        badge.textContent = "Status: Audio Saved (Pending Processing)";
                        badge.style.color = "var(--accent-gold)";
                    }
                    const processBtn = document.getElementById("process-discord-recording-btn");
                    if (processBtn) {
                        processBtn.style.display = "inline-block";
                        processBtn.disabled = false;
                        processBtn.textContent = "⚙️ Process Last Recording Data";
                    }
                    alert(`Session recording saved! Click "⚙️ Process Last Recording Data" to run per-user decoding & Whisper transcription.`);
                    if (startRecBtn) startRecBtn.disabled = false;
                } else {
                    alert(data.message || "Failed to stop recording.");
                    stopRecBtn.disabled = false;
                }
            } catch (err) {
                console.error("Stop recording error:", err);
                stopRecBtn.disabled = false;
            }
        });
    }

    const processRecBtn = document.getElementById("process-discord-recording-btn");
    if (processRecBtn) {
        processRecBtn.addEventListener("click", async () => {
            if (!currentCampaignId) return alert("Select an active campaign first.");
            processRecBtn.disabled = true;
            processRecBtn.textContent = "⚙️ Processing Audio Data...";

            const sessNum = document.getElementById("session-num")?.value.trim() || "1";

            try {
                const res = await fetch("/api/discord/process-last-recording", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ campaign_id: currentCampaignId, session_number: sessNum })
                });
                const data = await res.json();
                if (data.success) {
                    if (badge) {
                        badge.textContent = "Status: Transcribing Per-User Audio...";
                        badge.style.color = "var(--accent-gold)";
                    }
                    processRecBtn.style.display = "none";
                    alert(`Started per-user decoding and Whisper background transcription for Session ${data.session_number || sessNum}.`);
                    if (data.session_log_id) {
                        pollTranscriptionStatus(data.session_log_id);
                    }
                } else {
                    alert(data.message || "Failed to process recording data.");
                    processRecBtn.disabled = false;
                    processRecBtn.textContent = "⚙️ Process Last Recording Data";
                }
            } catch (err) {
                console.error("Process recording error:", err);
                alert("Error starting audio processing: " + err.message);
                processRecBtn.disabled = false;
                processRecBtn.textContent = "⚙️ Process Last Recording Data";
            }
        });
    }

    // Channel ID input change listener to keep Join button active
    const channelIdInput = document.getElementById("discord-channel-id-input");
    if (channelIdInput && joinBtn) {
        channelIdInput.addEventListener("input", () => {
            joinBtn.disabled = false;
        });
    }

    // Save Token Handler
    const saveTokenBtn = document.getElementById("save-discord-token-btn");
    if (saveTokenBtn) {
        saveTokenBtn.addEventListener("click", async () => {
            const tokenInput = document.getElementById("discord-bot-token-input");
            const token = tokenInput?.value.trim();
            if (!token) return alert("Please enter a Discord Bot Token.");

            saveTokenBtn.disabled = true;
            saveTokenBtn.textContent = "Saving...";

            try {
                const res = await fetch(`/api/discord/${currentCampaignId}/save-token`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ token: token })
                });
                const data = await res.json();
                if (data.success) {
                    alert("Discord Bot Token saved successfully!");
                    if (tokenInput) {
                        tokenInput.value = "";
                        tokenInput.placeholder = "Token Configured (Paste to update)";
                    }
                    if (joinBtn) joinBtn.disabled = false;
                } else {
                    alert(data.detail || data.message || "Failed to save Discord bot token.");
                }
            } catch (err) {
                console.error("Save token error:", err);
                alert("Error saving Discord bot token.");
            } finally {
                saveTokenBtn.disabled = false;
                saveTokenBtn.textContent = "Save Token";
            }
        });
    }

    // Guide Modal Handlers
    const openGuideBtn = document.getElementById("open-discord-guide-btn");
    const closeGuideX = document.getElementById("close-discord-guide-x");
    const closeGuideBtn = document.getElementById("close-discord-guide-btn");
    const guideModal = document.getElementById("discord-guide-modal");

    if (openGuideBtn && guideModal) {
        openGuideBtn.addEventListener("click", () => guideModal.classList.add("active"));
    }
    if (closeGuideX && guideModal) {
        closeGuideX.addEventListener("click", () => guideModal.classList.remove("active"));
    }
    if (closeGuideBtn && guideModal) {
        closeGuideBtn.addEventListener("click", () => guideModal.classList.remove("active"));
    }

    // CraigBot Guide Modal Handlers
    const openCraigGuideBtn = document.getElementById("open-craig-guide-btn");
    const closeCraigGuideX = document.getElementById("close-craig-guide-x");
    const closeCraigGuideBtn = document.getElementById("close-craig-guide-btn");
    const craigGuideModal = document.getElementById("craig-guide-modal");

    if (openCraigGuideBtn && craigGuideModal) {
        openCraigGuideBtn.addEventListener("click", () => craigGuideModal.classList.add("active"));
    }
    if (closeCraigGuideX && craigGuideModal) {
        closeCraigGuideX.addEventListener("click", () => craigGuideModal.classList.remove("active"));
    }
    if (closeCraigGuideBtn && craigGuideModal) {
        closeCraigGuideBtn.addEventListener("click", () => craigGuideModal.classList.remove("active"));
    }

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && window.ModalManager?.closeTopmost) {
            window.ModalManager.closeTopmost();
        }
    });

    // Check bot status
    if (currentCampaignId) {
    fetch(`/api/discord/${currentCampaignId}/status`).then(r => r.json()).then(data => {
        const tokenInput = document.getElementById("discord-bot-token-input");
        const channelInput = document.getElementById("discord-channel-id-input");
        if (data.has_token && tokenInput) {
            tokenInput.placeholder = "Token Configured (Paste to update)";
        }
        const processBtn = document.getElementById("process-discord-recording-btn");
        if (data.has_pending_recording) {
            if (processBtn) {
                processBtn.style.display = "inline-block";
                processBtn.disabled = false;
                processBtn.textContent = "⚙️ Process Last Recording Data";
            }
        } else if (processBtn) {
            processBtn.style.display = "none";
        }

        if (data.is_connected && data.channel_id) {
            if (badge) {
                badge.textContent = data.is_recording ? "Status: 🔴 RECORDING LIVE" : (data.has_pending_recording ? "Status: Audio Saved (Pending Processing)" : `Status: In Channel (${data.channel_id})`);
                badge.style.color = data.is_recording ? "var(--accent-red)" : (data.has_pending_recording ? "var(--accent-gold)" : "var(--accent-green)");
            }
            if (channelInput) channelInput.value = data.channel_id;
            if (joinBtn) joinBtn.disabled = true;
            if (leaveBtn) leaveBtn.disabled = false;
            if (startRecBtn) startRecBtn.disabled = false;
            if (stopRecBtn) stopRecBtn.disabled = !data.is_recording;

            populateSpeakerMappingRows(data.connected_users || []);
        }
    }).catch(e => console.log("Bot status check failed:", e));
    }
}

async function populateSpeakerMappingRows(connectedUsers = []) {
    const rowsContainer = document.getElementById("speaker-mapping-rows");
    if (!rowsContainer) return;

    // If connectedUsers list empty, fetch status to get live voice members
    if (!connectedUsers || connectedUsers.length === 0) {
        try {
            const sRes = await fetch(`/api/discord/${currentCampaignId}/status`);
            if (sRes.ok) {
                const sData = await sRes.json();
                if (sData.connected_users) connectedUsers = sData.connected_users;
            }
        } catch (e) {
            console.log("Status fetch error in speaker mapping:", e);
        }
    }

    rowsContainer.innerHTML = "";

    let players = [];
    let savedMappings = {};

    if (currentCampaignId) {
        try {
            const [pRes, mRes] = await Promise.all([
                fetch(`/api/mechanics/players/${currentCampaignId}`),
                fetch(`/api/ingest/speaker-mappings/${currentCampaignId}`)
            ]);
            if (pRes.ok) players = await pRes.json();
            if (mRes.ok) {
                const mData = await mRes.json();
                savedMappings = mData.speaker_mappings || {};
            }
        } catch (e) {
            console.error("Error fetching mapping data:", e);
        }
    }

    const addedHandles = new Set();
    const normalizeHandle = (h) => (h || "").trim().toLowerCase().replace(/^@/, "").replace(/\s*\(.*\)$/, "");

    // Helper to find saved mapping case-insensitively
    const getSavedMapping = (handle) => {
        if (!savedMappings) return null;
        const norm = normalizeHandle(handle);
        for (const k of Object.keys(savedMappings)) {
            if (normalizeHandle(k) === norm) return savedMappings[k];
        }
        return null;
    };

    // Collect all characters currently assigned to a real custom handle in savedMappings
    const assignedCharacters = new Set();
    if (savedMappings && typeof savedMappings === "object") {
        Object.entries(savedMappings).forEach(([h, charName]) => {
            if (charName && charName !== "DM" && charName !== "IGNORE") {
                // If the handle is different from the character name itself, consider this character assigned
                if (normalizeHandle(h) !== normalizeHandle(charName)) {
                    assignedCharacters.add(normalizeHandle(charName));
                }
            }
        });
    }

    // 1. Add connected voice channel members dynamically
    if (connectedUsers && connectedUsers.length > 0) {
        connectedUsers.forEach(u => {
            const handle = u.startsWith("@") ? u : `@${u}`;
            addedHandles.add(normalizeHandle(handle));

            const saved = getSavedMapping(handle);
            if (saved) {
                appendSpeakerMappingRow(handle, saved, players);
                if (saved !== "DM" && saved !== "IGNORE") assignedCharacters.add(normalizeHandle(saved));
            } else {
                const match = players.find(p => 
                    (p.discord_handle && normalizeHandle(p.discord_handle) === normalizeHandle(handle)) ||
                    (p.character_name && normalizeHandle(p.character_name) === normalizeHandle(handle))
                );
                const assigned = match ? match.character_name : "";
                appendSpeakerMappingRow(handle, assigned, players);
                if (assigned && assigned !== "DM" && assigned !== "IGNORE") assignedCharacters.add(normalizeHandle(assigned));
            }
        });
    }

    // 2. Add saved custom handle mappings from database (e.g. @lhstalker -> Cookie)
    if (savedMappings && typeof savedMappings === "object") {
        Object.keys(savedMappings).forEach(handle => {
            if (handle && !addedHandles.has(normalizeHandle(handle))) {
                const mappedChar = savedMappings[handle];
                // Suppress generic helper rows (like @Cookie -> Cookie) if character is assigned to a real custom handle
                if (normalizeHandle(handle) === normalizeHandle(mappedChar) && assignedCharacters.has(normalizeHandle(mappedChar))) {
                    return;
                }
                addedHandles.add(normalizeHandle(handle));
                appendSpeakerMappingRow(handle, mappedChar, players);
            }
        });
    }

    // 3. Add default helper rows ONLY for unassigned player characters
    if (players.length > 0) {
        players.forEach(p => {
            const handle = p.discord_handle || `@${p.character_name}`;
            const normChar = normalizeHandle(p.character_name);
            if (!addedHandles.has(normalizeHandle(handle)) && !assignedCharacters.has(normChar)) {
                addedHandles.add(normalizeHandle(handle));
                const saved = getSavedMapping(handle) || p.character_name;
                appendSpeakerMappingRow(handle, saved, players);
            }
        });
    } else if (!connectedUsers || connectedUsers.length === 0) {
        const h1 = getSavedMapping("@GM");
        const h2 = getSavedMapping("@Player1");
        if (h1) appendSpeakerMappingRow("@GM", h1, players);
        if (h2) appendSpeakerMappingRow("@Player1", h2, players);
    }

    // Check if any real handle is assigned as DM
    let hasAssignedDm = false;
    const allSelects = rowsContainer.querySelectorAll(".speaker-char-select");
    allSelects.forEach(sel => {
        if (sel.value === "DM") hasAssignedDm = true;
    });

    // 4. Only add generic @DM / @Spectator helper rows if unassigned
    if (!hasAssignedDm && !addedHandles.has(normalizeHandle("dm"))) {
        const dmSaved = getSavedMapping("@DM");
        if (!dmSaved || dmSaved === "DM") {
            appendSpeakerMappingRow("@DM", "DM", players);
        }
    }
    if (!addedHandles.has(normalizeHandle("spectator"))) {
        appendSpeakerMappingRow("@Spectator", getSavedMapping("@Spectator") || "IGNORE", players);
    }
}

function appendSpeakerMappingRow(speakerHandle = "@User", assignedChar = "", players = []) {
    const rowsContainer = document.getElementById("speaker-mapping-rows");
    if (!rowsContainer) return;

    const row = document.createElement("div");
    row.className = "speaker-mapping-row";
    row.style.cssText = "display: flex; gap: 6px; align-items: center;";

    // Build select dropdown options
    let optionsHtml = `<option value="DM" ${assignedChar === "DM" ? "selected" : ""}>👑 DM (Dungeon Master)</option>`;
    optionsHtml += `<option value="IGNORE" ${assignedChar === "IGNORE" ? "selected" : ""}>🚫 IGNORE (Spectator / Listener)</option>`;

    let matchedOption = (assignedChar === "DM" || assignedChar === "IGNORE");

    if (players && players.length > 0) {
        optionsHtml += `<optgroup label="Party Characters">`;
        players.forEach(p => {
            const isSel = (assignedChar && assignedChar.toLowerCase() === p.character_name.toLowerCase());
            if (isSel) matchedOption = true;
            optionsHtml += `<option value="${escapeHtml(p.character_name)}" ${isSel ? "selected" : ""}>⚔️ ${escapeHtml(p.character_name)}</option>`;
        });
        optionsHtml += `</optgroup>`;
    }

    // If custom name not in dropdown, add it
    if (assignedChar && !matchedOption) {
        optionsHtml += `<option value="${escapeHtml(assignedChar)}" selected>✍️ ${escapeHtml(assignedChar)}</option>`;
    }

    row.innerHTML = `
        <input type="text" class="speaker-handle-input" value="${escapeHtml(speakerHandle)}" placeholder="@DiscordUser" style="flex: 1; font-size: 0.7rem; padding: 3px 6px; background: var(--bg-darker); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;">
        <span style="font-size: 0.7rem; color: var(--color-text-muted);">➜</span>
        <select class="speaker-char-select" style="flex: 1; font-size: 0.7rem; padding: 3px 6px; background: var(--bg-darker); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px;">
            ${optionsHtml}
        </select>
        <button type="button" class="remove-speaker-row-btn" style="font-size: 0.65rem; color: var(--accent-red); background: transparent; border: none; cursor: pointer;">&times;</button>
    `;

    row.querySelector(".remove-speaker-row-btn").addEventListener("click", () => row.remove());
    rowsContainer.appendChild(row);
}

async function saveSpeakerMappings() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const rows = document.querySelectorAll("#speaker-mapping-rows .speaker-mapping-row");
    const mappings = {};

    rows.forEach(r => {
        const h = r.querySelector(".speaker-handle-input")?.value.trim();
        const c = r.querySelector(".speaker-char-select")?.value.trim() || r.querySelector(".speaker-char-input")?.value.trim();
        if (h && c) {
            mappings[h] = c;
        }
    });

    try {
        const res = await fetch("/api/ingest/save-speaker-mappings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ campaign_id: currentCampaignId, speaker_mappings: mappings })
        });
        const data = await res.json();
        if (data.success) {
            alert("Discord speaker mappings saved successfully!");
            loadCampaignMemory(currentCampaignId);
        }
    } catch (err) {
        console.error("Save speaker mappings error:", err);
        alert("Failed to save speaker mappings.");
    }
}

async function handleStartAudioTranscription() {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    if (!selectedSessionAudioFile) return alert("Please select an audio file first.");

    const sessNum = document.getElementById("session-num")?.value.trim() || "1";
    const btn = document.getElementById("start-whisper-btn");
    btn.disabled = true;
    btn.textContent = "Uploading Audio...";

    const progressBox = document.getElementById("transcription-progress-box");
    const statusText = document.getElementById("transcription-status-text");
    const percentageText = document.getElementById("transcription-percentage");
    const progressBar = document.getElementById("transcription-progress-bar");

    if (progressBox) progressBox.style.display = "block";
    if (statusText) statusText.textContent = "Uploading audio file to server...";
    if (progressBar) progressBar.style.width = "5%";

    const formData = new FormData();
    formData.append("campaign_id", currentCampaignId);
    formData.append("session_number", sessNum);
    formData.append("audio_file", selectedSessionAudioFile);
    
    const recapEl = document.getElementById("recap-directive");
    const titleEl = document.getElementById("title-directive");
    const recapDirective = (recapEl ? recapEl.value.trim() : "") || (titleEl ? titleEl.value.trim() : "") || "Theatrical narrative continuity focusing on dramatic weight with zero mechanics, and 10 strong titles capturing pivotal events.";
    formData.append("recap_directive", recapDirective);

    try {
        const res = await fetch("/api/ingest/start-audio-transcription", {
            method: "POST",
            body: formData
        });
        const data = await res.json();
        if (!data.success) throw new Error(data.detail || "Audio upload failed");

        btn.textContent = "⚡ Transcribing in Background...";
        if (statusText) statusText.textContent = "Low-resource Whisper transcription running in background...";
        if (progressBar) progressBar.style.width = "15%";

        pollTranscriptionStatus(data.session_log_id);

    } catch (err) {
        console.error("Start transcription error:", err);
        alert("Failed to start audio transcription: " + err.message);
        btn.disabled = false;
        btn.textContent = "⚡ Start Low-Resource Whisper";
    }
}

function pollTranscriptionStatus(sessionLogId) {
    if (activeWhisperPollTimer) clearInterval(activeWhisperPollTimer);

    const statusText = document.getElementById("transcription-status-text");
    const percentageText = document.getElementById("transcription-percentage");
    const progressBar = document.getElementById("transcription-progress-bar");
    const btn = document.getElementById("start-whisper-btn");

    activeWhisperPollTimer = setInterval(async () => {
        try {
            const res = await fetch(`/api/ingest/transcription-status/${sessionLogId}`);
            if (!res.ok) return;
            const data = await res.json();

            const prog = data.transcription_progress || 0;
            if (percentageText) percentageText.textContent = `${prog}%`;
            if (progressBar) progressBar.style.width = `${prog}%`;

            if (data.transcription_status === "completed") {
                clearInterval(activeWhisperPollTimer);
                if (statusText) statusText.textContent = "✅ Transcription complete! Editable draft created in Session Logs.";
                if (btn) {
                    btn.disabled = false;
                    btn.textContent = "⚡ Start Low-Resource Whisper";
                }
                if (currentCampaignId) {
                    populateSessionEditorDropdown(currentCampaignId);
                    loadCampaignMemory(currentCampaignId);
                    checkPendingLoreProposals(currentCampaignId);
                }
                alert(`Session ${data.session_number} audio transcribed! A draft session log has been added for your review.`);
            } else if (data.transcription_status === "failed") {
                clearInterval(activeWhisperPollTimer);
                if (statusText) statusText.textContent = "❌ Transcription failed.";
                if (btn) {
                    btn.disabled = false;
                    btn.textContent = "⚡ Start Low-Resource Whisper";
                }
            }
        } catch (err) {
            console.error("Poll transcription error:", err);
        }
    }, 3000);
}

// Initialize audio handlers when document is ready
document.addEventListener("DOMContentLoaded", () => {
    setTimeout(() => {
        initAudioRecapHandlers();
    }, 500);
});

function renderWorldMapPreview(mapUrl, extractedData = {}) {
    const synthBtn = document.getElementById("synth-map-notes-btn");
    if (synthBtn) {
        synthBtn.style.display = hasJustUploadedMap ? "inline-block" : "none";
    }
    const statusText = document.getElementById("world-map-status-text");
    const previewContainer = document.getElementById("world-map-preview-container");
    const previewImg = document.getElementById("world-map-preview-img");
    const jsonBox = document.getElementById("extracted-map-data-box");
    const jsonPre = document.getElementById("extracted-map-json");
    const coreBadge = document.getElementById("world-map-core-memory-badge");

    if (mapUrl) {
        if (statusText) statusText.textContent = "World Map Active";
        if (previewImg) previewImg.src = mapUrl;
        if (previewContainer) previewContainer.style.display = "block";
    } else {
        if (statusText) statusText.textContent = "No map uploaded";
        if (previewContainer) previewContainer.style.display = "none";
    }

    const hasLabels = extractedData && typeof extractedData === "object" && Object.keys(extractedData).length > 0 &&
        (extractedData.cities_and_settlements?.length || extractedData.regions_and_territories?.length || extractedData.landmarks_and_poi?.length || extractedData.geographical_features?.length || extractedData.map_notes);

    if (hasLabels) {
        if (jsonPre) jsonPre.textContent = JSON.stringify(extractedData, null, 2);
        if (jsonBox) jsonBox.style.display = "block";
        if (coreBadge) {
            coreBadge.style.display = "inline-flex";
            const cCount = extractedData.cities_and_settlements?.length || 0;
            const rCount = extractedData.regions_and_territories?.length || 0;
            const pCount = extractedData.landmarks_and_poi?.length || 0;
            coreBadge.title = `★ Tier 1 Core Memory: All ${cCount} settlements, ${rCount} regions, and ${pCount} landmarks from this map are permanently grounded in Tier 1 Core Memory across chat, Faster-Whisper audio transcription, and session recaps.`;
        }
    } else {
        if (jsonBox) jsonBox.style.display = "none";
        if (coreBadge) coreBadge.style.display = "none";
    }
}

async function handleWorldMapUpload(e) {
    if (!currentCampaignId) return alert("Select an active campaign first.");
    const file = e.target.files[0];
    if (!file) return;

    const statusText = document.getElementById("world-map-status-text");

    if (statusText) statusText.textContent = "Uploading map...";

    const formData = new FormData();
    formData.append("file", file);

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/world-map`, {
            method: "POST",
            body: formData
        });
        const data = await res.json();
        if (data.success && data.world_map_url) {
            const select = document.getElementById("campaign-select");
            const option = select?.options[select.selectedIndex];
            if (option) {
                option.setAttribute("data-map", data.world_map_url);
                option.setAttribute("data-extracted-map", JSON.stringify(data.extracted_map_data || {}));
            }
            hasJustUploadedMap = true;
            renderWorldMapPreview(data.world_map_url, data.extracted_map_data || {});
            alert("World Map uploaded and scanned successfully!");
        } else {
            if (statusText) statusText.textContent = "Upload failed";
            alert(data.detail || "Failed to upload world map.");
        }
    } catch (err) {
        console.error("World map upload error:", err);
        if (statusText) statusText.textContent = "Upload error";
        alert("Failed to upload world map file.");
    }
}

// Edit Extracted Map Data Handlers
document.addEventListener("DOMContentLoaded", () => {
    const editBtn = document.getElementById("edit-extracted-map-btn");
    const saveBtn = document.getElementById("save-extracted-map-btn");
    const cancelBtn = document.getElementById("cancel-edit-map-btn");
    const jsonPre = document.getElementById("extracted-map-json");
    const editTextarea = document.getElementById("extracted-map-edit-textarea");
    const saveRow = document.getElementById("save-extracted-map-row");

    if (editBtn) {
        editBtn.addEventListener("click", () => {
            if (editTextarea && jsonPre && saveRow) {
                editTextarea.value = jsonPre.textContent;
                jsonPre.style.display = "none";
                editBtn.style.display = "none";
                editTextarea.style.display = "block";
                saveRow.style.display = "flex";
            }
        });
    }

    if (cancelBtn) {
        cancelBtn.addEventListener("click", () => {
            if (editTextarea && jsonPre && saveRow && editBtn) {
                editTextarea.style.display = "none";
                saveRow.style.display = "none";
                jsonPre.style.display = "block";
                editBtn.style.display = "inline-block";
            }
        });
    }

    if (saveBtn) {
        saveBtn.addEventListener("click", async () => {
            if (!currentCampaignId) return alert("Select an active campaign first.");
            const textVal = editTextarea?.value.trim() || "";
            let parsedJson = {};
            try {
                parsedJson = JSON.parse(textVal);
            } catch (err) {
                return alert("Invalid JSON format! Please check syntax before saving.");
            }

            saveBtn.disabled = true;
            saveBtn.textContent = "Saving...";

            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/world-map-data`, {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ extracted_map_data: parsedJson })
                });
                const data = await res.json();
                if (data.success) {
                    const select = document.getElementById("campaign-select");
                    const option = select?.options[select.selectedIndex];
                    if (option) {
                        option.setAttribute("data-extracted-map", JSON.stringify(data.extracted_map_data || {}));
                    }
                    renderWorldMapPreview(option?.getAttribute("data-map") || "", data.extracted_map_data);
                    if (editTextarea && jsonPre && saveRow && editBtn) {
                        editTextarea.style.display = "none";
                        saveRow.style.display = "none";
                        jsonPre.style.display = "block";
                        editBtn.style.display = "inline-block";
                    }
                    alert("Map place names updated and saved to campaign memory!");
                } else {
                    alert(data.detail || "Failed to update map data.");
                }
            } catch (err) {
                console.error("Save map data error:", err);
                alert("Error saving map data: " + err.message);
            } finally {
                saveBtn.disabled = false;
                saveBtn.textContent = "Save Map Names";
            }
        });
    }

    const synthBtn = document.getElementById("synth-map-notes-btn");
    if (synthBtn) {
        synthBtn.addEventListener("click", async () => {
            if (!currentCampaignId) return alert("Select an active campaign first.");
            synthBtn.disabled = true;
            synthBtn.textContent = "✨ Synthesizing...";

            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/regenerate-map-notes`, {
                    method: "POST"
                });
                const data = await res.json();
                if (data.success && data.extracted_map_data) {
                    const select = document.getElementById("campaign-select");
                    const option = select?.options[select.selectedIndex];
                    if (option) {
                        option.setAttribute("data-extracted-map", JSON.stringify(data.extracted_map_data || {}));
                    }
                    renderWorldMapPreview(option?.getAttribute("data-map") || "", data.extracted_map_data);
                    alert("Synthesized map notes using verified place names and session recaps!");
                    hasJustUploadedMap = false;
                    if (synthBtn) synthBtn.style.display = "none";
                } else {
                    alert(data.detail || "Failed to synthesize map notes.");
                }
            } catch (err) {
                console.error("Synthesize map notes error:", err);
                alert("Error synthesizing map notes: " + err.message);
            } finally {
                synthBtn.disabled = false;
                synthBtn.textContent = "✨ Synthesize Notes";
            }
        });
    }
});



let recapDirectiveSyncTimer = null;

function syncRecapDirectiveToBackend(campaignId, directiveValue, immediate = false) {
    if (!campaignId || !directiveValue) return;
    if (recapDirectiveSyncTimer) clearTimeout(recapDirectiveSyncTimer);

    const doSync = async () => {
        try {
            await fetch(`/api/campaigns/${campaignId}/directives/recap_tone_directive`, {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ system_prompt: directiveValue })
            });
        } catch (err) {
            console.error("Failed to sync recap tone directive to backend:", err);
        }
    };

    if (immediate) {
        doSync();
    } else {
        recapDirectiveSyncTimer = setTimeout(doSync, 500);
    }
}

async function loadCampaignRecapDirective(campaignId) {
    if (!campaignId) return;
    try {
        const res = await fetch(`/api/campaigns/${campaignId}/directives`);
        if (!res.ok) return;
        const directives = await res.json();
        const toneEntry = (directives || []).find(d => d.agent_name === "recap_tone_directive");
        const input = document.getElementById("recap-directive") || document.getElementById("title-directive");
        const regenEl = document.getElementById("regenerate-recap-directive-input");
        const localSaved = localStorage.getItem(`lastRecapDirective_${campaignId}`);

        if (toneEntry && toneEntry.system_prompt && toneEntry.system_prompt.trim()) {
            const backendVal = toneEntry.system_prompt.trim();
            if (!localSaved) {
                localStorage.setItem(`lastRecapDirective_${campaignId}`, backendVal);
                if (input) input.value = backendVal;
                if (regenEl) regenEl.value = backendVal;
                updateTitlePresetChipState();
            } else if (localSaved.trim() !== backendVal) {
                // Keep backend synced with the user's latest UI preset selection
                syncRecapDirectiveToBackend(campaignId, localSaved.trim(), true);
            }
        } else if (input && input.value.trim()) {
            syncRecapDirectiveToBackend(campaignId, input.value.trim(), true);
        }
    } catch (err) {
        console.error("Error loading campaign recap tone directive:", err);
    }
}

function updateTitlePresetChipState() {
    const input = document.getElementById("recap-directive") || document.getElementById("title-directive");
    if (!input) return;
    const currentVal = input.value.trim();
    document.querySelectorAll(".title-preset-chip, .recap-preset-chip").forEach(chip => {
        const preset = chip.getAttribute("data-preset");
        if (preset === currentVal) {
            chip.classList.add("active");
        } else {
            chip.classList.remove("active");
        }
    });
}

function restoreCampaignArtStyle() {
    const savedStyle = (currentCampaignId ? localStorage.getItem(`lastArtStylePreset_${currentCampaignId}`) : null) || localStorage.getItem("lastArtStylePreset") || "oil_painting";
    let matched = false;
    document.querySelectorAll(".art-style-chip").forEach(chip => {
        if (chip.getAttribute("data-style") === savedStyle) {
            chip.classList.add("active");
            const labelEl = document.getElementById("current-art-style-label");
            if (labelEl) labelEl.textContent = chip.getAttribute("data-label") || chip.textContent.trim();
            matched = true;
        } else {
            chip.classList.remove("active");
        }
    });
    if (!matched) {
        const first = document.querySelector(".art-style-chip");
        if (first) {
            first.classList.add("active");
            const labelEl = document.getElementById("current-art-style-label");
            if (labelEl) labelEl.textContent = first.getAttribute("data-label") || first.textContent.trim();
        }
    }
}

function isRulesetCompatible(systemTag, activeRuleset) {
    if (!systemTag || ["universal", "core persona", "any", "custom"].includes(systemTag.trim().toLowerCase())) return true;
    if (!activeRuleset) return true;
    const tag = systemTag.trim().toLowerCase();
    const ruleset = activeRuleset.trim().toLowerCase();
    if (tag.includes("5.5") || tag.includes("5.2") || tag.includes("2024")) return ruleset.includes("5.5") || ruleset.includes("5.2") || ruleset.includes("2024") || ruleset.includes("5e");
    if (tag.includes("5e")) return ruleset.includes("5e") || ruleset.includes("5.5");
    if (tag.includes("pathfinder") || tag.includes("pf2e")) return ruleset.includes("pathfinder") || ruleset.includes("pf2e");
    return tag.includes(ruleset) || ruleset.includes(tag);
}

// PDF Upload Handler
document.addEventListener("DOMContentLoaded", () => {
    const uploadBtn = document.getElementById("upload-pdf-btn");
    const fileInput = document.getElementById("ruleset-pdf-upload");
    const statusSpan = document.getElementById("pdf-upload-status");

    if (uploadBtn && fileInput && statusSpan) {
        uploadBtn.addEventListener("click", async () => {
            if (!currentCampaignId) {
                statusSpan.textContent = "Please select a campaign first.";
                statusSpan.style.color = "red";
                return;
            }

            const file = fileInput.files[0];
            if (!file) {
                statusSpan.textContent = "No file selected.";
                statusSpan.style.color = "red";
                return;
            }

            const formData = new FormData();
            formData.append("file", file);

            uploadBtn.disabled = true;
            statusSpan.textContent = "Uploading & processing PDF... (this may take a minute)";
            statusSpan.style.color = "var(--accent-gold)";

            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/upload-ruleset`, {
                    method: "POST",
                    body: formData
                });
                const data = await res.json();
                
                if (res.ok) {
                    statusSpan.textContent = data.message || "Success!";
                    statusSpan.style.color = "lightgreen";
                    fileInput.value = "";
                    loadCampaignRulebooks(currentCampaignId);
                } else {
                    statusSpan.textContent = "Error: " + (data.detail || "Upload failed");
                    statusSpan.style.color = "red";
                }
            } catch (err) {
                statusSpan.textContent = "Error uploading PDF.";
                statusSpan.style.color = "red";
                console.error(err);
            } finally {
                uploadBtn.disabled = false;
            }
        });
    }

    // Modal Handlers for Add Rulebook Modal
    const openAddRulebookBtn = document.getElementById("open-add-rulebook-modal-btn");
    const addRulebookModal = document.getElementById("add-rulebook-modal");
    const cancelAddRulebookBtn = document.getElementById("cancel-add-rulebook-btn");
    const saveAddRulebookBtn = document.getElementById("save-add-rulebook-btn");
    const titleInput = document.getElementById("add-rulebook-title");
    const systemInput = document.getElementById("add-rulebook-system");
    const contentInput = document.getElementById("add-rulebook-content");

    if (openAddRulebookBtn && addRulebookModal) {
        openAddRulebookBtn.addEventListener("click", () => {
            if (titleInput) titleInput.value = "";
            if (contentInput) contentInput.value = "";
            const currentRuleset = document.getElementById("campaign-rules-badge")?.textContent || "D&D 5.5e (2024 Revision)";
            if (systemInput) systemInput.value = currentRuleset;
            addRulebookModal.classList.add("active");
        });
    }

    const closeAddRulebookX = document.getElementById("close-add-rulebook-x");
    const handleCloseAddRulebook = () => {
        if (addRulebookModal) addRulebookModal.classList.remove("active");
    };
    if (cancelAddRulebookBtn) cancelAddRulebookBtn.addEventListener("click", handleCloseAddRulebook);
    if (closeAddRulebookX) closeAddRulebookX.addEventListener("click", handleCloseAddRulebook);

    if (saveAddRulebookBtn && addRulebookModal) {
        saveAddRulebookBtn.addEventListener("click", async () => {
            if (!currentCampaignId) {
                alert("Please select a campaign first.");
                return;
            }
            const title = titleInput?.value.trim();
            const system = systemInput?.value.trim() || "Universal";
            const content = contentInput?.value.trim();

            if (!title || !content) {
                alert("Please provide both a title and rules content.");
                return;
            }

            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/rulebooks`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ title, system, content })
                });

                if (res.ok) {
                    addRulebookModal.classList.remove("active");
                    loadCampaignRulebooks(currentCampaignId);
                } else {
                    const err = await res.json();
                    alert("Failed to save rulebook: " + (err.detail || "Unknown error"));
                }
            } catch (e) {
                console.error("Error saving rulebook:", e);
                alert("Error saving rulebook: " + e.message);
            }
        });
    }

    // Core Structured Rulebook Compendium Import Modal (Markdown / JSON)
    const openImportRulebookBtn = document.getElementById("open-import-rulebook-modal-btn");
    const importRulebookModal = document.getElementById("import-rulebook-modal");
    const closeImportRulebookX = document.getElementById("close-import-rulebook-x");
    const cancelImportRulebookBtn = document.getElementById("cancel-import-rulebook-btn");
    const submitImportRulebookBtn = document.getElementById("submit-import-rulebook-btn");
    const importRulebookFileInput = document.getElementById("import-rulebook-file-input");
    const importRulebookTextInput = document.getElementById("import-rulebook-text-input");
    const importRulebookTitleInput = document.getElementById("import-rulebook-title");
    const importRulebookSystemSelect = document.getElementById("import-rulebook-system");
    const importRulebookStatus = document.getElementById("import-rulebook-status");

    if (openImportRulebookBtn && importRulebookModal) {
        openImportRulebookBtn.addEventListener("click", () => {
            if (currentCampaignId) {
                loadCampaignRulebooks(currentCampaignId);
            }
            if (importRulebookTitleInput) importRulebookTitleInput.value = "";
            if (importRulebookTextInput) importRulebookTextInput.value = "";
            if (importRulebookFileInput) importRulebookFileInput.value = "";
            if (importRulebookStatus) {
                importRulebookStatus.style.display = "none";
                importRulebookStatus.textContent = "";
            }
            const currentRuleset = document.getElementById("campaign-rules-badge")?.textContent || "D&D 5.5e";
            if (importRulebookSystemSelect) {
                if (currentRuleset.includes("Pathfinder")) {
                    importRulebookSystemSelect.value = "Pathfinder 2e";
                } else if (currentRuleset.includes("2014") || currentRuleset.includes("5e")) {
                    importRulebookSystemSelect.value = "D&D 5e";
                } else {
                    importRulebookSystemSelect.value = "D&D 5.5e";
                }
            }
            importRulebookModal.classList.add("active");
        });
    }

    if (closeImportRulebookX && importRulebookModal) {
        closeImportRulebookX.addEventListener("click", () => importRulebookModal.classList.remove("active"));
    }
    if (cancelImportRulebookBtn && importRulebookModal) {
        cancelImportRulebookBtn.addEventListener("click", () => importRulebookModal.classList.remove("active"));
    }

    if (importRulebookFileInput) {
        importRulebookFileInput.addEventListener("change", (e) => {
            const file = e.target.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = (event) => {
                const text = event.target.result;
                if (file.name.endsWith(".json")) {
                    try {
                        const parsed = JSON.parse(text);
                        if (parsed.title && importRulebookTitleInput) importRulebookTitleInput.value = parsed.title;
                        if (parsed.system && importRulebookSystemSelect) importRulebookSystemSelect.value = parsed.system;
                    } catch (err) {}
                } else if (importRulebookTitleInput && !importRulebookTitleInput.value) {
                    importRulebookTitleInput.value = file.name.replace(/\.[^/.]+$/, "");
                }
                if (importRulebookTextInput) importRulebookTextInput.value = text;
            };
            reader.readAsText(file);
        });
    }

    if (submitImportRulebookBtn && importRulebookModal) {
        submitImportRulebookBtn.addEventListener("click", async () => {
            if (!currentCampaignId) {
                alert("Please select a campaign first.");
                return;
            }
            const title = importRulebookTitleInput?.value.trim();
            const system = importRulebookSystemSelect?.value || "D&D 5.5e";
            const rawText = importRulebookTextInput?.value.trim();
            if (!title) {
                alert("Please provide a book title.");
                return;
            }
            if (!rawText) {
                alert("Please upload a file or paste content.");
                return;
            }
            if (importRulebookStatus) {
                importRulebookStatus.style.display = "block";
                importRulebookStatus.style.color = "var(--accent-gold)";
                importRulebookStatus.textContent = "⏳ Parsing chapters and embedding semantic vectors into ChromaDB...";
            }
            submitImportRulebookBtn.disabled = true;

            let payload = { title, system };
            try {
                const parsedJson = JSON.parse(rawText);
                if (parsedJson.sections && Array.isArray(parsedJson.sections)) {
                    payload.sections = parsedJson.sections;
                    if (parsedJson.title) payload.title = parsedJson.title;
                    if (parsedJson.system) payload.system = parsedJson.system;
                } else {
                    payload.raw_markdown = rawText;
                }
            } catch (e) {
                payload.raw_markdown = rawText;
            }

            try {
                const res = await fetch(`/api/campaigns/${currentCampaignId}/rulebooks/import`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });
                if (res.ok) {
                    const result = await res.json();
                    if (importRulebookStatus) {
                        importRulebookStatus.style.color = "var(--accent-green)";
                        importRulebookStatus.textContent = `✅ ${result.message}`;
                    }
                    setTimeout(() => {
                        importRulebookModal.classList.remove("active");
                        submitImportRulebookBtn.disabled = false;
                        loadCampaignRulebooks(currentCampaignId);
                    }, 1200);
                } else {
                    const err = await res.json();
                    if (importRulebookStatus) {
                        importRulebookStatus.style.color = "#f87171";
                        importRulebookStatus.textContent = `❌ ${err.detail || "Import failed."}`;
                    }
                    submitImportRulebookBtn.disabled = false;
                }
            } catch (err) {
                if (importRulebookStatus) {
                    importRulebookStatus.style.color = "#f87171";
                    importRulebookStatus.textContent = `❌ Network error: ${err.message}`;
                }
                submitImportRulebookBtn.disabled = false;
            }
        });
    }
});

// --- Campaign Rulebooks Management ---
async function loadCampaignRulebooks(campaignId, skipPoll = false) {
    if (!campaignId) return;
    const container = document.getElementById("campaign-rulebooks-container");
    if (!container) return;

    try {
        const [docsRes, structuredRes] = await Promise.all([
            fetch(`/api/campaigns/${campaignId}/rulebooks`),
            fetch(`/api/campaigns/${campaignId}/rulebooks/structured`)
        ]);

        const singleDocs = docsRes.ok ? await docsRes.json() : [];
        const structuredBooks = structuredRes.ok ? await structuredRes.json() : [];
        window.dispatchEvent(new CustomEvent("app:rulebooks-loaded", { detail: { campaignId, structuredBooks } }));

        container.innerHTML = "";
        if ((!singleDocs || singleDocs.length === 0) && (!structuredBooks || structuredBooks.length === 0)) {
            container.innerHTML = `
                <div style="font-size: 0.72rem; color: var(--color-text-muted); font-style: italic; padding: 4px 0;">
                    No custom or imported rulebooks attached. The Smith will ground rulings using the bundled D&amp;D 5.5e, D&amp;D 5e SRDs, and Pathfinder 2e Remaster ORC rules.
                </div>
            `;
            renderModalInstalledBooks(structuredBooks, campaignId);
            return;
        }

        // Render Multi-Chapter Structured Rulebooks (Markdown / JSON Compendiums)
        structuredBooks.forEach(book => {
            const card = document.createElement("div");
            card.style.cssText = "background: var(--bg-darker); border: 1px solid rgba(197, 160, 89, 0.4); border-radius: 4px; padding: 8px 10px; display: flex; justify-content: space-between; align-items: center; gap: 8px;";

            const chapterCount = book.chapters ? book.chapters.length : 0;
            const secCount = book.section_count || 0;

            card.innerHTML = `
                <div style="flex: 1; min-width: 0;">
                    <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 3px;">
                        <span style="font-size: 0.82rem; font-weight: 700; color: var(--accent-gold);">📖 ${escapeHtml(book.title)}</span>
                        <span style="font-size: 0.65rem; background: rgba(76, 175, 80, 0.15); color: #81c784; padding: 1px 5px; border-radius: 3px; border: 1px solid rgba(76, 175, 80, 0.3);">${escapeHtml(book.system || "5e (2024 — SRD 5.2)")}</span>
                        <span style="font-size: 0.65rem; background: rgba(212, 175, 55, 0.12); color: var(--color-text-muted); padding: 1px 5px; border-radius: 3px;">${chapterCount} chapters &bull; ${secCount} sections</span>
                    </div>
                    <div style="font-size: 0.68rem; color: var(--color-text-muted);">
                        ⚡ Indexed in ChromaDB for The Smith's RAW/RAI arbitration and citation engine.
                    </div>
                </div>
                <div style="display: flex; gap: 6px; align-items: center;">
                    <span data-plugin-slot="rulebook-card-actions" data-campaign-id="${escapeHtml(String(campaignId))}" data-book-title="${escapeHtml(book.title)}" style="display: inline-flex; gap: 6px; align-items: center;"></span>
                    <button type="button" class="delete-structured-book-btn secondary" style="font-size: 0.68rem; padding: 3px 8px; color: #f87171; border: 1px solid rgba(248, 113, 113, 0.4); border-radius: 3px; display: inline-flex; align-items: center; gap: 3px; cursor: pointer;" title="Delete this book compendium">🗑️ Delete</button>
                </div>
            `;

            const delBtn = card.querySelector(".delete-structured-book-btn");
            if (delBtn) {
                delBtn.addEventListener("click", async () => {
                    if (!confirm(`Delete book compendium '${book.title}'? This will completely remove all its sections, asset files, and ChromaDB vector embeddings.`)) return;
                    try {
                        delBtn.disabled = true;
                        delBtn.textContent = "Deleting...";
                        const delRes = await fetch(`/api/campaigns/${campaignId}/rulebooks/by-title?title=${encodeURIComponent(book.title)}`, { method: "DELETE" });
                        if (delRes.ok) {
                            loadCampaignRulebooks(campaignId);
                        } else {
                            const errData = await delRes.json().catch(() => ({}));
                            alert(`Failed to delete book compendium: ${errData.detail || delRes.statusText}`);
                            delBtn.disabled = false;
                            delBtn.textContent = "🗑️ Delete";
                        }
                    } catch (e) {
                        console.error("Failed to delete structured book:", e);
                        alert(`Error deleting book: ${e.message}`);
                        delBtn.disabled = false;
                        delBtn.textContent = "🗑️ Delete";
                    }
                });
            }

            container.appendChild(card);
        });
        window.dispatchEvent(new CustomEvent("gm:rulebooks-rendered", { detail: { campaignId, structuredBooks } }));

        // Update installed compendiums inside the Import modal
        renderModalInstalledBooks(structuredBooks, campaignId);

        // Render Single-Doc Custom Rulebooks
        singleDocs.forEach(rb => {
            const card = document.createElement("div");
            card.style.cssText = "background: var(--bg-darker); border: 1px solid var(--border-color); border-radius: 4px; padding: 8px; display: flex; justify-content: space-between; align-items: flex-start; gap: 8px;";

            const snippet = rb.content ? (rb.content.length > 130 ? rb.content.substring(0, 130) + "..." : rb.content) : "";

            card.innerHTML = `
                <div style="flex: 1; min-width: 0;">
                    <div style="display: flex; align-items: center; gap: 6px; margin-bottom: 2px;">
                        <span style="font-size: 0.78rem; font-weight: 600; color: var(--color-text);">📄 ${escapeHtml(rb.title)}</span>
                        <span style="font-size: 0.65rem; background: rgba(212, 175, 55, 0.15); color: var(--accent-gold); padding: 1px 5px; border-radius: 3px; border: 1px solid rgba(212, 175, 55, 0.3);">${escapeHtml(rb.system || "Universal")}</span>
                    </div>
                    <div style="font-size: 0.7rem; color: var(--color-text-muted); white-space: pre-wrap; font-family: monospace;">${escapeHtml(snippet)}</div>
                </div>
                <button type="button" class="delete-rulebook-btn" data-id="${rb.id}" style="background: transparent; border: none; color: #f87171; cursor: pointer; font-size: 0.85rem; padding: 2px 6px;" title="Delete this rulebook">&times;</button>
            `;

            const delBtn = card.querySelector(".delete-rulebook-btn");
            if (delBtn) {
                delBtn.addEventListener("click", async () => {
                    if (!confirm(`Delete custom rulebook '${rb.title}'?`)) return;
                    try {
                        const delRes = await fetch(`/api/campaigns/${campaignId}/rulebooks/${rb.id}`, { method: "DELETE" });
                        if (delRes.ok) {
                            loadCampaignRulebooks(campaignId);
                        }
                    } catch (e) {
                        console.error("Failed to delete rulebook:", e);
                    }
                });
            }

            container.appendChild(card);
        });
    } catch (err) {
        console.error("Error loading campaign rulebooks:", err);
    }
}

function renderModalInstalledBooks(structuredBooks, campaignId) {
    const listEl = document.getElementById("modal-installed-books-list");
    const countEl = document.getElementById("modal-installed-books-count");
    if (!listEl) return;

    listEl.innerHTML = "";
    const books = structuredBooks || [];
    if (countEl) countEl.textContent = `${books.length} compendium${books.length === 1 ? "" : "s"}`;

    if (books.length === 0) {
        listEl.innerHTML = `<div style="font-size: 0.7rem; color: var(--color-text-muted); font-style: italic; padding: 4px 0;">No compendiums currently installed.</div>`;
        return;
    }

    books.forEach(b => {
        const row = document.createElement("div");
        row.style.cssText = "display: flex; justify-content: space-between; align-items: center; background: rgba(0,0,0,0.25); border: 1px solid rgba(255,255,255,0.06); border-radius: 3px; padding: 5px 8px; gap: 8px;";
        const chCount = b.chapters ? b.chapters.length : 0;
        const secCount = b.section_count || 0;

        row.innerHTML = `
            <div style="flex: 1; min-width: 0; font-size: 0.72rem;">
                <span style="font-weight: 600; color: var(--accent-gold);">📖 ${escapeHtml(b.title)}</span>
                <span style="color: var(--color-text-muted); font-size: 0.67rem; margin-left: 6px;">(${chCount} ch &bull; ${secCount} sec)</span>
            </div>
            <button type="button" class="modal-del-book-btn" style="background: transparent; border: 1px solid rgba(248, 113, 113, 0.4); color: #f87171; border-radius: 3px; font-size: 0.68rem; padding: 2px 7px; cursor: pointer; display: inline-flex; align-items: center; gap: 3px;">
                🗑️ Delete
            </button>
        `;

        const btn = row.querySelector(".modal-del-book-btn");
        if (btn) {
            btn.addEventListener("click", async () => {
                if (!confirm(`Delete book compendium '${b.title}'? This will completely remove all its sections, asset files, and ChromaDB vector embeddings.`)) return;
                try {
                    btn.disabled = true;
                    btn.textContent = "Deleting...";
                    const res = await fetch(`/api/campaigns/${campaignId}/rulebooks/by-title?title=${encodeURIComponent(b.title)}`, { method: "DELETE" });
                    if (res.ok) {
                        loadCampaignRulebooks(campaignId);
                    } else {
                        const errData = await res.json().catch(() => ({}));
                        alert(`Failed to delete book compendium: ${errData.detail || res.statusText}`);
                        btn.disabled = false;
                        btn.textContent = "🗑️ Delete";
                    }
                } catch (err) {
                    console.error("Error deleting book:", err);
                    btn.disabled = false;
                    btn.textContent = "🗑️ Delete";
                }
            });
        }
        listEl.appendChild(row);
    });
}

// --- Cloud Storage & AboveVTT Management ---

async function loadCampaignCloudStorage(campaignId) {
    if (!campaignId) return;
    try {
        const res = await fetch(`/api/campaigns/${campaignId}/cloud-storage`);
        if (!res.ok) return;
        const data = await res.json();
        const cfg = data.config || {};

        const providerSelect = document.getElementById("cloud-provider-select");
        if (providerSelect) {
            providerSelect.value = cfg.provider || "s3";
        }

        const enabledCheck = document.getElementById("cloud-storage-enabled-check");
        if (enabledCheck) {
            enabledCheck.checked = Boolean(cfg.enabled);
        }

        const bucketInput = document.getElementById("cloud-bucket-input");
        if (bucketInput) {
            bucketInput.value = cfg.bucket_name || data.env_bucket_fallback || "";
        }

        const regionInput = document.getElementById("cloud-region-input");
        if (regionInput) {
            regionInput.value = cfg.region_name || data.env_region_fallback || "us-east-1";
        }

        const endpointInput = document.getElementById("cloud-endpoint-input");
        if (endpointInput) {
            endpointInput.value = cfg.endpoint_url || "";
        }

        const publicBaseInput = document.getElementById("cloud-public-base-input");
        if (publicBaseInput) {
            publicBaseInput.value = cfg.public_base_url || "";
        }

        const authMode = cfg.auth_mode || "env";
        const envRadio = document.getElementById("cloud-auth-env");
        const customRadio = document.getElementById("cloud-auth-custom");
        if (authMode === "custom") {
            if (customRadio) customRadio.checked = true;
        } else {
            if (envRadio) envRadio.checked = true;
        }

        const customKeysContainer = document.getElementById("cloud-custom-keys-container");
        if (customKeysContainer) {
            customKeysContainer.style.display = authMode === "custom" ? "flex" : "none";
        }

        const accessKeyInput = document.getElementById("cloud-access-key-input");
        if (accessKeyInput) {
            accessKeyInput.value = cfg.access_key_id || "";
        }

        const secretKeyInput = document.getElementById("cloud-secret-key-input");
        if (secretKeyInput) {
            secretKeyInput.value = cfg.secret_access_key || "";
        }

        // Folder Paths
        const folders = cfg.folder_paths || {};
        const tokenPath = document.getElementById("cloud-path-tokens");
        if (tokenPath) tokenPath.value = folders.token_art !== undefined ? folders.token_art : "token art/";

        const creaturePath = document.getElementById("cloud-path-creatures");
        if (creaturePath) creaturePath.value = folders.creature_art !== undefined ? folders.creature_art : "creature art/";

        const mapsPath = document.getElementById("cloud-path-maps");
        if (mapsPath) mapsPath.value = folders.maps !== undefined ? folders.maps : "maps/";

        const soundsPath = document.getElementById("cloud-path-sounds");
        if (soundsPath) soundsPath.value = folders.sounds !== undefined ? folders.sounds : "sounds/";

        // Clear previous test results
        const testResult = document.getElementById("cloud-storage-test-result");
        if (testResult) {
            testResult.style.display = "none";
            testResult.innerHTML = "";
        }

        updateCloudStatusBadge(cfg);
        handleCloudProviderChange();
    } catch (err) {
        console.error("Error loading campaign cloud storage:", err);
    }
}

function updateCloudStatusBadge(cfg) {
    const badge = document.getElementById("cloud-storage-status-badge");
    if (!badge) return;
    const provider = cfg.provider || "local";
    const enabled = Boolean(cfg.enabled);

    if (provider === "local") {
        badge.textContent = "Local Storage";
        badge.style.background = "rgba(255,255,255,0.06)";
        badge.style.borderColor = "var(--border-color)";
        badge.style.color = "var(--color-text-muted)";
    } else if (!enabled) {
        badge.textContent = "Cloud Storage Disabled";
        badge.style.background = "rgba(255,255,255,0.06)";
        badge.style.borderColor = "var(--border-color)";
        badge.style.color = "var(--color-text-muted)";
    } else {
        const labels = {
            s3: "AWS S3 Active",
            r2: "Cloudflare R2 Active",
            b2: "Backblaze B2 Active",
            wasabi: "Wasabi Active",
            custom_s3: "Custom S3 Active"
        };
        badge.textContent = labels[provider] || `${provider.toUpperCase()} Active`;
        badge.style.background = "rgba(88, 166, 255, 0.15)";
        badge.style.borderColor = "var(--accent-blue, #58a6ff)";
        badge.style.color = "var(--accent-blue, #58a6ff)";
    }
}

function getCloudStorageFormPayload() {
    const provider = document.getElementById("cloud-provider-select")?.value || "s3";
    const enabled = Boolean(document.getElementById("cloud-storage-enabled-check")?.checked);
    const bucket_name = document.getElementById("cloud-bucket-input")?.value.trim() || "";
    const region_name = document.getElementById("cloud-region-input")?.value.trim() || "us-east-1";
    const endpoint_url = document.getElementById("cloud-endpoint-input")?.value.trim() || "";
    const public_base_url = document.getElementById("cloud-public-base-input")?.value.trim() || "";

    const customRadio = document.getElementById("cloud-auth-custom");
    const auth_mode = customRadio && customRadio.checked ? "custom" : "env";
    const access_key_id = document.getElementById("cloud-access-key-input")?.value.trim() || "";
    const secret_access_key = document.getElementById("cloud-secret-key-input")?.value.trim() || "";

    const folder_paths = {
        token_art: document.getElementById("cloud-path-tokens")?.value.trim() || "token art/",
        creature_art: document.getElementById("cloud-path-creatures")?.value.trim() || "creature art/",
        maps: document.getElementById("cloud-path-maps")?.value.trim() || "maps/",
        sounds: document.getElementById("cloud-path-sounds")?.value.trim() || "sounds/"
    };

    return {
        provider,
        enabled,
        bucket_name,
        region_name,
        endpoint_url,
        public_base_url,
        auth_mode,
        access_key_id,
        secret_access_key,
        folder_paths
    };
}

async function handleTestCloudStorage() {
    if (!currentCampaignId) {
        alert("Please select an active campaign first.");
        return;
    }
    const payload = getCloudStorageFormPayload();
    const testBtn = document.getElementById("test-cloud-storage-btn");
    const resultBox = document.getElementById("cloud-storage-test-result");

    if (testBtn) {
        testBtn.disabled = true;
        testBtn.textContent = "🧪 Testing...";
    }
    if (resultBox) {
        resultBox.style.display = "none";
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/cloud-storage/test`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (resultBox) {
            resultBox.style.display = "block";
            if (data.success) {
                resultBox.style.background = "rgba(46, 160, 67, 0.15)";
                resultBox.style.border = "1px solid var(--accent-green)";
                resultBox.style.color = "var(--accent-green)";
                resultBox.innerHTML = `<strong>✅ Success:</strong> ${escapeHtml(data.message || 'Connection and permissions verified!')}`;
            } else {
                resultBox.style.background = "rgba(248, 81, 73, 0.15)";
                resultBox.style.border = "1px solid var(--accent-red)";
                resultBox.style.color = "#ff7b72";
                resultBox.innerHTML = `<strong>❌ Connection Failed:</strong> ${escapeHtml(data.message || 'Unable to connect to storage provider.')}`;
            }
        }
    } catch (err) {
        console.error("Test cloud storage error:", err);
        if (resultBox) {
            resultBox.style.display = "block";
            resultBox.style.background = "rgba(248, 81, 73, 0.15)";
            resultBox.style.border = "1px solid var(--accent-red)";
            resultBox.style.color = "#ff7b72";
            resultBox.innerHTML = `<strong>❌ Error:</strong> ${escapeHtml(err.message || 'Failed to test connection.')}`;
        }
    } finally {
        if (testBtn) {
            testBtn.disabled = false;
            testBtn.textContent = "🧪 Test Connection";
        }
    }
}

async function handleSaveCloudStorage() {
    if (!currentCampaignId) {
        alert("Please select an active campaign first.");
        return;
    }
    const payload = getCloudStorageFormPayload();
    const saveBtn = document.getElementById("save-cloud-storage-btn");

    if (saveBtn) {
        saveBtn.disabled = true;
        saveBtn.textContent = "Saving...";
    }

    try {
        const res = await fetch(`/api/campaigns/${currentCampaignId}/cloud-storage`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (res.ok) {
            updateCloudStatusBadge(data.config || payload);
            alert("Cloud storage configuration saved successfully and synced to campaign save file!");
            await loadBestiaryList(currentCampaignId);
        } else {
            alert("Error saving cloud storage: " + (data.detail || "Unknown error"));
        }
    } catch (err) {
        console.error("Save cloud storage error:", err);
        alert("Failed to save cloud storage configuration.");
    } finally {
        if (saveBtn) {
            saveBtn.disabled = false;
            saveBtn.textContent = "Save Cloud Storage";
        }
    }
}

function handleCloudProviderChange() {
    const provider = document.getElementById("cloud-provider-select")?.value || "s3";
    const regionInput = document.getElementById("cloud-region-input");
    const endpointInput = document.getElementById("cloud-endpoint-input");
    const publicBaseInput = document.getElementById("cloud-public-base-input");
    const testBtn = document.getElementById("test-cloud-storage-btn");

    if (provider === "r2") {
        if (regionInput && !regionInput.value) regionInput.value = "auto";
        if (endpointInput) endpointInput.placeholder = "https://<account_id>.r2.cloudflarestorage.com";
        if (publicBaseInput) publicBaseInput.placeholder = "https://pub-<id>.r2.dev";
        if (testBtn) testBtn.style.display = "inline-block";
    } else if (provider === "b2") {
        if (regionInput && !regionInput.value) regionInput.value = "us-east-005";
        if (endpointInput) endpointInput.placeholder = "https://s3.us-east-005.backblazeb2.com";
        if (testBtn) testBtn.style.display = "inline-block";
    } else if (provider === "wasabi") {
        if (regionInput && !regionInput.value) regionInput.value = "us-east-1";
        if (endpointInput) endpointInput.placeholder = "https://s3.wasabisys.com";
        if (testBtn) testBtn.style.display = "inline-block";
    } else if (provider === "custom_s3") {
        if (endpointInput) endpointInput.placeholder = "http://localhost:9000";
        if (testBtn) testBtn.style.display = "inline-block";
    } else if (provider === "local") {
        if (testBtn) testBtn.style.display = "none";
    } else { // s3
        if (regionInput && !regionInput.value) regionInput.value = "us-east-1";
        if (endpointInput) endpointInput.placeholder = "Leave blank for standard AWS S3";
        if (publicBaseInput) publicBaseInput.placeholder = "Auto-constructs S3 bucket URL if empty";
        if (testBtn) testBtn.style.display = "inline-block";
    }
}

// ==========================================
// In-App Bug Reporting & Diagnostics System
// ==========================================
let currentDiagnosticSnapshot = null;
let bugReportProxyConfig = null;

async function copyTextToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
        try {
            await navigator.clipboard.writeText(text);
            return true;
        } catch (e) {
            console.warn("navigator.clipboard write failed, falling back:", e);
        }
    }
    try {
        const textArea = document.createElement("textarea");
        textArea.value = text;
        textArea.style.position = "fixed";
        textArea.style.left = "-999999px";
        textArea.style.top = "-999999px";
        document.body.appendChild(textArea);
        textArea.focus();
        textArea.select();
        const successful = document.execCommand("copy");
        document.body.removeChild(textArea);
        return successful;
    } catch (err) {
        console.error("Clipboard copy fallback error:", err);
        return false;
    }
}

async function openBugReportModal(preloadedTitle = null, preloadedDesc = null) {
    const modal = document.getElementById("bug-report-modal");
    if (!modal) return;
    
    modal.classList.add("active");

    const statusBanner = document.getElementById("bug-report-status-banner");
    const systemMeta = document.getElementById("bug-report-system-meta");
    const logsPreview = document.getElementById("bug-report-logs-preview");
    const titleInput = document.getElementById("bug-report-title");
    const reporterInput = document.getElementById("bug-report-reporter");
    const descInput = document.getElementById("bug-report-description");

    if (statusBanner) {
        statusBanner.className = "bug-report-banner";
        statusBanner.style.display = "none";
        statusBanner.innerHTML = "";
    }
    if (titleInput) titleInput.value = preloadedTitle || "";
    if (descInput) descInput.value = preloadedDesc || "";
    if (reporterInput && !reporterInput.value) {
        try {
            const savedReporter = localStorage.getItem("bugReportReporter");
            if (savedReporter) reporterInput.value = savedReporter;
        } catch (e) {}
    }

    if (systemMeta) systemMeta.innerHTML = "<em>⏳ Loading system diagnostics snapshot...</em>";
    if (logsPreview) logsPreview.textContent = "Fetching server logs buffer...";

    const [diagRes, configRes] = await Promise.allSettled([
        fetch("/api/system/diagnostic-snapshot"),
        fetch("/api/system/bug-report-config")
    ]);

    if (diagRes.status === "fulfilled" && diagRes.value.ok) {
        currentDiagnosticSnapshot = await diagRes.value.json().catch(() => null);
    }
    if (!currentDiagnosticSnapshot) {
        currentDiagnosticSnapshot = {
            app_version: (window.appVersionPayload && window.appVersionPayload.version) || "1.3.0",
            git_commit: (window.appVersionPayload && window.appVersionPayload.git_commit) || "Unknown",
            git_branch: (window.appVersionPayload && window.appVersionPayload.git_branch) || "Unknown",
            platform: navigator.platform || "Unknown",
            os_release: "Unknown",
            python_version: "Unknown",
            cpu_count: navigator.hardwareConcurrency || 4,
            hardware_mode: "Unknown",
            keychain_backend: "Unknown",
            recent_logs: []
        };
    }

    if (configRes.status === "fulfilled" && configRes.value.ok) {
        bugReportProxyConfig = await configRes.value.json().catch(() => null);
    }
    if (!bugReportProxyConfig) {
        bugReportProxyConfig = { endpoint: "", is_configured: false };
    }

    const campSelect = document.getElementById("campaign-select");
    const activeOpt = campSelect && campSelect.selectedIndex >= 0 ? campSelect.options[campSelect.selectedIndex] : null;
    const campName = activeOpt ? (activeOpt.textContent.includes(" [") ? activeOpt.textContent.split(" [")[0] : activeOpt.textContent) : "None";
    const campRuleset = activeOpt ? (activeOpt.getAttribute("data-ruleset") || "D&D 5.5e") : "D&D 5.5e";

    if (systemMeta) {
        const verStr = `v${currentDiagnosticSnapshot.app_version || "1.3.0"}${currentDiagnosticSnapshot.git_commit && currentDiagnosticSnapshot.git_commit !== "Unknown" ? ` (${currentDiagnosticSnapshot.git_commit})` : ""}`;
        systemMeta.innerHTML = `
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 4px;">
                <div><strong>App Version:</strong> ${escapeHtml(verStr)}</div>
                <div><strong>OS / Host:</strong> ${escapeHtml(currentDiagnosticSnapshot.os_release || currentDiagnosticSnapshot.platform || "Unknown")}</div>
                <div><strong>Python:</strong> ${escapeHtml(currentDiagnosticSnapshot.python_version || "Unknown")}</div>
                <div><strong>Hardware:</strong> ${escapeHtml(currentDiagnosticSnapshot.hardware_mode || "CPU")} (${escapeHtml(String(currentDiagnosticSnapshot.cpu_count || "4"))} cores)</div>
                <div><strong>Keyring:</strong> ${escapeHtml(currentDiagnosticSnapshot.keychain_backend || "Unknown")}</div>
                <div><strong>Active Campaign:</strong> ${escapeHtml(campName)} (${escapeHtml(campRuleset)})</div>
            </div>
        `;
    }

    if (logsPreview) {
        if (Array.isArray(currentDiagnosticSnapshot.recent_logs) && currentDiagnosticSnapshot.recent_logs.length > 0) {
            logsPreview.textContent = currentDiagnosticSnapshot.recent_logs.slice(-40).join("\n");
        } else {
            logsPreview.textContent = "No recent server logs recorded in rolling buffer.";
        }
    }

    if (!bugReportProxyConfig.is_configured && statusBanner) {
        statusBanner.className = "bug-report-banner info";
        statusBanner.style.display = "block";
        statusBanner.innerHTML = "ℹ️ <strong>Worker proxy unconfigured:</strong> Submitting will copy a complete markdown issue to your clipboard so you can paste it directly into GitHub Issues. To enable direct 1-click filing, set <code>BUG_REPORT_PROXY_URL</code> in <code>backend/.env</code>.";
    }
}

function closeBugReportModal() {
    const modal = document.getElementById("bug-report-modal");
    if (modal) modal.classList.remove("active");
    const submitBtn = document.getElementById("submit-bug-report-btn");
    if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "🚀 Submit Issue";
    }
}

function generateBugReportMarkdown() {
    const title = document.getElementById("bug-report-title")?.value.trim() || "Untitled Issue";
    const desc = document.getElementById("bug-report-description")?.value.trim() || "No description provided.";
    const reporter = document.getElementById("bug-report-reporter")?.value.trim() || "Anonymous";

    const campSelect = document.getElementById("campaign-select");
    const activeOpt = campSelect && campSelect.selectedIndex >= 0 ? campSelect.options[campSelect.selectedIndex] : null;
    const campName = activeOpt ? (activeOpt.textContent.includes(" [") ? activeOpt.textContent.split(" [")[0] : activeOpt.textContent) : "None";
    const campRuleset = activeOpt ? (activeOpt.getAttribute("data-ruleset") || "D&D 5.5e") : "D&D 5.5e";

    const snap = currentDiagnosticSnapshot || {};
    const logs = Array.isArray(snap.recent_logs) && snap.recent_logs.length > 0
        ? snap.recent_logs.slice(-40).join("\n")
        : "No logs captured.";

    return [
        `# [Bug]: ${title}`,
        "",
        `### 🐞 Bug Description`,
        desc,
        "",
        `### 👤 Reporter`,
        `**Reported by:** ${reporter}`,
        "",
        `### 💻 System & Environment`,
        `- **App Version:** v${snap.app_version || "1.3.0"}${snap.git_commit && snap.git_commit !== "Unknown" ? ` (${snap.git_branch || "git"} @ ${snap.git_commit})` : ""}`,
        `- **OS / Platform:** ${snap.os_release || snap.platform || "Unknown"}`,
        `- **Python Version:** ${snap.python_version || "Unknown"}`,
        `- **CPU Cores:** ${snap.cpu_count || "Unknown"}`,
        `- **Hardware Mode:** ${snap.hardware_mode || "Unknown"}`,
        `- **Keychain Backend:** ${snap.keychain_backend || "Unknown"}`,
        `- **Active Campaign:** ${campName} (${campRuleset})`,
        "",
        `<details>`,
        `<summary>📋 Recent Application Logs (${Array.isArray(snap.recent_logs) ? snap.recent_logs.length : 0} events)</summary>`,
        "",
        "```text",
        logs,
        "```",
        "</details>",
        "",
        `*Created via TTRPG GM Assistant In-App Reporter at ${new Date().toUTCString()}*`
    ].join("\n");
}

async function handleCopyBugReport() {
    const statusBanner = document.getElementById("bug-report-status-banner");
    const markdown = generateBugReportMarkdown();
    const copied = await copyTextToClipboard(markdown);
    if (statusBanner) {
        if (copied) {
            statusBanner.className = "bug-report-banner success";
            statusBanner.style.display = "block";
            statusBanner.innerHTML = "📋 <strong>Copied to clipboard!</strong> Formatted report with system diagnostics is ready to paste into GitHub Issues.";
        } else {
            statusBanner.className = "bug-report-banner error";
            statusBanner.style.display = "block";
            statusBanner.innerHTML = "❌ Failed to copy to clipboard automatically. Please copy the logs preview manually.";
        }
    }
}
window.handleCopyBugReport = handleCopyBugReport;

async function handleSubmitBugReport() {
    const title = document.getElementById("bug-report-title")?.value.trim();
    const desc = document.getElementById("bug-report-description")?.value.trim();
    const reporter = document.getElementById("bug-report-reporter")?.value.trim();
    const statusBanner = document.getElementById("bug-report-status-banner");
    const submitBtn = document.getElementById("submit-bug-report-btn");

    if (!title) {
        if (statusBanner) {
            statusBanner.className = "bug-report-banner error";
            statusBanner.style.display = "block";
            statusBanner.innerHTML = "⚠️ Please provide an <strong>Issue Summary</strong> before submitting.";
        }
        document.getElementById("bug-report-title")?.focus();
        return;
    }
    if (!desc) {
        if (statusBanner) {
            statusBanner.className = "bug-report-banner error";
            statusBanner.style.display = "block";
            statusBanner.innerHTML = "⚠️ Please describe <strong>what happened</strong> before submitting.";
        }
        document.getElementById("bug-report-description")?.focus();
        return;
    }

    if (reporter) {
        try { localStorage.setItem("bugReportReporter", reporter); } catch (e) {}
    }

    if (!bugReportProxyConfig || !bugReportProxyConfig.is_configured || !bugReportProxyConfig.endpoint) {
        const markdown = generateBugReportMarkdown();
        const copied = await copyTextToClipboard(markdown);
        if (statusBanner) {
            statusBanner.className = "bug-report-banner info";
            statusBanner.style.display = "block";
            statusBanner.innerHTML = copied
                ? "📋 <strong>Worker proxy not configured in .env:</strong> Your formatted issue with diagnostics has been copied to your clipboard. You can paste it directly into GitHub Issues."
                : "ℹ️ Worker proxy not configured. Please use the Copy Report button to copy manually.";
        }
        return;
    }

    if (submitBtn) {
        submitBtn.disabled = true;
        submitBtn.textContent = "⏳ Submitting to GitHub...";
    }

    const campSelect = document.getElementById("campaign-select");
    const activeOpt = campSelect && campSelect.selectedIndex >= 0 ? campSelect.options[campSelect.selectedIndex] : null;
    const campName = activeOpt ? (activeOpt.textContent.includes(" [") ? activeOpt.textContent.split(" [")[0] : activeOpt.textContent) : "None";
    const campRuleset = activeOpt ? (activeOpt.getAttribute("data-ruleset") || "D&D 5.5e") : "D&D 5.5e";
    const snap = currentDiagnosticSnapshot || {};

    const payload = {
        title: title,
        description: desc,
        reporter: reporter || "Anonymous",
        system: {
            platform: snap.platform || "",
            os_release: snap.os_release || "",
            python_version: snap.python_version || "",
            cpu_count: snap.cpu_count || 4,
            hardware_mode: snap.hardware_mode || "CPU",
            keychain_backend: snap.keychain_backend || "Unknown"
        },
        campaign_name: campName,
        active_ruleset: campRuleset,
        logs: Array.isArray(snap.recent_logs) ? snap.recent_logs : []
    };

    try {
        const res = await fetch(bugReportProxyConfig.endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const result = await res.json().catch(() => ({}));
        if (res.ok && result.success) {
            const issueUrl = result.issue_url ? escapeHtml(result.issue_url) : "";
            const issueNum = result.issue_number ? `#${result.issue_number}` : "";
            const linkHtml = issueUrl
                ? `<a href="${issueUrl}" target="_blank" rel="noopener noreferrer">View Issue ${issueNum} on GitHub &rarr;</a>`
                : "";

            if (statusBanner) {
                statusBanner.className = "bug-report-banner success";
                statusBanner.style.display = "block";
                statusBanner.innerHTML = `✅ <strong>Issue reported successfully!</strong> Closing window...`;
            }

            setTimeout(() => {
                closeBugReportModal();
                const titleEl = document.getElementById("bug-report-title");
                const descEl = document.getElementById("bug-report-description");
                if (titleEl) titleEl.value = "";
                if (descEl) descEl.value = "";
                if (statusBanner) {
                    statusBanner.className = "bug-report-banner";
                    statusBanner.style.display = "none";
                    statusBanner.innerHTML = "";
                }
                showGlobalToast(`🎉 <strong>Bug report submitted to GitHub!</strong> Issue ${issueNum} created.${linkHtml}`, "success", 9000);
            }, 1200);
        } else {
            const errMsg = result.error || ("Server returned HTTP " + res.status);
            if (statusBanner) {
                statusBanner.className = "bug-report-banner error";
                statusBanner.style.display = "block";
                statusBanner.innerHTML = `❌ <strong>Failed to submit issue:</strong> ${escapeHtml(errMsg)}<br><div style="margin-top: 6px;"><button type="button" class="secondary" style="font-size: 0.75rem; padding: 4px 8px;" onclick="handleCopyBugReport()">📋 Copy Report to Clipboard</button></div>`;
            }
        }
    } catch (err) {
        if (statusBanner) {
            statusBanner.className = "bug-report-banner error";
            statusBanner.style.display = "block";
            statusBanner.innerHTML = `❌ <strong>Network error communicating with worker:</strong> ${escapeHtml(err.message)}<br><div style="margin-top: 6px;"><button type="button" class="secondary" style="font-size: 0.75rem; padding: 4px 8px;" onclick="handleCopyBugReport()">📋 Copy Report to Clipboard</button></div>`;
        }
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
            submitBtn.textContent = "🚀 Submit Issue";
        }
    }
}

// Global Toast System
let toastTimeoutId = null;

function showGlobalToast(messageHtml, type = "success", durationMs = 8000) {
    const toast = document.getElementById("global-toast-notification");
    const msgEl = document.getElementById("global-toast-message");
    const closeBtn = document.getElementById("global-toast-close");
    if (!toast || !msgEl) return;

    if (toastTimeoutId) {
        clearTimeout(toastTimeoutId);
        toastTimeoutId = null;
    }

    toast.className = `global-toast ${type}`;
    msgEl.innerHTML = messageHtml;
    toast.style.display = "flex";

    if (closeBtn) {
        closeBtn.onclick = () => {
            toast.style.display = "none";
            if (toastTimeoutId) {
                clearTimeout(toastTimeoutId);
                toastTimeoutId = null;
            }
        };
    }

    if (durationMs > 0) {
        toastTimeoutId = setTimeout(() => {
            toast.style.display = "none";
            toastTimeoutId = null;
        }, durationMs);
    }
}
window.showGlobalToast = showGlobalToast;

function openBugReportWithPreload(encodedTitle, encodedDesc) {
    const title = decodeURIComponent(encodedTitle || "");
    const desc = decodeURIComponent(encodedDesc || "");
    openBugReportModal(title, desc);
    const toast = document.getElementById("global-toast-notification");
    if (toast) toast.style.display = "none";
}
window.openBugReportWithPreload = openBugReportWithPreload;

// Automated Uncaught Error Interception
const recentErrorSignatures = new Set();

function setupGlobalErrorCapture() {
    // 1. Uncaught Synchronous / Runtime JS Errors
    window.addEventListener("error", (event) => {
        const filename = event.filename || "";
        if (
            filename.includes("chrome-extension://") ||
            filename.includes("moz-extension://") ||
            filename.includes("safari-extension://")
        ) {
            return;
        }

        const msg = event.message || (event.error && event.error.message) || "Script error";
        const lineno = event.lineno || 0;
        const colno = event.colno || 0;
        const stack = (event.error && event.error.stack) || "No stack trace available.";

        const signature = `${msg}:${filename}:${lineno}`;
        if (recentErrorSignatures.has(signature)) return;
        recentErrorSignatures.add(signature);
        setTimeout(() => recentErrorSignatures.delete(signature), 30000);

        const title = `[Client Error]: ${msg.slice(0, 75)}`;
        const description = [
            `### 💥 Uncaught Client Exception`,
            `**Message:** ${msg}`,
            `**File:** ${filename}:${lineno}:${colno}`,
            `**Timestamp:** ${new Date().toISOString()}`,
            "",
            "```text",
            stack,
            "```"
        ].join("\n");

        const encTitle = encodeURIComponent(title);
        const encDesc = encodeURIComponent(description);

        const toastHtml = `
            <div style="display: flex; align-items: center; justify-content: space-between; width: 100%; gap: 10px;">
                <span>⚠️ <strong>Uncaught Error:</strong> ${escapeHtml(msg.slice(0, 85))}</span>
                <button type="button" class="toast-report-btn" onclick="openBugReportWithPreload('${encTitle}', '${encDesc}')">Report Bug 🐞</button>
            </div>
        `;
        showGlobalToast(toastHtml, "error", 15000);
    });

    // 2. Unhandled Promise Rejections (e.g. failed async fetch calls)
    window.addEventListener("unhandledrejection", (event) => {
        const reason = event.reason;
        if (reason && reason.name === "AbortError") return;

        const msg = (reason && (reason.message || reason.statusText)) || String(reason || "Unhandled Promise Rejection");
        const stack = (reason && reason.stack) || String(reason || "");

        if (
            stack.includes("chrome-extension://") ||
            stack.includes("moz-extension://")
        ) {
            return;
        }

        const signature = `rejection:${msg}:${stack.slice(0, 60)}`;
        if (recentErrorSignatures.has(signature)) return;
        recentErrorSignatures.add(signature);
        setTimeout(() => recentErrorSignatures.delete(signature), 30000);

        const title = `[Async Rejection]: ${msg.slice(0, 75)}`;
        const description = [
            `### 💥 Unhandled Promise Rejection`,
            `**Message:** ${msg}`,
            `**Timestamp:** ${new Date().toISOString()}`,
            "",
            "```text",
            stack,
            "```"
        ].join("\n");

        const encTitle = encodeURIComponent(title);
        const encDesc = encodeURIComponent(description);

        const toastHtml = `
            <div style="display: flex; align-items: center; justify-content: space-between; width: 100%; gap: 10px;">
                <span>⚠️ <strong>Async Error:</strong> ${escapeHtml(msg.slice(0, 85))}</span>
                <button type="button" class="toast-report-btn" onclick="openBugReportWithPreload('${encTitle}', '${encDesc}')">Report Bug 🐞</button>
            </div>
        `;
        showGlobalToast(toastHtml, "error", 15000);
    });
}

// --- Version, Update Notification Badge & Changelog Manager ---
const SEEN_VERSION_STORAGE_KEY = "gm_assistant_seen_version";
const SEEN_COMMIT_STORAGE_KEY = "gm_assistant_seen_commit";

let appVersionPayload = null;
let hasUnreadAppUpdate = false;
let previousSeenVersion = null;
let activeChangelogFilter = "all";
let currentAboutTab = "overview";

function compareSemverStrings(vA, vB) {
    const cleanA = String(vA || "0.0.0").replace(/^v/i, "").split("-")[0].split(".").map((n) => parseInt(n, 10) || 0);
    const cleanB = String(vB || "0.0.0").replace(/^v/i, "").split("-")[0].split(".").map((n) => parseInt(n, 10) || 0);
    for (let i = 0; i < 3; i++) {
        const a = cleanA[i] || 0;
        const b = cleanB[i] || 0;
        if (a > b) return 1;
        if (a < b) return -1;
    }
    return 0;
}

async function initVersionAndUpdateCheck() {
    try {
        const res = await fetch("/api/system/version");
        if (!res.ok) return;
        const data = await res.json();
        if (!data || typeof data !== "object") return;

        appVersionPayload = data;
        window.appVersionPayload = data;

        const currentVer = String(data.version || "1.3.2");
        const currentCommit = data.git_commit ? String(data.git_commit) : null;
        const currentBranch = data.git_branch ? String(data.git_branch) : null;

        const headerVerEl = document.getElementById("about-app-version-label");
        if (headerVerEl) headerVerEl.textContent = `v${currentVer}`;

        const modalVerEl = document.getElementById("about-modal-version-badge");
        if (modalVerEl) modalVerEl.textContent = `v${currentVer}`;

        const modalCommitEl = document.getElementById("about-modal-commit-badge");
        if (modalCommitEl) {
            if (currentCommit) {
                modalCommitEl.textContent = `${currentBranch || "git"} @ ${currentCommit}`;
                modalCommitEl.style.display = "inline-block";
            } else {
                modalCommitEl.style.display = "none";
            }
        }

        let storedVer = null;
        let storedCommit = null;
        try {
            const urlParams = new URLSearchParams(window.location.search);
            if (urlParams.has("reset_version")) {
                localStorage.removeItem(SEEN_VERSION_STORAGE_KEY);
                localStorage.removeItem(SEEN_COMMIT_STORAGE_KEY);
            } else if (urlParams.has("sim_version")) {
                const simV = urlParams.get("sim_version");
                if (simV) localStorage.setItem(SEEN_VERSION_STORAGE_KEY, simV);
            }
            storedVer = localStorage.getItem(SEEN_VERSION_STORAGE_KEY);
            storedCommit = localStorage.getItem(SEEN_COMMIT_STORAGE_KEY);
        } catch (e) {}

        previousSeenVersion = storedVer;

        const isFirstVisit = !storedVer;
        const isNewerVersion = storedVer && storedVer !== currentVer;
        const isNewerCommit = Boolean(currentCommit && storedCommit && storedCommit !== currentCommit);

        hasUnreadAppUpdate = Boolean(isFirstVisit || isNewerVersion || isNewerCommit);

        updateNotificationBadgesUI(currentVer, currentCommit, isFirstVisit, isNewerVersion, isNewerCommit);
        renderChangelogTimeline(activeChangelogFilter);
        renderGitTelemetrySection(data);

        if (isNewerVersion || isNewerCommit) {
            const updateMsg = isNewerVersion
                ? `✨ <strong>App Updated to v${escapeHtml(currentVer)}!</strong> New features and fixes are live.`
                : `✨ <strong>Client Updated (${escapeHtml(currentCommit)})!</strong> Latest changes pulled.`;
            const toastHtml = `
                <div style="display: flex; align-items: center; justify-content: space-between; width: 100%; gap: 10px;">
                    <span>${updateMsg}</span>
                    <button type="button" class="toast-report-btn" onclick="openAboutModal('changelog')">What's New 🆕</button>
                </div>
            `;
            showGlobalToast(toastHtml, "info", 10000);
        }
    } catch (err) {
        console.warn("Version check skipped:", err);
    }
}

function updateNotificationBadgesUI(currentVer, currentCommit, isFirstVisit, isNewerVersion, isNewerCommit) {
    const redDot = document.getElementById("about-update-dot");
    const tabNewBadge = document.getElementById("about-tab-changelog-badge");
    const alertBanner = document.getElementById("about-update-alert-banner");
    const alertTitle = document.getElementById("about-update-alert-title");
    const alertDesc = document.getElementById("about-update-alert-desc");

    if (hasUnreadAppUpdate) {
        if (redDot) redDot.style.display = "inline-block";
        if (tabNewBadge) tabNewBadge.style.display = "inline-block";
        if (alertBanner) alertBanner.style.display = "flex";

        if (isNewerVersion && previousSeenVersion) {
            if (alertTitle) alertTitle.textContent = `🎉 Updated from v${previousSeenVersion} to v${currentVer}!`;
            if (alertDesc) alertDesc.textContent = `Your client automatically updated with the latest features and fixes. Items added since v${previousSeenVersion} are highlighted as NEW below.`;
        } else if (isNewerCommit && currentCommit) {
            if (alertTitle) alertTitle.textContent = `✨ Client Updated to Commit ${currentCommit} (v${currentVer})`;
            if (alertDesc) alertDesc.textContent = `Your client pulled the latest changes from the repository.`;
        } else if (isFirstVisit) {
            const pullState = appVersionPayload && appVersionPayload.last_pull_state;
            if (pullState && pullState.previous_commit && pullState.current_commit && pullState.previous_commit !== pullState.current_commit) {
                if (alertTitle) alertTitle.textContent = `🎉 Client Auto-Updated (${pullState.previous_commit} → ${pullState.current_commit})!`;
                if (alertDesc) alertDesc.textContent = `You are now running v${currentVer}. Review the latest additions and full release history below.`;
            } else {
                if (alertTitle) alertTitle.textContent = `✨ Welcome to GM Assistant v${currentVer}!`;
                if (alertDesc) alertDesc.textContent = `Explore the core features and release notes in the What's New tab.`;
            }
        }
    } else {
        if (redDot) redDot.style.display = "none";
        if (tabNewBadge) tabNewBadge.style.display = "none";
        if (alertBanner) alertBanner.style.display = "none";
    }
}

function renderChangelogTimeline(filterCategory = "all") {
    activeChangelogFilter = filterCategory || "all";
    const container = document.getElementById("about-changelog-timeline");
    if (!container) return;

    const releases = (appVersionPayload && Array.isArray(appVersionPayload.releases)) ? appVersionPayload.releases : [];
    if (releases.length === 0) {
        container.innerHTML = `<div style="color: var(--color-text-muted); font-size: 0.82rem; padding: 12px;">No release notes found.</div>`;
        return;
    }

    const cardsHtml = [];

    releases.forEach((rel, idx) => {
        const ver = String(rel.version || "0.0.0");
        const date = String(rel.date || "");
        const title = String(rel.title || "");
        const summary = String(rel.summary || "");
        const allChanges = Array.isArray(rel.changes) ? rel.changes : [];

        const filteredChanges = activeChangelogFilter === "all"
            ? allChanges
            : allChanges.filter((c) => String(c.category || "").toLowerCase() === activeChangelogFilter.toLowerCase());

        if (filteredChanges.length === 0) return;

        let isNewRelease = false;
        if (hasUnreadAppUpdate) {
            if (previousSeenVersion) {
                isNewRelease = compareSemverStrings(ver, previousSeenVersion) > 0;
            } else if (idx === 0) {
                isNewRelease = true;
            }
        }

        const isLatest = idx === 0;

        const itemsHtml = filteredChanges.map((ch) => {
            const cat = String(ch.category || "Changed");
            const catClass = `cat-${cat.toLowerCase()}`;
            const area = ch.area ? `<strong style="color: var(--color-text);">${escapeHtml(ch.area)}:</strong> ` : "";
            return `
                <li class="changelog-item-row">
                    <span class="changelog-cat-badge ${escapeHtml(catClass)}">${escapeHtml(cat)}</span>
                    <div>${area}${escapeHtml(ch.description || "")}</div>
                </li>
            `;
        }).join("");

        cardsHtml.push(`
            <div class="changelog-release-card ${isNewRelease ? "is-new-release" : ""}">
                <div class="changelog-release-header">
                    <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                        <span class="changelog-version-badge">v${escapeHtml(ver)}</span>
                        ${isNewRelease ? `<span class="changelog-new-release-tag">NEW</span>` : ""}
                        ${isLatest ? `<span class="changelog-latest-release-tag">Latest Release</span>` : ""}
                        <h4 class="changelog-release-title">${escapeHtml(title)}</h4>
                    </div>
                    <span class="changelog-release-date">📅 ${escapeHtml(date)}</span>
                </div>
                ${summary ? `<p class="changelog-release-summary">${escapeHtml(summary)}</p>` : ""}
                <ul class="changelog-items-list">
                    ${itemsHtml}
                </ul>
            </div>
        `);
    });

    if (cardsHtml.length === 0) {
        container.innerHTML = `<div style="color: var(--color-text-muted); font-size: 0.82rem; padding: 12px; text-align: center;">No "${escapeHtml(activeChangelogFilter)}" entries found in the changelog.</div>`;
    } else {
        container.innerHTML = cardsHtml.join("");
    }
}

function renderGitTelemetrySection(data) {
    const detailsEl = document.getElementById("about-git-telemetry-details");
    const metaEl = document.getElementById("about-git-telemetry-meta");
    const listEl = document.getElementById("about-git-commits-list");
    if (!detailsEl || !metaEl || !listEl) return;

    const commits = Array.isArray(data.recent_commits) ? data.recent_commits : [];
    if (!data.git_commit && commits.length === 0) {
        detailsEl.style.display = "none";
        return;
    }

    detailsEl.style.display = "block";
    const pullInfo = data.last_pull_state && data.last_pull_state.updated_at
        ? ` | Last Auto-Pull: ${escapeHtml(data.last_pull_state.previous_commit || "?")} → ${escapeHtml(data.last_pull_state.current_commit || "?")} (${escapeHtml(data.last_pull_state.updated_at)})`
        : "";
    metaEl.innerHTML = `<strong>Active Branch:</strong> <code>${escapeHtml(data.git_branch || "unknown")}</code> | <strong>HEAD Commit:</strong> <code>${escapeHtml(data.git_commit || "unknown")}</code>${pullInfo}`;

    listEl.innerHTML = commits.map((c) => `
        <div style="display: flex; gap: 8px; border-bottom: 1px solid rgba(255,255,255,0.04); padding-bottom: 3px;">
            <span style="color: var(--accent-gold); flex-shrink: 0;">${escapeHtml(c.hash || "")}</span>
            <span style="color: var(--color-text-muted); flex-shrink: 0;">${escapeHtml(c.date || "")}</span>
            <span style="color: var(--color-text);">${escapeHtml(c.subject || "")}</span>
        </div>
    `).join("");
}

function switchAboutModalTab(tabName) {
    currentAboutTab = tabName === "changelog" ? "changelog" : "overview";

    const btnOverview = document.getElementById("about-tab-btn-overview");
    const btnChangelog = document.getElementById("about-tab-btn-changelog");
    const paneOverview = document.getElementById("about-pane-overview");
    const paneChangelog = document.getElementById("about-pane-changelog");

    if (currentAboutTab === "changelog") {
        if (btnOverview) btnOverview.classList.remove("active");
        if (btnChangelog) btnChangelog.classList.add("active");
        if (paneOverview) paneOverview.style.display = "none";
        if (paneChangelog) paneChangelog.style.display = "flex";
    } else {
        if (btnOverview) btnOverview.classList.add("active");
        if (btnChangelog) btnChangelog.classList.remove("active");
        if (paneOverview) paneOverview.style.display = "flex";
        if (paneChangelog) paneChangelog.style.display = "none";
    }
}
window.switchAboutModalTab = switchAboutModalTab;

function markUpdatesAsSeen() {
    if (!appVersionPayload) return;
    try {
        if (appVersionPayload.version) {
            localStorage.setItem(SEEN_VERSION_STORAGE_KEY, String(appVersionPayload.version));
        }
        if (appVersionPayload.git_commit) {
            localStorage.setItem(SEEN_COMMIT_STORAGE_KEY, String(appVersionPayload.git_commit));
        }
    } catch (e) {}

    hasUnreadAppUpdate = false;
    previousSeenVersion = appVersionPayload.version ? String(appVersionPayload.version) : previousSeenVersion;
    updateNotificationBadgesUI(appVersionPayload.version, appVersionPayload.git_commit, false, false, false);
    renderChangelogTimeline(activeChangelogFilter);
}
window.markUpdatesAsSeen = markUpdatesAsSeen;

async function loadRuntimeStatusIntoAboutModal(refresh = false) {
    const modelsEl = document.getElementById("about-runtime-models");
    const updatesEl = document.getElementById("about-runtime-updates");
    const backupsEl = document.getElementById("about-runtime-backups");
    const pluginsEl = document.getElementById("about-runtime-plugins");
    const dataDirEl = document.getElementById("about-runtime-datadir");
    const optInsEl = document.getElementById("about-opt-in-modules");
    const refreshBtn = document.getElementById("about-check-updates-btn");
    if (!modelsEl) return;

    if (refresh && refreshBtn) {
        refreshBtn.disabled = true;
        refreshBtn.textContent = "Checking...";
    }
    try {
        const res = await fetch(`/api/system/runtime-status${refresh ? "?refresh=true" : ""}`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();

        const models = (data.models && data.models.models) || {};
        const warnings = (data.models && data.models.deprecation_warnings) || [];
        const warnHtml = warnings.length
            ? ` <span style="color: #f39c12; font-weight: 600;">(Fallback active: ${escapeHtml(warnings[0].message || "retired model")})</span>`
            : "";
        modelsEl.innerHTML = `<strong>Active AI Models</strong> (${escapeHtml((data.models && data.models.source) || "bundled")}): Text <code>${escapeHtml(models.text_primary || "")}</code> (fallback <code>${escapeHtml(models.text_fallback || "")}</code>) &middot; Image <code>${escapeHtml(models.image_primary || "")}</code> (fallback <code>${escapeHtml(models.image_fallback || "")}</code>)${warnHtml}`;

        if (updatesEl && data.updates) {
            const u = data.updates;
            if (u.update_available && u.release_url) {
                updatesEl.innerHTML = `<strong>Updates:</strong> <a href="${escapeHtml(u.release_url)}" target="_blank" rel="noopener noreferrer" style="color: var(--accent-gold); text-decoration: underline;">New release v${escapeHtml(u.latest_version || "")} available</a> (current v${escapeHtml(u.current_version || data.app_version || "")}).`;
            } else if (u.error) {
                updatesEl.textContent = `Updates: v${u.current_version || data.app_version || ""} (offline or check skipped).`;
            } else {
                updatesEl.textContent = `Updates: Up to date (v${u.current_version || data.app_version || ""}).`;
            }
        }

        if (backupsEl && data.backups) {
            const b = data.backups;
            backupsEl.textContent = b.count > 0
                ? `SQLite Pre-Migration Backups: ${b.count} stored (latest: ${b.latest_file}).`
                : "SQLite Pre-Migration Backups: Auto-created automatically on version upgrades (last 5 kept).";
        }

        if (pluginsEl) {
            if (data.plugins_disabled) {
                pluginsEl.textContent = "Installed Plugins: Disabled (Core-only mode via GM_ASSISTANT_DISABLE_PLUGINS=1).";
            } else if (Array.isArray(data.plugins) && data.plugins.length > 0) {
                pluginsEl.textContent = "Installed Plugins: " + data.plugins.map((p) => `${p.name} v${p.version || "1.0.0"}`).join(", ");
            } else {
                pluginsEl.textContent = "Installed Plugins: Core-only mode (no local plugins installed in backend/plugins/).";
            }
        }

        if (dataDirEl) {
            dataDirEl.innerHTML = `<strong>Install Mode:</strong> ${escapeHtml(data.install_mode || "repo")} &middot; <strong>Python:</strong> v${escapeHtml(data.python_version || "")} &middot; <strong>Data Dir:</strong> <code>${escapeHtml(data.data_dir || "")}</code>`;
        }

        if (optInsEl && Array.isArray(data.opt_in_modules) && data.opt_in_modules.length > 0) {
            optInsEl.innerHTML = data.opt_in_modules.map((m) => {
                const badge = m.status === "installed" || m.status === "active" ? "✅" : "⚙️";
                return `<li>${badge} <strong>${escapeHtml(m.name)}</strong> (<em>${escapeHtml(m.policy)}</em>): ${escapeHtml(m.details)}</li>`;
            }).join("");
        }
    } catch (err) {
        modelsEl.textContent = "Runtime status unavailable (check backend connection).";
    } finally {
        if (refreshBtn) {
            refreshBtn.disabled = false;
            refreshBtn.textContent = "🔄 Check for Updates";
        }
    }
}

function openAboutModal(preferredTab = null) {
    const modal = document.getElementById("about-modal");
    if (!modal) return;

    const targetTab = preferredTab || (hasUnreadAppUpdate ? "changelog" : "overview");
    switchAboutModalTab(targetTab);
    modal.classList.add("active");
    loadRuntimeStatusIntoAboutModal(false);
}
window.openAboutModal = openAboutModal;

function closeAboutModal() {
    const modal = document.getElementById("about-modal");
    if (modal) modal.classList.remove("active");
    if (currentAboutTab === "changelog" && hasUnreadAppUpdate) {
        markUpdatesAsSeen();
    }
}
window.closeAboutModal = closeAboutModal;

