// TTRPG GM Assistant - Unified Campaign Setup, Onboarding & Catch-Up Wizard Controller

(function () {
    const CampaignWizard = {
        currentStep: 1,
        maxSteps: 4,
        wizardMode: "create",       // "create" | "edit"
        campaignType: "fresh",      // "fresh" | "catchup"
        activeCampaignId: null,
        activeCampaignData: null,
        stagedRulebooks: [],        // [{ title: "...", content: "..." }]
        campaignDocuments: [],      // [{ title: "...", content: "...", word_count: 0 }]
        parsedSessions: [],
        step2Providers: [],
        registerStep2Provider(provider) {
            if (provider && !this.step2Providers.includes(provider)) {
                this.step2Providers.push(provider);
            }
        },
        parsedRosterPlayers: [],
        partyOverview: "",
        characterDossiers: [],
        rawRosterSnapshot: "",
        extractedEntities: [],
        hasRunExtraction: false,
        activeProposalFilter: "all",
        providerStatus: null,
        vaultProfiles: [],


        init() {
            this.bindEvents();
        },

        bindEvents() {
            // Open Wizard button
            const openBtn = document.getElementById("open-campaign-wizard-btn");
            if (openBtn) {
                openBtn.addEventListener("click", () => this.open());
            }

            // Revisit Wizard button from Settings
            const settingsWizardBtn = document.getElementById("settings-open-wizard-btn");
            if (settingsWizardBtn) {
                settingsWizardBtn.addEventListener("click", () => this.open("edit"));
            }

            // Close buttons
            const closeX = document.getElementById("close-campaign-wizard-x");
            if (closeX) closeX.addEventListener("click", () => this.close());
            const cancelBtn = document.getElementById("wizard-cancel-btn");
            if (cancelBtn) cancelBtn.addEventListener("click", () => this.close());

            // Mode Switcher (Create New vs Edit Active)
            const modeCreateBtn = document.getElementById("wizard-mode-create-btn");
            const modeEditBtn = document.getElementById("wizard-mode-edit-btn");
            if (modeCreateBtn) {
                modeCreateBtn.addEventListener("click", () => this.setWizardMode("create"));
            }
            if (modeEditBtn) {
                modeEditBtn.addEventListener("click", () => this.setWizardMode("edit"));
            }

            // Campaign Archetype Radios (Fresh Session 0 vs Ongoing Catch-Up)
            const radioFresh = document.getElementById("wizard-radio-fresh");
            const radioCatchup = document.getElementById("wizard-radio-catchup");
            const cardFresh = document.getElementById("wizard-card-fresh");
            const cardCatchup = document.getElementById("wizard-card-catchup");

            if (radioFresh && radioCatchup) {
                const updateArchetypeUI = () => {
                    const isFresh = radioFresh.checked;
                    this.campaignType = isFresh ? "fresh" : "catchup";

                    if (cardFresh) {
                        cardFresh.style.borderColor = isFresh ? "var(--accent-green)" : "var(--border-color)";
                        cardFresh.style.background = isFresh ? "rgba(46,204,113,0.08)" : "rgba(255,255,255,0.02)";
                    }
                    if (cardCatchup) {
                        cardCatchup.style.borderColor = !isFresh ? "var(--accent-gold)" : "var(--border-color)";
                        cardCatchup.style.background = !isFresh ? "rgba(212,175,55,0.08)" : "rgba(255,255,255,0.02)";
                    }

                    // Update Step 3 visibility based on archetype
                    const freshSection = document.getElementById("wizard-fresh-history-section");
                    const catchupSection = document.getElementById("wizard-catchup-history-section");
                    if (freshSection && catchupSection) {
                        freshSection.style.display = isFresh ? "flex" : "none";
                        catchupSection.style.display = isFresh ? "none" : "flex";
                    }
                };

                radioFresh.addEventListener("change", updateArchetypeUI);
                radioCatchup.addEventListener("change", updateArchetypeUI);
            }

            // Quickstart Demo button
            const demoBtn = document.getElementById("wizard-demo-btn");
            if (demoBtn) {
                demoBtn.addEventListener("click", () => this.loadQuickstartDemo());
            }

            // Step Navigation Tabs
            document.querySelectorAll(".wizard-step-tab").forEach(tab => {
                tab.addEventListener("click", () => {
                    const step = parseInt(tab.getAttribute("data-step"), 10);
                    if (this.validateStep(this.currentStep)) {
                        this.goToStep(step);
                    }
                });
            });

            // Prev & Next Buttons
            const prevBtn = document.getElementById("wizard-prev-btn");
            if (prevBtn) prevBtn.addEventListener("click", () => this.prevStep());
            const nextBtn = document.getElementById("wizard-next-btn");
            if (nextBtn) nextBtn.addEventListener("click", () => this.nextStep());
            const commitBtn = document.getElementById("wizard-commit-btn");
            if (commitBtn) commitBtn.addEventListener("click", () => this.commitCampaign());

            // Ruleset change listener: Custom toggle & Non-5e warning
            const rulesetSelect = document.getElementById("wizard-ruleset");
            const customRuleset = document.getElementById("wizard-custom-ruleset");
            if (rulesetSelect) {
                rulesetSelect.addEventListener("change", () => this.onRulesetChange());
            }

            // Rulebook file browse & dropzone handling
            const rulebookBrowseBtn = document.getElementById("wizard-rulebook-browse-btn");
            const rulebookFileInput = document.getElementById("wizard-rulebook-file-input");
            if (rulebookBrowseBtn && rulebookFileInput) {
                rulebookBrowseBtn.addEventListener("click", () => rulebookFileInput.click());
                rulebookFileInput.addEventListener("change", (e) => this.handleRulebookFileSelection(e.target.files));
            }

            // Genre inspiration chips in Step 1
            document.querySelectorAll(".wizard-genre-chip").forEach(chip => {
                chip.addEventListener("click", (e) => {
                    const genre = chip.getAttribute("data-genre");
                    this.applyGenreBlurb(genre);
                });
            });

            // Classic Party Quick-Add button in Step 2
            const classicPartyBtn = document.getElementById("wizard-add-classic-party-btn");
            if (classicPartyBtn) {
                classicPartyBtn.addEventListener("click", () => this.addClassicParty());
            }

            // Step 2 Roster Upload & Smart Parse
            const uploadRosterBtn = document.getElementById("wizard-upload-roster-btn");
            const rosterFileInput = document.getElementById("wizard-roster-file-input");
            if (uploadRosterBtn && rosterFileInput) {
                uploadRosterBtn.addEventListener("click", () => rosterFileInput.click());
                rosterFileInput.addEventListener("change", (e) => this.handleRosterFileSelection(e.target.files));
            }
            const parseRosterBtn = document.getElementById("wizard-parse-roster-btn");
            if (parseRosterBtn) {
                parseRosterBtn.addEventListener("click", () => this.parseRosterTextIfNeeded(true));
            }

            // Provider selection & guidance update
            const providerSelect = document.getElementById("wizard-provider-select");
            if (providerSelect) {
                providerSelect.addEventListener("change", () => this.updateProviderGuidance());
            }

            // Historical Recaps Mode Switcher (Files vs Monolith)
            const modeFilesBtn = document.getElementById("wizard-mode-files-btn");
            const modeMonolithBtn = document.getElementById("wizard-mode-monolith-btn");
            const filesSection = document.getElementById("wizard-files-upload-section");
            const monolithSection = document.getElementById("wizard-monolith-upload-section");

            if (modeFilesBtn && modeMonolithBtn && filesSection && monolithSection) {
                modeFilesBtn.addEventListener("click", () => {
                    modeFilesBtn.classList.add("active");
                    modeMonolithBtn.classList.remove("active");
                    filesSection.style.display = "block";
                    monolithSection.style.display = "none";
                });

                modeMonolithBtn.addEventListener("click", () => {
                    modeMonolithBtn.classList.add("active");
                    modeFilesBtn.classList.remove("active");
                    filesSection.style.display = "none";
                    monolithSection.style.display = "flex";
                });
            }

            // Toggle Full History in Fresh Mode
            const toggleHistoryBtn = document.getElementById("wizard-toggle-full-history-btn");
            if (toggleHistoryBtn) {
                toggleHistoryBtn.addEventListener("click", () => {
                    const catchupSection = document.getElementById("wizard-catchup-history-section");
                    if (catchupSection) {
                        catchupSection.style.display = "flex";
                        toggleHistoryBtn.style.display = "none";
                    }
                });
            }

            // File Dropzone & Browse File Input for Session Recaps
            const dropzone = document.getElementById("wizard-dropzone");
            const fileInput = document.getElementById("wizard-files-input");
            const browseBtn = document.getElementById("wizard-browse-files-btn");

            if (browseBtn && fileInput) {
                browseBtn.addEventListener("click", () => fileInput.click());
            }

            if (fileInput) {
                fileInput.addEventListener("change", (e) => this.handleFileSelection(e.target.files));
            }

            if (dropzone) {
                dropzone.addEventListener("dragover", (e) => {
                    e.preventDefault();
                    dropzone.style.background = "rgba(212,175,55,0.12)";
                });
                dropzone.addEventListener("dragleave", (e) => {
                    e.preventDefault();
                    dropzone.style.background = "rgba(212,175,55,0.03)";
                });
                dropzone.addEventListener("drop", (e) => {
                    e.preventDefault();
                    dropzone.style.background = "rgba(212,175,55,0.03)";
                    if (e.dataTransfer && e.dataTransfer.files) {
                        this.handleFileSelection(e.dataTransfer.files);
                    }
                });
            }

            // Monolith parse button
            const parseMonolithBtn = document.getElementById("wizard-parse-monolith-btn");
            if (parseMonolithBtn) {
                parseMonolithBtn.addEventListener("click", () => this.parseMonolithicText());
            }

            // Clear sessions button
            const clearSessionsBtn = document.getElementById("wizard-clear-sessions-btn");
            if (clearSessionsBtn) {
                clearSessionsBtn.addEventListener("click", () => {
                    this.parsedSessions = [];
                    this.renderSessionsTable();
                });
            }

            // Run Extraction / Discovery button in Step 4
            const runExtractBtn = document.getElementById("wizard-run-extract-btn");
            if (runExtractBtn) {
                runExtractBtn.addEventListener("click", () => this.runLoreExtractionOrSeeding());
            }

            // Skip AI extraction button (Save Raw Records)
            const skipExtractBtn = document.getElementById("wizard-skip-extract-btn");
            if (skipExtractBtn) {
                skipExtractBtn.addEventListener("click", () => {
                    this._bypassExtractionGuard = true;
                    const commitBtn = document.getElementById("wizard-commit-btn");
                    if (commitBtn) commitBtn.click();
                });
            }

            // Top API Key Banner Guide & Toggle Buttons
            const apiGuideBtn = document.getElementById("wizard-api-guide-btn");
            const apiGuideDetails = document.getElementById("wizard-api-guide-details");
            if (apiGuideBtn && apiGuideDetails) {
                apiGuideBtn.addEventListener("click", () => {
                    const isVisible = apiGuideDetails.style.display === "block";
                    apiGuideDetails.style.display = isVisible ? "none" : "block";
                });
            }

            const toggleKeyRowBtn = document.getElementById("wizard-toggle-key-input-btn");
            const keyInputRow = document.getElementById("wizard-api-key-input-row");
            if (toggleKeyRowBtn && keyInputRow) {
                toggleKeyRowBtn.addEventListener("click", () => {
                    const isVisible = keyInputRow.style.display === "flex";
                    keyInputRow.style.display = isVisible ? "none" : "flex";
                });
            }

            const bannerKeyInput = document.getElementById("wizard-banner-key-input");
            const step1KeyInput = document.getElementById("wizard-step1-api-key-input");
            if (bannerKeyInput && step1KeyInput) {
                bannerKeyInput.addEventListener("input", () => {
                    step1KeyInput.value = bannerKeyInput.value;
                    const vaultSel = document.getElementById("wizard-vault-key-select");
                    if (vaultSel && bannerKeyInput.value.trim()) {
                        vaultSel.value = "__new__";
                        this.toggleWizardNewKeyRow();
                    }
                    this.checkProviderStatus();
                });
                step1KeyInput.addEventListener("input", () => {
                    bannerKeyInput.value = step1KeyInput.value;
                    this.checkProviderStatus();
                });
            }

            const wizardVaultSelect = document.getElementById("wizard-vault-key-select");
            if (wizardVaultSelect) {
                wizardVaultSelect.addEventListener("change", () => {
                    this.toggleWizardNewKeyRow();
                    this.checkProviderStatus();
                });
            }

            const saveKeyBtn = document.getElementById("wizard-save-key-btn");
            if (saveKeyBtn) {
                saveKeyBtn.addEventListener("click", async () => {
                    const bannerInput = document.getElementById("wizard-banner-key-input");
                    const s1Input = document.getElementById("wizard-step1-api-key-input");
                    const s1Label = document.getElementById("wizard-step1-api-key-label");
                    const saveMsg = document.getElementById("wizard-key-save-msg");
                    const enteredKey = (bannerInput?.value || s1Input?.value || "").trim();
                    const enteredLabel = (s1Label?.value || "").trim();
                    if (!enteredKey) {
                        alert("Please enter a valid Gemini API key.");
                        return;
                    }
                    let newProfileId = null;
                    try {
                        if (this.wizardMode === "edit" && this.activeCampaignId) {
                            const res = await fetch(`/api/campaigns/${this.activeCampaignId}/settings/api-key`, {
                                method: "PUT",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ gemini_api_key: enteredKey, label: enteredLabel || null })
                            });
                            if (!res.ok) throw new Error("Failed to save key.");
                            const d = await res.json();
                            newProfileId = d?.status?.profile_id || null;
                            if (this.activeCampaignData && newProfileId) {
                                this.activeCampaignData.has_gemini_api_key = true;
                                this.activeCampaignData.gemini_key_profile_id = newProfileId;
                            }
                        } else {
                            const res = await fetch("/api/campaigns/vault/api-keys", {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ api_key: enteredKey, label: enteredLabel || null })
                            });
                            if (!res.ok) throw new Error("Failed to save key to vault.");
                            const d = await res.json();
                            newProfileId = d?.profile?.id || null;
                            if (Array.isArray(d?.profiles)) {
                                this.vaultProfiles = d.profiles;
                            }
                        }
                    } catch (err) {
                        alert("Could not save API key: " + err.message);
                        return;
                    }
                    if (bannerInput) bannerInput.value = "";
                    if (s1Input) s1Input.value = "";
                    if (s1Label) s1Label.value = "";
                    await this.checkProviderStatus();
                    if (newProfileId) {
                        this.populateVaultKeySelect(this.vaultProfiles, `vault:${newProfileId}`);
                        await this.checkProviderStatus();
                    }
                    if (saveMsg) {
                        saveMsg.style.display = "inline";
                        setTimeout(() => { saveMsg.style.display = "none"; }, 3000);
                    }
                });
            }

            // Step 3 Sub-tabs (1. Historical Sessions vs 2. World Documents)
            const tabSessionsBtn = document.getElementById("wizard-tab-sessions-btn");
            const tabDocsBtn = document.getElementById("wizard-tab-documents-btn");
            const sessionsContainer = document.getElementById("wizard-sessions-ingest-container");
            const docsContainer = document.getElementById("wizard-documents-ingest-container");

            if (tabSessionsBtn && tabDocsBtn && sessionsContainer && docsContainer) {
                tabSessionsBtn.addEventListener("click", () => {
                    tabSessionsBtn.classList.add("active");
                    tabSessionsBtn.style.borderColor = "var(--accent-gold)";
                    tabSessionsBtn.style.color = "var(--accent-gold)";
                    tabSessionsBtn.style.background = "rgba(212,175,55,0.15)";
                    tabDocsBtn.classList.remove("active");
                    tabDocsBtn.style.borderColor = "";
                    tabDocsBtn.style.color = "";
                    tabDocsBtn.style.background = "";
                    sessionsContainer.style.display = "flex";
                    docsContainer.style.display = "none";
                });

                tabDocsBtn.addEventListener("click", () => {
                    tabDocsBtn.classList.add("active");
                    tabDocsBtn.style.borderColor = "var(--accent-gold)";
                    tabDocsBtn.style.color = "var(--accent-gold)";
                    tabDocsBtn.style.background = "rgba(212,175,55,0.15)";
                    tabSessionsBtn.classList.remove("active");
                    tabSessionsBtn.style.borderColor = "";
                    tabSessionsBtn.style.color = "";
                    tabSessionsBtn.style.background = "";
                    docsContainer.style.display = "flex";
                    sessionsContainer.style.display = "none";
                });
            }

            // Document Ingestion Mode: Upload Files vs Paste Text
            const docModeUploadBtn = document.getElementById("wizard-doc-mode-upload-btn");
            const docModePasteBtn = document.getElementById("wizard-doc-mode-paste-btn");
            const docsUploadSec = document.getElementById("wizard-docs-upload-section");
            const docsPasteSec = document.getElementById("wizard-docs-paste-section");

            if (docModeUploadBtn && docModePasteBtn && docsUploadSec && docsPasteSec) {
                docModeUploadBtn.addEventListener("click", () => {
                    docModeUploadBtn.classList.add("active");
                    docModePasteBtn.classList.remove("active");
                    docsUploadSec.style.display = "block";
                    docsPasteSec.style.display = "none";
                });

                docModePasteBtn.addEventListener("click", () => {
                    docModePasteBtn.classList.add("active");
                    docModeUploadBtn.classList.remove("active");
                    docsUploadSec.style.display = "none";
                    docsPasteSec.style.display = "flex";
                });
            }

            // Document File Input & Dropzone
            const docsBrowseBtn = document.getElementById("wizard-browse-docs-btn");
            const docsFileInput = document.getElementById("wizard-docs-file-input");
            const docsDropzone = document.getElementById("wizard-docs-dropzone");

            if (docsBrowseBtn && docsFileInput) {
                docsBrowseBtn.addEventListener("click", () => docsFileInput.click());
            }
            if (docsFileInput) {
                docsFileInput.addEventListener("change", (e) => this.handleDocumentFileSelection(e.target.files));
            }
            if (docsDropzone) {
                docsDropzone.addEventListener("dragover", (e) => {
                    e.preventDefault();
                    docsDropzone.style.background = "rgba(212,175,55,0.12)";
                });
                docsDropzone.addEventListener("dragleave", (e) => {
                    e.preventDefault();
                    docsDropzone.style.background = "rgba(212,175,55,0.03)";
                });
                docsDropzone.addEventListener("drop", (e) => {
                    e.preventDefault();
                    docsDropzone.style.background = "rgba(212,175,55,0.03)";
                    if (e.dataTransfer && e.dataTransfer.files) {
                        this.handleDocumentFileSelection(e.dataTransfer.files);
                    }
                });
            }

            // Add Manual Document Button
            const addDocBtn = document.getElementById("wizard-add-doc-btn");
            if (addDocBtn) {
                addDocBtn.addEventListener("click", () => {
                    const titleInp = document.getElementById("wizard-doc-title-input");
                    const textInp = document.getElementById("wizard-doc-text-input");
                    const title = titleInp ? titleInp.value.trim() : "";
                    const content = textInp ? textInp.value.trim() : "";
                    if (!content) {
                        alert("Please enter or paste your document content.");
                        return;
                    }
                    this.addCampaignDocument(title || "Campaign Lore Document", content);
                    if (titleInp) titleInp.value = "";
                    if (textInp) textInp.value = "";
                });
            }

            // Clear Documents Button
            const clearDocsBtn = document.getElementById("wizard-clear-docs-btn");
            if (clearDocsBtn) {
                clearDocsBtn.addEventListener("click", () => {
                    this.campaignDocuments = [];
                    this.renderDocumentsList();
                });
            }

            // Step 4 Proposal Actions: Add Candidate, Select All, Deselect All, Filters
            const addCandidateBtn = document.getElementById("wizard-add-candidate-btn");
            if (addCandidateBtn) {
                addCandidateBtn.addEventListener("click", () => {
                    this.extractedEntities.unshift({
                        name: "New Lore Entity",
                        category: "NPC",
                        status: "Active",
                        details: "Description or lore notes...",
                        is_major: false,
                        _selected: true
                    });
                    this.renderExtractedEntities();
                });
            }

            const selectAllBtn = document.getElementById("wizard-select-all-btn");
            if (selectAllBtn) {
                selectAllBtn.addEventListener("click", () => {
                    this.extractedEntities.forEach(e => e._selected = true);
                    this.renderExtractedEntities();
                });
            }

            const deselectAllBtn = document.getElementById("wizard-deselect-all-btn");
            if (deselectAllBtn) {
                deselectAllBtn.addEventListener("click", () => {
                    this.extractedEntities.forEach(e => e._selected = false);
                    this.renderExtractedEntities();
                });
            }

            document.querySelectorAll(".wizard-filter-pill").forEach(pill => {
                pill.addEventListener("click", () => {
                    document.querySelectorAll(".wizard-filter-pill").forEach(p => {
                        p.classList.remove("active");
                        p.style.borderColor = "";
                        p.style.color = "";
                        p.style.background = "";
                    });
                    pill.classList.add("active");
                    pill.style.borderColor = "var(--accent-gold)";
                    pill.style.color = "var(--accent-gold)";
                    pill.style.background = "rgba(212,175,55,0.15)";
                    this.activeProposalFilter = pill.getAttribute("data-filter") || "all";
                    this.renderExtractedEntities();
                });
            });

        },

        async open(preferredMode = "create") {
            const modal = document.getElementById("campaign-wizard-modal");
            if (!modal) return;
            modal.classList.add("active");

            // Detect currently active campaign in window
            const activeId = window.currentCampaignId || (window.currentCampaign ? window.currentCampaign.id : null);
            this.activeCampaignId = activeId;

            const activeBanner = document.getElementById("wizard-active-campaign-banner");
            const activeNameEl = document.getElementById("wizard-active-campaign-name");

            if (activeId && window.currentCampaign) {
                if (activeBanner) activeBanner.style.display = "flex";
                if (activeNameEl) activeNameEl.textContent = window.currentCampaign.name || "Active Campaign";
            } else if (activeBanner) {
                activeBanner.style.display = "none";
            }

            await this.checkProviderStatus();

            if (preferredMode === "edit" && activeId) {
                await this.setWizardMode("edit");
            } else {
                await this.setWizardMode("create");
            }

            this.goToStep(1);
        },

        close() {
            const modal = document.getElementById("campaign-wizard-modal");
            if (modal) modal.classList.remove("active");
        },

        async setWizardMode(mode) {
            this.wizardMode = mode;
            const modeCreateBtn = document.getElementById("wizard-mode-create-btn");
            const modeEditBtn = document.getElementById("wizard-mode-edit-btn");
            const commitBtn = document.getElementById("wizard-commit-btn");
            const nameInput = document.getElementById("wizard-camp-name");

            if (modeCreateBtn && modeEditBtn) {
                if (mode === "create") {
                    modeCreateBtn.classList.add("active");
                    modeEditBtn.classList.remove("active");
                } else {
                    modeEditBtn.classList.add("active");
                    modeCreateBtn.classList.remove("active");
                }
            }

            if (mode === "edit" && this.activeCampaignId) {
                if (commitBtn) {
                    commitBtn.textContent = "💾 Save Changes & Sync";
                    commitBtn.style.background = "#2563eb";
                    commitBtn.style.borderColor = "#3b82f6";
                }
                if (nameInput) {
                    nameInput.disabled = true;
                    nameInput.title = "Campaign name cannot be renamed in setup wizard (use Settings to rename).";
                }
                await this.loadActiveCampaignData(this.activeCampaignId);
            } else {
                if (commitBtn) {
                    commitBtn.textContent = "🚀 Launch Campaign";
                    commitBtn.style.background = "var(--accent-green)";
                    commitBtn.style.borderColor = "var(--accent-green-glow)";
                }
                if (nameInput) {
                    nameInput.disabled = false;
                    nameInput.title = "";
                }
                this.resetWizardInputs();
            }
        },

        resetWizardInputs() {
            this.currentStep = 1;
            this.parsedSessions = [];
            (this.step2Providers || []).forEach(p => {
                if (typeof p.reset === "function") p.reset();
            });
            this.parsedRosterPlayers = [];
            this.partyOverview = "";
            this.characterDossiers = [];
            this.rawRosterSnapshot = "";
            this.extractedEntities = [];
            this.hasRunExtraction = false;
            this.stagedRulebooks = [];

            const nameInput = document.getElementById("wizard-camp-name");
            if (nameInput) nameInput.value = "";
            const blurbInput = document.getElementById("wizard-setting-blurb");
            if (blurbInput) blurbInput.value = "";
            const apiKeyInput = document.getElementById("wizard-step1-api-key-input");
            if (apiKeyInput) apiKeyInput.value = "";
            const apiKeyLabelInput = document.getElementById("wizard-step1-api-key-label");
            if (apiKeyLabelInput) apiKeyLabelInput.value = "";
            const bannerKeyInput = document.getElementById("wizard-banner-key-input");
            if (bannerKeyInput) bannerKeyInput.value = "";
            this.populateVaultKeySelect(this.vaultProfiles);
            const startLoc = document.getElementById("wizard-starting-location");
            if (startLoc) startLoc.value = "";
            const startLocDesc = document.getElementById("wizard-starting-location-desc");
            if (startLocDesc) startLocDesc.value = "";
            const houseRules = document.getElementById("wizard-house-rules");
            if (houseRules) houseRules.value = "";
            const initialHook = document.getElementById("wizard-initial-hook");
            if (initialHook) initialHook.value = "";
            const manualRoster = document.getElementById("wizard-manual-roster");
            if (manualRoster) manualRoster.value = "";
            this.renderParsedRosterPreview();
            const monolithText = document.getElementById("wizard-monolith-text");
            if (monolithText) monolithText.value = "";
            const rulebookText = document.getElementById("wizard-rulebook-text-input");
            if (rulebookText) rulebookText.value = "";
            const rulebookBadge = document.getElementById("wizard-staged-rulebook-badge");
            if (rulebookBadge) rulebookBadge.style.display = "none";
            const rulebookFilename = document.getElementById("wizard-rulebook-filename");
            if (rulebookFilename) rulebookFilename.textContent = "No file selected";

            this.campaignDocuments = [];
            this.renderDocumentsList();

            const existingBox = document.getElementById("wizard-existing-players-box");
            const existingList = document.getElementById("wizard-existing-players-list");
            if (existingBox) existingBox.style.display = "none";

            this.onRulesetChange();
            this.renderSessionsTable();
            this.renderExtractedEntities();
        },

        async loadActiveCampaignData(campaignId) {
            try {
                const res = await fetch(`/api/campaigns/${campaignId}`);
                if (!res.ok) throw new Error("Failed to load active campaign data.");
                const data = await res.json();
                this.activeCampaignData = data;

                const nameInput = document.getElementById("wizard-camp-name");
                if (nameInput) nameInput.value = data.name || "";

                const apiKeyInput = document.getElementById("wizard-step1-api-key-input");
                if (apiKeyInput) apiKeyInput.value = "";
                const desiredKeySelection = data.gemini_key_profile_id
                    ? `vault:${data.gemini_key_profile_id}`
                    : (data.has_gemini_api_key ? "__legacy__" : "");
                this.populateVaultKeySelect(this.vaultProfiles, desiredKeySelection);
                await this.checkProviderStatus();

                const rulesetSelect = document.getElementById("wizard-ruleset");
                const customRuleset = document.getElementById("wizard-custom-ruleset");
                if (rulesetSelect) {
                    const knownOpts = Array.from(rulesetSelect.options).map(o => o.value);
                    if (knownOpts.includes(data.active_ruleset)) {
                        rulesetSelect.value = data.active_ruleset;
                        if (customRuleset) customRuleset.style.display = "none";
                    } else {
                        rulesetSelect.value = "Custom";
                        if (customRuleset) {
                            customRuleset.style.display = "block";
                            customRuleset.value = data.active_ruleset || "";
                        }
                    }
                }

                const partyLevel = document.getElementById("wizard-party-level");
                if (partyLevel && data.party_level) {
                    partyLevel.value = data.party_level;
                }

                // Setting & House Rules
                const majorNodes = data.major_info_nodes || [];
                const settingNode = majorNodes.find(m => m.category === "Setting" || m.title === "World Setting & Overview");
                const hrNode = majorNodes.find(m => m.category === "House Rules" || m.title.includes("House Rules"));
                const hookNode = majorNodes.find(m => m.category === "Campaign Hook" || m.title.includes("Hook"));

                const blurbInput = document.getElementById("wizard-setting-blurb");
                if (blurbInput && settingNode) blurbInput.value = settingNode.content || "";

                const hrInput = document.getElementById("wizard-house-rules");
                if (hrInput && hrNode) hrInput.value = hrNode.content || "";

                const hookInput = document.getElementById("wizard-initial-hook");
                if (hookInput && hookNode) hookInput.value = hookNode.content || "";

                // Stored Campaign Documents
                const storedDocs = majorNodes.filter(m => m.category === "Campaign Document");
                this.campaignDocuments = storedDocs.map(d => ({
                    title: d.title,
                    content: d.content || "",
                    word_count: (d.content || "").split(/\s+/).filter(Boolean).length
                }));
                this.renderDocumentsList();

                // Starting Location
                const storyNodes = data.story_nodes || [];
                const startLocNode = storyNodes.find(sn => sn.region === "Starting Region" || sn.is_major);
                const startLocInput = document.getElementById("wizard-starting-location");
                const startLocDesc = document.getElementById("wizard-starting-location-desc");
                if (startLocNode) {
                    if (startLocInput) startLocInput.value = startLocNode.name || "";
                    if (startLocDesc) startLocDesc.value = startLocNode.description || "";
                }


                // Render existing players
                const players = data.players || [];
                const existingBox = document.getElementById("wizard-existing-players-box");
                const existingList = document.getElementById("wizard-existing-players-list");
                if (existingBox && existingList) {
                    if (players.length > 0) {
                        existingList.innerHTML = players.map(p => `
                            <span style="font-size: 0.72rem; padding: 3px 8px; border-radius: 4px; background: rgba(56,189,248,0.15); border: 1px solid #38bdf8; color: var(--color-text);">
                                <strong>${p.character_name}</strong> (${p.class_level || 'Level 1'})
                            </span>
                        `).join("");
                        existingBox.style.display = "flex";
                    } else {
                        existingBox.style.display = "none";
                    }
                }

                // Update Step 3 session count badge for existing sessions
                const sessionCountBadge = document.getElementById("wizard-session-count-badge");
                const existingLogsCount = (data.session_logs || []).length;
                if (sessionCountBadge && existingLogsCount > 0) {
                    sessionCountBadge.textContent = `${existingLogsCount} Existing Sessions Recorded (Add more below)`;
                }

                this.onRulesetChange();
            } catch (err) {
                console.error("[Wizard] Failed loading active campaign:", err);
            }
        },

        loadQuickstartDemo() {
            const nameInput = document.getElementById("wizard-camp-name");
            if (nameInput && !nameInput.disabled) nameInput.value = "The Lost Mine of Phandelver";

            const rulesetSelect = document.getElementById("wizard-ruleset");
            if (rulesetSelect) rulesetSelect.value = "D&D 5.5e (2024 Revision)";

            const partyLevel = document.getElementById("wizard-party-level");
            if (partyLevel) partyLevel.value = "Tier 1 (Level 2)";

            const startLoc = document.getElementById("wizard-starting-location");
            if (startLoc) startLoc.value = "Phandalin";

            const startLocDesc = document.getElementById("wizard-starting-location-desc");
            if (startLocDesc) startLocDesc.value = "A bustling frontier mining settlement nestled near the Sword Mountains.";

            const houseRules = document.getElementById("wizard-house-rules");
            if (houseRules) houseRules.value = "1. Consuming a potion is a Bonus Action.\n2. Critical hits deal maximum weapon die damage + standard rolled damage.\n3. Flanking grants +2 to hit instead of full advantage.";

            const settingBlurb = document.getElementById("wizard-setting-blurb");
            if (settingBlurb) settingBlurb.value = "The party has been hired by the dwarf patron Gundren Rockseeker to escort a supply wagon to Phandalin. Rumors speak of goblin ambushes along the Triboar Trail and a mysterious mastermind known only as the Black Spider seeking the fabled Wave Echo Cave.";

            const initialHook = document.getElementById("wizard-initial-hook");
            if (initialHook) initialHook.value = "The oxen pull the wagon south along the High Road. Two dead horses lie pinned by black-feathered arrows in a narrow gorge ahead...";

            // Load classic 4 characters
            const manualRoster = document.getElementById("wizard-manual-roster");
            if (manualRoster) {
                manualRoster.value = "Kaelen Ironforge, Fighter 2, Mountain Dwarf, @Kaelen\nLyra Silverleaf, Rogue 2, Wood Elf, @Lyra\nBrother Donald, Cleric 2 (Life Domain), Human, @Donald\nSybilla Moonwhisper, Wizard 2 (Evocation), High Elf, @Sybilla";
            }

            // Set Fresh mode
            const radioFresh = document.getElementById("wizard-radio-fresh");
            if (radioFresh) {
                radioFresh.checked = true;
                radioFresh.dispatchEvent(new Event("change"));
            }

            this.onRulesetChange();
            alert("⚡ Quickstart Demo (Lost Mine of Phandelver) loaded into wizard! Walk through the steps to launch.");
        },

        applyGenreBlurb(genre) {
            const blurbInput = document.getElementById("wizard-setting-blurb");
            if (!blurbInput) return;

            const presets = {
                grimdark: "A rain-drenched, decaying realm where morality is gray, resources are scarce, and an ancient, forgotten rot creeps from the black barrows. Mercenaries and scavengers clash over scraps of steel while dark gods whisper in the dark.",
                highfantasy: "An age of wonder and soaring skyships where crystalline spires channel ley line arcane energy. Great planar rifts have begun flickering across the civilized continents, threatening to collapse the barrier between the Feywild and the Material Plane.",
                intrigue: "A gilded metropolis governed by four warring merchant houses and a shadow council of mask-wearing viziers. Poison, blackmail, and arranged assassinations dictate policy in the marbled courtrooms while the outer districts starve.",
                eldritch: "A fog-shrouded coastal archipelago plagued by aberrant low tides, mad fishermen, and impossible constellations. Scholars at the grand observatory have gone mute one by one, painting spiral glyphs on their cell walls."
            };

            if (presets[genre]) {
                blurbInput.value = presets[genre];
            }
        },

        addClassicParty() {
            const roster = document.getElementById("wizard-manual-roster");
            if (!roster) return;

            const partyLevel = document.getElementById("wizard-party-level");
            const lvl = partyLevel ? partyLevel.value.replace(/Tier \d+ \((.*?)\)/, "$1") : "Level 1";

            const classicLines = [
                `Theron Vane, Fighter (${lvl}), Human, @Theron`,
                `Elysia Swiftblade, Rogue (${lvl}), Wood Elf, @Elysia`,
                `Thorgar Stoneguard, Cleric (${lvl}), Hill Dwarf, @Thorgar`,
                `Valandil Dawnbringer, Wizard (${lvl}), High Elf, @Valandil`
            ].join("\n");

            if (roster.value.trim()) {
                roster.value = roster.value.trim() + "\n" + classicLines;
            } else {
                roster.value = classicLines;
            }
        },

        onRulesetChange() {
            const rulesetSelect = document.getElementById("wizard-ruleset");
            const customRuleset = document.getElementById("wizard-custom-ruleset");
            const warningBox = document.getElementById("wizard-ruleset-warning-box");
            const warningRulesetName = document.getElementById("wizard-warning-ruleset-name");

            if (!rulesetSelect) return;
            const val = rulesetSelect.value;

            if (customRuleset) {
                customRuleset.style.display = val === "Custom" ? "block" : "none";
            }

            const isBundledCorpus = (
                val === "5e (2024 — SRD 5.2)"
                || val === "5e (2014 — SRD 5.1)"
                || val === "Pathfinder 2e Remaster (ORC)"
                || val === "D&D 5.5e (2024 Revision)"
                || val === "D&D 5e (2014)"
            );

            if (!isBundledCorpus) {
                if (warningBox) warningBox.style.display = "flex";
                if (warningRulesetName) {
                    warningRulesetName.textContent = val === "Custom" && customRuleset && customRuleset.value.trim() ? customRuleset.value.trim() : val;
                }
            } else {
                if (warningBox) warningBox.style.display = "none";
            }
        },

        async parseFileViaBackend(file) {
            const formData = new FormData();
            formData.append("file", file);
            const res = await fetch("/api/campaigns/wizard/parse-file", {
                method: "POST",
                body: formData
            });
            if (!res.ok) {
                let detail = "Failed to extract text from file.";
                try {
                    const err = await res.json();
                    if (err.detail) detail = err.detail;
                } catch (_) {}
                throw new Error(detail);
            }
            return await res.json();
        },

        async handleRulebookFileSelection(files) {
            if (!files || files.length === 0) return;
            const file = files[0];
            const filenameEl = document.getElementById("wizard-rulebook-filename");
            const badge = document.getElementById("wizard-staged-rulebook-badge");

            if (filenameEl) filenameEl.textContent = `Parsing ${file.name}...`;

            try {
                const parsed = await this.parseFileViaBackend(file);
                if (filenameEl) filenameEl.textContent = file.name;

                this.stagedRulebooks = [{
                    title: parsed.title || file.name.replace(/\.[^/.]+$/, ""),
                    content: parsed.text
                }];

                if (badge) {
                    badge.textContent = `✓ Staged '${file.name}' (${parsed.word_count || parsed.text.split(/\s+/).length} words)`;
                    badge.style.display = "block";
                }
            } catch (err) {
                console.error("[Wizard] Rulebook file reading error:", err);
                if (filenameEl) filenameEl.textContent = "Failed to read file";
                alert("Could not read rulebook file: " + err.message);
            }
        },

        async handleRosterFileSelection(files) {
            if (!files || files.length === 0) return;
            const file = files[0];
            const rosterArea = document.getElementById("wizard-manual-roster");
            try {
                const parsed = await this.parseFileViaBackend(file);
                if (rosterArea) {
                    rosterArea.value = parsed.text || "";
                }
                await this.parseRosterTextIfNeeded(true);
            } catch (err) {
                console.error("[Wizard] Roster file parse error:", err);
                alert("Could not read roster file: " + err.message);
            }
        },

        async parseRosterTextIfNeeded(force = false) {
            const rosterArea = document.getElementById("wizard-manual-roster");
            const parseBtn = document.getElementById("wizard-parse-roster-btn");
            const partyLevel = document.getElementById("wizard-party-level");
            const { api_key: selectedApiKey } = this.getSelectedApiKeyPayload();

            const rawText = rosterArea ? rosterArea.value.trim() : "";
            if (!rawText) {
                this.parsedRosterPlayers = [];
                this.partyOverview = "";
                this.characterDossiers = [];
                this.rawRosterSnapshot = "";
                this.renderParsedRosterPreview();
                return;
            }

            if (!force && rawText === this.rawRosterSnapshot && this.parsedRosterPlayers.length > 0) {
                return;
            }

            if (parseBtn) {
                parseBtn.disabled = true;
                parseBtn.textContent = "Parsing...";
            }

            try {
                const res = await fetch("/api/campaigns/wizard/parse-roster", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        raw_text: rawText,
                        api_key: selectedApiKey || "",
                        default_level: partyLevel ? partyLevel.value : "Level 1"
                    })
                });
                if (!res.ok) {
                    const err = await res.json();
                    throw new Error(err.detail || "Roster parsing failed.");
                }
                const data = await res.json();
                this.parsedRosterPlayers = data.players || [];
                this.partyOverview = data.party_overview || "";
                this.characterDossiers = data.character_dossiers || [];
                this.rawRosterSnapshot = rawText;
                this.renderParsedRosterPreview();
            } catch (err) {
                console.error("[Wizard] Roster parse error:", err);
                if (force) alert("Roster parsing failed: " + err.message);
            } finally {
                if (parseBtn) {
                    parseBtn.disabled = false;
                    parseBtn.textContent = "⚡ Parse & Preview Roster";
                }
            }
        },

        renderParsedRosterPreview() {
            const box = document.getElementById("wizard-parsed-roster-preview");
            const countEl = document.getElementById("wizard-parsed-roster-count");
            const listEl = document.getElementById("wizard-parsed-roster-list");
            if (!box || !listEl) return;

            if (!this.parsedRosterPlayers || this.parsedRosterPlayers.length === 0) {
                box.style.display = "none";
                listEl.innerHTML = "";
                return;
            }

            const safeEscape = (str) => {
                if (typeof window.escapeHtml === "function") return window.escapeHtml(str);
                return String(str || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
            };

            box.style.display = "flex";
            if (countEl) {
                const overviewNote = this.partyOverview ? " + Party Overview" : "";
                const dosCount = (this.characterDossiers || []).length;
                const dosNote = dosCount > 0 ? ` + ${dosCount} Dossier${dosCount === 1 ? "" : "s"}` : "";
                countEl.textContent = `✓ ${this.parsedRosterPlayers.length} Character${this.parsedRosterPlayers.length === 1 ? "" : "s"} Parsed${overviewNote}${dosNote}`;
            }

            listEl.innerHTML = "";
            this.parsedRosterPlayers.forEach((p, idx) => {
                const row = document.createElement("div");
                row.style.cssText = "display: flex; justify-content: space-between; align-items: center; padding: 5px 8px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); border-radius: 4px; font-size: 0.74rem;";
                const meta = [p.race, p.class_level, p.subclasses].filter(Boolean).join(" • ");
                row.innerHTML = `
                    <div>
                        <strong style="color: var(--color-text);">${safeEscape(p.character_name)}</strong>
                        <span style="color: var(--color-text-muted); margin-left: 6px;">${safeEscape(meta)}</span>
                    </div>
                    <button type="button" class="wizard-del-parsed-pc-btn" data-idx="${idx}" style="background: none; border: none; color: #f87171; cursor: pointer; font-size: 0.85rem;" title="Remove character">&times;</button>
                `;
                listEl.appendChild(row);
            });

            listEl.querySelectorAll(".wizard-del-parsed-pc-btn").forEach(btn => {
                btn.addEventListener("click", () => {
                    const idx = parseInt(btn.getAttribute("data-idx"), 10);
                    this.parsedRosterPlayers.splice(idx, 1);
                    this.renderParsedRosterPreview();
                });
            });
        },

        toggleWizardNewKeyRow() {
            const select = document.getElementById("wizard-vault-key-select");
            const row = document.getElementById("wizard-step1-new-key-row");
            if (!select || !row) return;
            row.style.display = select.value === "__new__" ? "flex" : "none";
        },

        populateVaultKeySelect(profiles = null, desiredValue = undefined) {
            const select = document.getElementById("wizard-vault-key-select");
            if (!select) return;
            const list = Array.isArray(profiles) ? profiles : (this.vaultProfiles || []);
            const prevVal = desiredValue !== undefined ? desiredValue : select.value;

            select.innerHTML = `<option value="">-- Stay Offline (No Key Selected) --</option>`;
            if (prevVal === "__legacy__") {
                const legOpt = document.createElement("option");
                legOpt.value = "__legacy__";
                legOpt.textContent = "🔑 Existing Campaign Key";
                select.appendChild(legOpt);
            }
            list.forEach(p => {
                const opt = document.createElement("option");
                opt.value = `vault:${p.id}`;
                opt.textContent = `🔑 ${p.label || "Gemini Key"} (${p.hint || "..."})`;
                select.appendChild(opt);
            });
            const newOpt = document.createElement("option");
            newOpt.value = "__new__";
            newOpt.textContent = "+ Enter a new Gemini API key below...";
            select.appendChild(newOpt);

            const optionValues = Array.from(select.options).map(o => o.value);
            if (desiredValue !== undefined && optionValues.includes(desiredValue)) {
                select.value = desiredValue;
            } else if (prevVal && prevVal !== "__new__" && optionValues.includes(prevVal)) {
                select.value = prevVal;
            } else {
                select.value = list.length === 0 ? "__new__" : "";
            }
            this.toggleWizardNewKeyRow();
        },

        getSelectedApiKeyPayload() {
            const select = document.getElementById("wizard-vault-key-select");
            const step1Key = document.getElementById("wizard-step1-api-key-input");
            const step1Label = document.getElementById("wizard-step1-api-key-label");
            const bannerKey = document.getElementById("wizard-banner-key-input");
            const val = select ? select.value : "__new__";

            if (val.startsWith("vault:")) {
                return { api_key: val, api_key_label: "" };
            }
            if (val === "__legacy__") {
                return { api_key: undefined, api_key_label: "" };
            }
            if (val === "__new__") {
                const rawKey = (step1Key?.value || bannerKey?.value || "").trim();
                const rawLabel = (step1Label?.value || "").trim();
                return { api_key: rawKey, api_key_label: rawLabel };
            }
            return { api_key: "", api_key_label: "" };
        },

        async checkProviderStatus() {
            const badge = document.getElementById("wizard-provider-status-badge");
            const banner = document.getElementById("wizard-api-key-banner");
            const statusIcon = document.getElementById("wizard-api-key-status-icon");
            const statusText = document.getElementById("wizard-api-key-status-text");
            const extractBtn = document.getElementById("wizard-run-extract-btn");
            const skipBtn = document.getElementById("wizard-skip-extract-btn");
            const noKeyWarn = document.getElementById("wizard-no-key-warning");

            try {
                const res = await fetch("/api/campaigns/wizard/provider-status");
                if (res.ok) {
                    this.providerStatus = await res.json();
                    this.vaultProfiles = Array.isArray(this.providerStatus?.vault_profiles)
                        ? this.providerStatus.vault_profiles
                        : [];
                    const select = document.getElementById("wizard-vault-key-select");
                    if (select && select.options.length <= 2) {
                        this.populateVaultKeySelect(this.vaultProfiles);
                    }
                }
            } catch (err) {
                console.error("[Wizard] Provider status check error:", err);
            }

            const selected = this.getSelectedApiKeyPayload();
            const isConfigured = Boolean(
                (selected.api_key && selected.api_key.trim()) ||
                (this.wizardMode === "edit" && this.activeCampaignData?.has_gemini_api_key && selected.api_key === undefined)
            );
            const hasSavedProfiles = (this.vaultProfiles || []).length > 0;

            if (isConfigured) {
                if (banner) {
                    banner.style.background = "rgba(46,204,113,0.08)";
                    banner.style.borderColor = "var(--accent-green)";
                }
                if (statusIcon) statusIcon.textContent = "🟢";
                if (statusText) {
                    statusText.textContent = "Gemini Key Selected for This Campaign";
                    statusText.style.color = "var(--accent-green)";
                }
                if (badge) {
                    badge.textContent = "✓ Gemini Key Selected";
                    badge.style.background = "rgba(46,204,113,0.15)";
                    badge.style.border = "1px solid var(--accent-green)";
                    badge.style.color = "var(--accent-green)";
                }
                if (extractBtn) {
                    extractBtn.disabled = false;
                    extractBtn.removeAttribute("title");
                    extractBtn.style.opacity = "1";
                    extractBtn.style.cursor = "pointer";
                }
                if (noKeyWarn) noKeyWarn.style.display = "none";
                if (skipBtn) skipBtn.style.display = "none";
            } else {
                if (banner) {
                    banner.style.background = "rgba(245,158,11,0.08)";
                    banner.style.borderColor = "#f59e0b";
                }
                if (statusIcon) statusIcon.textContent = "⚠️";
                if (statusText) {
                    statusText.textContent = hasSavedProfiles
                        ? "Campaign Offline — Pick a Saved Key in Step 1 or Enter One"
                        : "No Gemini Key Selected (AI Extraction Paused)";
                    statusText.style.color = "#f59e0b";
                }
                if (badge) {
                    badge.textContent = hasSavedProfiles
                        ? `${this.vaultProfiles.length} Vault Key(s) Available — Opt-In Required`
                        : "Offline Until Key Added (Free Google Key Supported)";
                    badge.style.background = "rgba(245,158,11,0.15)";
                    badge.style.border = "1px solid #f59e0b";
                    badge.style.color = "#f59e0b";
                }
                if (extractBtn) {
                    extractBtn.disabled = true;
                    extractBtn.title = "Select a saved vault key or enter a Gemini API Key to enable automated AI discovery.";
                    extractBtn.style.opacity = "0.6";
                    extractBtn.style.cursor = "not-allowed";
                }
                if (noKeyWarn) noKeyWarn.style.display = "block";
                if (skipBtn) skipBtn.style.display = "inline-block";
            }
        },


        updateProviderGuidance() {
            const select = document.getElementById("wizard-provider-select");
            const container = document.getElementById("wizard-provider-guidance-content");
            const keyInput = document.getElementById("wizard-step1-api-key-input");
            if (!select || !container) return;

            const provider = select.value;
            if (provider === "gemini") {
                if (keyInput) keyInput.placeholder = "Paste GEMINI_API_KEY...";
                container.innerHTML = `
                    <div><strong>1. Free Tier (No Credit Card):</strong> Visit <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer" style="color: var(--accent-gold); text-decoration: underline;">Google AI Studio</a> to create a key. Powers all text agents (Loremaster, Smith, Wizard extraction, recaps, Art concept drafts) and world map reading, subject to Google's dynamic free-tier rate/daily limits (<a href="https://aistudio.google.com/rate-limit" target="_blank" rel="noopener noreferrer" style="color: #58a6ff; text-decoration: underline;">view live limits</a>).</div>
                    <div><strong>2. Image Generation Requires Billing:</strong> Art Studio <code>3x3</code> visual grids &amp; rulebook spot art require a billing-enabled Gemini key (~$0.03–$0.05 per grid; set a $2–$5 monthly budget alert in <a href="https://console.cloud.google.com/billing" target="_blank" rel="noopener noreferrer" style="color: #58a6ff; text-decoration: underline;">Google Cloud Console</a>).</div>
                    <div><strong>3. Explicit Vault Opt-In &amp; Offline Ollama:</strong> Saved vault keys are never auto-applied to new campaigns — pick a saved key above, add a new one, or switch to Ollama for local offline inference. Swap keys or Disconnect anytime in Settings.</div>
                `;
            } else if (provider === "openai") {
                if (keyInput) keyInput.placeholder = this.providerStatus?.openai_configured ? "✓ Active in .env (Leave blank to use server key)" : "Paste OPENAI_API_KEY...";
                container.innerHTML = `
                    <div><strong>1. OpenAI API Keys:</strong> Generate a key at <a href="https://platform.openai.com/api-keys" target="_blank" style="color: var(--accent-gold); text-decoration: underline;">OpenAI Developer Platform</a>.</div>
                    <div><strong>2. Prepaid Credits Required:</strong> Requires prepaid billing credits (minimum $5).</div>
                `;
            } else if (provider === "ollama") {
                if (keyInput) keyInput.placeholder = "Ollama requires no API key (uses localhost:11434)";
                container.innerHTML = `
                    <div><strong>1. Local Models:</strong> Runs locally on your machine with 100% private offline inference via Ollama.</div>
                    <div><strong>2. Setup:</strong> Ensure Ollama is running (<code>ollama serve</code>) with <code>llama3</code> or configured local model.</div>
                `;
            }
        },

        goToStep(step) {
            if (step < 1 || step > this.maxSteps) return;
            this.currentStep = step;

            // Update Tab navigation highlights
            document.querySelectorAll(".wizard-step-tab").forEach(tab => {
                const s = parseInt(tab.getAttribute("data-step"), 10);
                if (s === step) {
                    tab.classList.add("active");
                    tab.style.color = "var(--accent-gold)";
                    tab.style.borderBottomColor = "var(--accent-gold)";
                } else if (s < step) {
                    tab.classList.remove("active");
                    tab.style.color = "var(--accent-green)";
                    tab.style.borderBottomColor = "transparent";
                } else {
                    tab.classList.remove("active");
                    tab.style.color = "var(--color-text-muted)";
                    tab.style.borderBottomColor = "transparent";
                }
            });

            // Show current pane, hide others
            for (let i = 1; i <= this.maxSteps; i++) {
                const pane = document.getElementById(`wizard-pane-${i}`);
                if (pane) pane.style.display = i === step ? "block" : "none";
            }

            // Update footer buttons
            const prevBtn = document.getElementById("wizard-prev-btn");
            const nextBtn = document.getElementById("wizard-next-btn");
            const commitBtn = document.getElementById("wizard-commit-btn");

            if (prevBtn) prevBtn.style.display = step > 1 ? "block" : "none";
            if (nextBtn) nextBtn.style.display = step < this.maxSteps ? "block" : "none";
            if (commitBtn) commitBtn.style.display = step === this.maxSteps ? "block" : "none";

            // Pane-specific hooks
            if (step === 4) {
                this.prepareStep4();
            }
        },

        prevStep() {
            this.goToStep(this.currentStep - 1);
        },

        async nextStep() {
            if (this.validateStep(this.currentStep)) {
                if (this.currentStep === 2) {
                    await this.parseRosterTextIfNeeded(false);
                }
                this.goToStep(this.currentStep + 1);
            }
        },

        validateStep(step) {
            if (step === 1) {
                const nameInput = document.getElementById("wizard-camp-name");
                if (!nameInput || !nameInput.value.trim()) {
                    alert("Please enter a campaign name.");
                    if (nameInput) nameInput.focus();
                    return false;
                }
                const rulesetSelect = document.getElementById("wizard-ruleset");
                const customRuleset = document.getElementById("wizard-custom-ruleset");
                if (rulesetSelect && rulesetSelect.value === "Custom" && (!customRuleset || !customRuleset.value.trim())) {
                    alert("Please specify your custom ruleset name.");
                    if (customRuleset) customRuleset.focus();
                    return false;
                }

                // Check for non-5e ruleset documentation warning gate
                const val = rulesetSelect ? rulesetSelect.value : "";
                const isStandard5e = val === "D&D 5.5e (2024 Revision)" || val === "D&D 5e (2014)";
                const rulebookText = document.getElementById("wizard-rulebook-text-input");
                const hasText = rulebookText && rulebookText.value.trim().length > 0;
                const hasDoc = this.stagedRulebooks.length > 0 || hasText;

                if (!isStandard5e && !hasDoc) {
                    const confirmBypass = confirm(
                        `⚠️ Notice: You have selected '${val}' without uploading any rules documents.\n\nWithout uploaded rules documents, The Smith (mechanics arbiter) and The Loremaster will have severe functionality loss and cannot adjudicate mechanics or enforce RAW.\n\nDo you want to proceed anyway?`
                    );
                    if (!confirmBypass) {
                        return false;
                    }
                }
            }
            return true;
        },

        // --- STEP 3: Multi-File & Monolith Ingestion ---
        async handleDocumentFileSelection(files) {
            if (!files || files.length === 0) return;
            const errors = [];
            for (const file of Array.from(files)) {
                try {
                    const parsed = await this.parseFileViaBackend(file);
                    if (parsed && parsed.text && parsed.text.trim()) {
                        this.addCampaignDocument(parsed.title || file.name, parsed.text);
                    }
                } catch (err) {
                    console.error("[Wizard] Document file read error:", err);
                    errors.push(`${file.name}: ${err.message}`);
                }
            }
            if (errors.length > 0) {
                alert("Some documents could not be parsed:\n" + errors.join("\n"));
            }
        },

        addCampaignDocument(title, content) {
            const cleanTitle = (title || "Campaign Lore Document").replace(/\.[^/.]+$/, "").trim();
            const cleanContent = (content || "").trim();
            if (!cleanContent) return;

            const words = cleanContent.split(/\s+/).filter(Boolean).length;
            this.campaignDocuments.push({
                title: cleanTitle,
                content: cleanContent,
                word_count: words
            });
            this.renderDocumentsList();
        },

        renderDocumentsList() {
            const listEl = document.getElementById("wizard-staged-docs-list");
            const badge = document.getElementById("wizard-docs-count-badge");
            const tabBadge = document.getElementById("wizard-docs-badge-count");
            if (!listEl) return;

            const count = this.campaignDocuments.length;
            if (badge) badge.textContent = `${count} Document${count === 1 ? '' : 's'} Staged`;
            if (tabBadge) tabBadge.textContent = count;

            if (count === 0) {
                listEl.innerHTML = `<div id="wizard-no-docs-staged" style="text-align: center; padding: 15px; color: var(--color-text-muted); font-size: 0.75rem;">No world documents staged yet. Upload or paste documents above!</div>`;
                return;
            }

            listEl.innerHTML = "";
            this.campaignDocuments.forEach((doc, idx) => {
                const row = document.createElement("div");
                row.style.cssText = "display: flex; justify-content: space-between; align-items: center; padding: 6px 10px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); border-radius: 4px; font-size: 0.75rem;";
                row.innerHTML = `
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <span style="color: var(--accent-gold);">📚</span>
                        <strong style="color: var(--color-text);">${doc.title}</strong>
                        <span style="color: var(--color-text-muted); font-size: 0.7rem;">(${doc.word_count || 0} words)</span>
                    </div>
                    <button type="button" class="wizard-del-doc-btn" data-idx="${idx}" style="background: none; border: none; color: #f87171; cursor: pointer; font-size: 0.85rem;" title="Remove document">&times;</button>
                `;
                listEl.appendChild(row);
            });

            listEl.querySelectorAll(".wizard-del-doc-btn").forEach(btn => {
                btn.addEventListener("click", () => {
                    const idx = parseInt(btn.getAttribute("data-idx"), 10);
                    this.campaignDocuments.splice(idx, 1);
                    this.renderDocumentsList();
                });
            });
        },

        async handleFileSelection(files) {
            if (!files || files.length === 0) return;
            const loadedFiles = [];
            const errors = [];
            for (const file of Array.from(files)) {
                try {
                    const parsed = await this.parseFileViaBackend(file);
                    if (parsed && parsed.text) {
                        loadedFiles.push({ filename: file.name, content: parsed.text });
                    }
                } catch (err) {
                    console.error("[Wizard] Session file read error:", err);
                    errors.push(`${file.name}: ${err.message}`);
                }
            }
            if (errors.length > 0) {
                alert("Some session files could not be parsed:\n" + errors.join("\n"));
            }
            if (loadedFiles.length === 0) return;

            try {
                const res = await fetch("/api/campaigns/wizard/parse-sessions", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ files: loadedFiles })
                });

                if (res.ok) {
                    const sessions = await res.json();
                    this.appendParsedSessions(sessions);
                } else {
                    const err = await res.json();
                    alert("File parsing error: " + (err.detail || "Unknown error"));
                }
            } catch (err) {
                console.error("[Wizard] Session parsing error:", err);
                alert("Session parsing error: " + err.message);
            }
        },

        async parseMonolithicText() {
            const textarea = document.getElementById("wizard-monolith-text");
            const btn = document.getElementById("wizard-parse-monolith-btn");
            if (!textarea || !textarea.value.trim()) {
                alert("Please paste your session notes text dump.");
                return;
            }

            btn.disabled = true;
            btn.textContent = "Parsing...";

            try {
                const res = await fetch("/api/campaigns/wizard/parse-sessions", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ raw_text: textarea.value.trim() })
                });

                if (res.ok) {
                    const sessions = await res.json();
                    this.appendParsedSessions(sessions);
                    textarea.value = "";
                } else {
                    const err = await res.json();
                    alert("Parsing error: " + (err.detail || "Unknown error"));
                }
            } catch (err) {
                console.error("[Wizard] Monolith parsing error:", err);
                alert("Parsing error: " + err.message);
            } finally {
                btn.disabled = false;
                btn.textContent = "⚡ Parse Notes into Sessions";
            }
        },

        appendParsedSessions(newSessions) {
            newSessions.forEach(ns => {
                const existingIdx = this.parsedSessions.findIndex(s => s.session_number === ns.session_number);
                if (existingIdx >= 0) {
                    this.parsedSessions[existingIdx] = ns;
                } else {
                    this.parsedSessions.push(ns);
                }
            });

            this.parsedSessions.sort((a, b) => {
                const numA = parseInt(a.session_number, 10) || 9999;
                const numB = parseInt(b.session_number, 10) || 9999;
                return numA - numB;
            });

            this.renderSessionsTable();
        },

        renderSessionsTable() {
            const tbody = document.getElementById("wizard-sessions-table-body");
            const badge = document.getElementById("wizard-session-count-badge");
            if (!tbody) return;

            if (badge) {
                badge.textContent = `${this.parsedSessions.length} Session${this.parsedSessions.length === 1 ? '' : 's'} Loaded`;
            }

            tbody.innerHTML = "";
            if (this.parsedSessions.length === 0) {
                tbody.innerHTML = `
                    <tr>
                        <td colspan="4" style="text-align: center; padding: 25px; color: var(--color-text-muted);">
                            No sessions added yet. Upload files or paste notes above!
                        </td>
                    </tr>
                `;
                return;
            }

            this.parsedSessions.forEach((s, idx) => {
                const tr = document.createElement("tr");
                tr.style.cssText = "border-bottom: 1px solid rgba(255,255,255,0.05); font-size: 0.75rem;";
                tr.innerHTML = `
                    <td style="padding: 6px 10px; font-weight: bold; color: var(--accent-gold);">#${s.session_number}</td>
                    <td style="padding: 6px 10px; color: var(--color-text);">${s.title || 'Untitled Session'}</td>
                    <td style="padding: 6px 10px; color: var(--color-text-muted);">${s.word_count || 0} w</td>
                    <td style="padding: 6px 10px; text-align: center;">
                        <button type="button" class="wizard-del-session-btn" data-idx="${idx}" style="background: none; border: none; color: #f87171; cursor: pointer; font-size: 0.8rem;" title="Remove session">&times;</button>
                    </td>
                `;
                tbody.appendChild(tr);
            });

            tbody.querySelectorAll(".wizard-del-session-btn").forEach(btn => {
                btn.addEventListener("click", () => {
                    const idx = parseInt(btn.getAttribute("data-idx"), 10);
                    this.parsedSessions.splice(idx, 1);
                    this.renderSessionsTable();
                });
            });
        },

        // --- STEP 4: AI Lore Extraction & World Seeding ---
        async prepareStep4() {
            await this.checkProviderStatus();

            const skipCheck = document.getElementById("wizard-skip-ai-check");
            const isSkipped = skipCheck && skipCheck.checked;
            const banner = document.getElementById("wizard-extraction-banner");
            const titleEl = document.getElementById("wizard-extraction-status-title");
            const descEl = document.getElementById("wizard-extraction-status-desc");
            const runBtn = document.getElementById("wizard-run-extract-btn");

            if (isSkipped) {
                if (titleEl) titleEl.textContent = "AI Lore Discovery Skipped";
                if (descEl) descEl.textContent = "Your session notes and campaign documents will be archived into database memory. You can discover entities anytime in Campaign Memory.";
                if (runBtn) runBtn.style.display = "none";
                if (banner) banner.style.borderColor = "var(--border-color)";
                return;
            }

            if (runBtn) runBtn.style.display = "block";

            const sessionCount = this.parsedSessions.length;
            const docCount = this.campaignDocuments.length;

            if (sessionCount > 0 && docCount > 0) {
                if (titleEl) titleEl.textContent = `Ready for Lore & Document Analysis (${sessionCount} Sessions, ${docCount} Documents)`;
                if (descEl) descEl.textContent = "The assistant will scan your sessions in chronological order and your staged campaign documents, discovering recurring NPCs, locations, assets, and foundational lore.";
                if (runBtn) runBtn.textContent = "🔍 Extract Lore & Documents Now";
            } else if (docCount > 0) {
                if (titleEl) titleEl.textContent = `Ready for Campaign Document Analysis (${docCount} World Documents)`;
                if (descEl) descEl.textContent = "The assistant will scan your staged campaign documents, extracting foundational factions, locations, notable NPCs, and lore items.";
                if (runBtn) runBtn.textContent = "📚 Extract Document Lore Now";
            } else if (sessionCount > 0) {
                if (titleEl) titleEl.textContent = `Ready for Chronological Lore Analysis (${sessionCount} Sessions)`;
                if (descEl) descEl.textContent = "The assistant will scan your sessions in chronological order, extracting recurring NPCs, locations, assets, and their current status.";
                if (runBtn) runBtn.textContent = "🔍 Extract Lore Now";
            } else {
                if (titleEl) titleEl.textContent = "Discover Starter World Seed & Factions";
                if (descEl) descEl.textContent = "The assistant will analyze your Setting Premise and Starting Location to discover starter NPCs, local factions, and quest hooks.";
                if (runBtn) runBtn.textContent = "🌱 Discover Starter World Seed";
            }

            if (banner) banner.style.borderColor = "var(--accent-gold)";
        },

        getSelectedPlayerNames() {
            const names = [];
            (this.step2Providers || []).forEach(p => {
                const extra = typeof p.getSelectedCharacters === "function" ? p.getSelectedCharacters() : [];
                (extra || []).forEach(ch => {
                    if (ch?.character_name && !names.includes(ch.character_name)) {
                        names.push(ch.character_name);
                    }
                });
            });
            (this.parsedRosterPlayers || []).forEach(p => {
                if (p.character_name && !names.includes(p.character_name)) {
                    names.push(p.character_name);
                }
            });
            return names;
        },

        async runLoreExtractionOrSeeding() {
            const nameInput = document.getElementById("wizard-camp-name");
            const settingBlurb = document.getElementById("wizard-setting-blurb");
            const startLoc = document.getElementById("wizard-starting-location");
            const initialHook = document.getElementById("wizard-initial-hook");
            const rulesetSelect = document.getElementById("wizard-ruleset");
            const loadingBox = document.getElementById("wizard-extract-loading");
            const resultsBox = document.getElementById("wizard-extracted-results-container");
            const runBtn = document.getElementById("wizard-run-extract-btn");

            if (loadingBox) loadingBox.style.display = "flex";
            if (resultsBox) resultsBox.style.display = "none";
            if (runBtn) runBtn.disabled = true;

            await this.parseRosterTextIfNeeded(false);

            const { api_key: selectedApiKey } = this.getSelectedApiKeyPayload();
            const apiKey = selectedApiKey || "";
            const campName = nameInput ? nameInput.value.trim() : "";
            const playerNames = this.getSelectedPlayerNames();
            let rawCollected = [];

            try {
                // 1. Session Notes Lore Extraction
                if (this.parsedSessions.length > 0) {
                    const res = await fetch("/api/campaigns/wizard/extract-lore", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            sessions: this.parsedSessions,
                            setting_blurb: settingBlurb ? settingBlurb.value.trim() : "",
                            api_key: apiKey,
                            player_names: playerNames,
                            campaign_name: campName
                        })
                    });

                    if (!res.ok) {
                        const err = await res.json();
                        throw new Error(err.detail || "Session extraction failed.");
                    }

                    const data = await res.json();
                    rawCollected.push(...(data.entities || []));
                }

                // 2. Campaign Documents Lore Extraction (rolling known_entities across docs for alias deduplication)
                if (this.campaignDocuments.length > 0) {
                    for (const doc of this.campaignDocuments) {
                        const res = await fetch("/api/campaigns/wizard/extract-document-memory", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({
                                document_text: doc.content || "",
                                document_title: doc.title || "Campaign Document",
                                api_key: apiKey,
                                known_entities: rawCollected,
                                player_names: playerNames,
                                campaign_name: campName
                            })
                        });

                        if (res.ok) {
                            const data = await res.json();
                            if (Array.isArray(data.entities) && data.entities.length > 0) {
                                rawCollected = data.entities;
                            }
                        } else {
                            const err = await res.json();
                            console.warn(`[Wizard] Extraction failed for document '${doc.title}':`, err);
                        }
                    }
                }

                // 2b. Extract cross-referenced NPCs/Locations/Hooks from Character Dossiers & Starting Hook
                const dossierParts = [];
                if (this.partyOverview) dossierParts.push(`Party Overview:\n${this.partyOverview}`);
                (this.characterDossiers || []).forEach(d => {
                    dossierParts.push(`${d.title}:\n${d.content}`);
                });
                if (initialHook && initialHook.value.trim()) {
                    dossierParts.push(`Starting Hook:\n${initialHook.value.trim()}`);
                }
                if (dossierParts.length > 0) {
                    const res = await fetch("/api/campaigns/wizard/extract-document-memory", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            document_text: dossierParts.join("\n\n"),
                            document_title: "Party Backstories & Opening Hook",
                            api_key: apiKey,
                            known_entities: rawCollected,
                            player_names: playerNames,
                            campaign_name: campName
                        })
                    });
                    if (res.ok) {
                        const data = await res.json();
                        if (Array.isArray(data.entities) && data.entities.length > 0) {
                            rawCollected = data.entities;
                        }
                    }
                }

                // 3. World Seeding Fallback (only if no sessions, docs, or dossier hooks yielded entities)
                if (this.parsedSessions.length === 0 && this.campaignDocuments.length === 0 && rawCollected.length === 0) {
                    const res = await fetch("/api/campaigns/wizard/seed-world", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                            setting_blurb: settingBlurb ? settingBlurb.value.trim() : "",
                            starting_location: startLoc ? startLoc.value.trim() : "",
                            active_ruleset: rulesetSelect ? rulesetSelect.value : "D&D 5.5e (2024 Revision)",
                            api_key: apiKey,
                            player_names: playerNames,
                            campaign_name: campName
                        })
                    });

                    if (!res.ok) {
                        const err = await res.json();
                        throw new Error(err.detail || "World seeding failed.");
                    }

                    const data = await res.json();
                    rawCollected.push(...(data.entities || []));
                }

                // 4. Final backend alias-aware merge & guardrail pass
                const mergeRes = await fetch("/api/campaigns/wizard/merge-entities", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        entities: rawCollected,
                        exclude_player_names: playerNames,
                        exclude_titles: [campName, ...this.campaignDocuments.map(d => d.title)].filter(Boolean)
                    })
                });
                const finalEntities = mergeRes.ok ? ((await mergeRes.json()).entities || rawCollected) : rawCollected;

                this.extractedEntities = finalEntities.map(ent => ({
                    ...ent,
                    _selected: true,
                    is_major: Boolean(ent.is_major)
                }));
                this.hasRunExtraction = true;
                this.renderExtractedEntities();
                if (resultsBox) resultsBox.style.display = "flex";
            } catch (err) {
                console.error("[Wizard] Discovery error:", err);
                alert("Discovery error: " + err.message);
            } finally {
                if (loadingBox) loadingBox.style.display = "none";
                if (runBtn) runBtn.disabled = false;
            }
        },

        renderExtractedEntities() {
            const listEl = document.getElementById("wizard-extracted-entities-list");
            const countBadge = document.getElementById("wizard-extracted-count-badge");
            if (!listEl) return;

            const total = this.extractedEntities.length;
            const selected = this.extractedEntities.filter(e => e._selected !== false).length;

            if (countBadge) {
                countBadge.textContent = `${selected} of ${total} Selected`;
            }

            listEl.innerHTML = "";
            if (this.extractedEntities.length === 0) {
                listEl.innerHTML = `<div style="text-align: center; color: var(--color-text-muted); font-size: 0.75rem; padding: 15px;">No entities discovered yet. Click the button above to extract lore or discover starter memories.</div>`;
                return;
            }

            const filter = this.activeProposalFilter || "all";
            const visibleItems = this.extractedEntities.map((ent, idx) => ({ ent, idx })).filter(({ ent }) => {
                if (filter === "all") return true;
                if (filter === "Major Campaign Info") return ent.category === "Major Campaign Info" || ent.category === "Major Lore";
                return ent.category === filter;
            });

            if (visibleItems.length === 0) {
                listEl.innerHTML = `<div style="text-align: center; color: var(--color-text-muted); font-size: 0.75rem; padding: 15px;">No entities match category '${filter}'.</div>`;
                return;
            }

            const safeEscape = (str) => {
                if (typeof window.escapeHtml === "function") return window.escapeHtml(str);
                if (!str) return "";
                return String(str).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
            };

            visibleItems.forEach(({ ent, idx }) => {
                const card = document.createElement("div");
                card.style.cssText = "display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); border-radius: 4px; transition: border-color 0.2s;";
                if (ent.is_major) {
                    card.style.borderColor = "rgba(212,175,55,0.6)";
                    card.style.background = "rgba(212,175,55,0.04)";
                }

                const isChecked = ent._selected !== false;
                const starColor = ent.is_major ? "var(--accent-gold)" : "var(--color-text-muted)";
                const starGlyph = ent.is_major ? "★" : "☆";
                const aliasesStr = Array.isArray(ent.aliases) && ent.aliases.length > 0 ? `aka ${ent.aliases.join(", ")}` : "";
                const certaintyTag = ent.certainty && ent.certainty !== "Canon"
                    ? `<span style="font-size: 0.65rem; padding: 1px 5px; border-radius: 3px; background: rgba(245,158,11,0.15); border: 1px solid #f59e0b; color: #f59e0b;">${safeEscape(ent.certainty)}</span>`
                    : "";
                const regionTag = ent.region
                    ? `<span style="font-size: 0.65rem; padding: 1px 5px; border-radius: 3px; background: rgba(56,189,248,0.12); border: 1px solid #38bdf8; color: #38bdf8;">📍 ${safeEscape(ent.region)}</span>`
                    : "";

                card.innerHTML = `
                    <div style="display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;">
                        <div style="display: flex; align-items: center; gap: 8px; flex: 1; min-width: 200px;">
                            <input type="checkbox" class="wizard-extracted-checkbox" data-idx="${idx}" ${isChecked ? "checked" : ""} style="cursor: pointer; accent-color: var(--accent-gold);">
                            <button type="button" class="wizard-toggle-star-btn" data-idx="${idx}" style="background: none; border: none; font-size: 1.1rem; color: ${starColor}; cursor: pointer; padding: 0;" title="Toggle Core Memory (Permanently active in agent prompts)">${starGlyph}</button>
                            <input type="text" class="wizard-extracted-name" data-idx="${idx}" value="${safeEscape(ent.name || '')}" placeholder="Entity Name" style="flex: 1; font-size: 0.8rem; font-weight: bold; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px; padding: 2px 6px;">
                        </div>
                        <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
                            ${certaintyTag}
                            ${regionTag}
                            <select class="wizard-extracted-cat" data-idx="${idx}" style="font-size: 0.7rem; background: var(--bg-darker); border: 1px solid var(--border-color); color: var(--color-text); border-radius: 3px; padding: 2px 4px;">
                                <option value="NPC" ${ent.category === 'NPC' ? 'selected' : ''}>⚔️ NPC</option>
                                <option value="Monster / Creature" ${ent.category === 'Monster / Creature' ? 'selected' : ''}>👹 Monster</option>
                                <option value="Location" ${ent.category === 'Location' ? 'selected' : ''}>🏰 Location</option>
                                <option value="Faction" ${ent.category === 'Faction' ? 'selected' : ''}>🏴 Faction</option>
                                <option value="Quest / Adventure" ${ent.category === 'Quest / Adventure' ? 'selected' : ''}>📜 Quest</option>
                                <option value="Relic / Item" ${ent.category === 'Relic / Item' ? 'selected' : ''}>✨ Relic / Item</option>
                                <option value="Party Asset" ${ent.category === 'Party Asset' ? 'selected' : ''}>💎 Party Asset</option>
                                <option value="Major Campaign Info" ${(ent.category === 'Major Campaign Info' || ent.category === 'Major Lore') ? 'selected' : ''}>🌟 Major Lore</option>
                            </select>
                            <input type="text" class="wizard-extracted-status" data-idx="${idx}" value="${safeEscape(ent.status || 'Active')}" placeholder="Status" style="font-size: 0.7rem; width: 85px; background: rgba(0,0,0,0.3); border: 1px solid var(--border-color); color: var(--accent-green); border-radius: 3px; padding: 2px 4px;">
                            <button type="button" class="wizard-del-ent-btn" data-idx="${idx}" style="background: none; border: none; color: #f87171; cursor: pointer; font-size: 0.9rem;" title="Discard proposed entity">&times;</button>
                        </div>
                    </div>
                    ${aliasesStr ? `<div style="font-size: 0.68rem; color: var(--accent-gold); padding-left: 26px;">Aliases: ${safeEscape(aliasesStr)}</div>` : ""}
                    <div>
                        <textarea class="wizard-extracted-details" data-idx="${idx}" placeholder="Public lore, geography, rarity, or observable notes..." style="width: 100%; height: 42px; font-size: 0.72rem; padding: 4px 6px; background: rgba(0,0,0,0.25); border: 1px solid var(--border-color); color: var(--color-text-muted); border-radius: 3px; box-sizing: border-box; resize: vertical;">${safeEscape(ent.details || '')}</textarea>
                    </div>
                    ${ent.gm_secrets ? `
                    <div>
                        <textarea class="wizard-extracted-secrets" data-idx="${idx}" placeholder="GM-only secrets & true motives..." style="width: 100%; height: 36px; font-size: 0.7rem; padding: 4px 6px; background: rgba(212,175,55,0.06); border: 1px dashed rgba(212,175,55,0.5); color: var(--accent-gold); border-radius: 3px; box-sizing: border-box; resize: vertical;">${safeEscape(ent.gm_secrets)}</textarea>
                    </div>` : ""}
                `;

                const cb = card.querySelector(".wizard-extracted-checkbox");
                if (cb) {
                    cb.addEventListener("change", (e) => {
                        this.extractedEntities[idx]._selected = e.target.checked;
                        const selCount = this.extractedEntities.filter(it => it._selected !== false).length;
                        if (countBadge) countBadge.textContent = `${selCount} of ${this.extractedEntities.length} Selected`;
                    });
                }

                const starBtn = card.querySelector(".wizard-toggle-star-btn");
                if (starBtn) {
                    starBtn.addEventListener("click", () => {
                        this.extractedEntities[idx].is_major = !this.extractedEntities[idx].is_major;
                        this.renderExtractedEntities();
                    });
                }

                const nameInp = card.querySelector(".wizard-extracted-name");
                if (nameInp) {
                    nameInp.addEventListener("input", (e) => {
                        this.extractedEntities[idx].name = e.target.value.trim();
                    });
                }

                const catSel = card.querySelector(".wizard-extracted-cat");
                if (catSel) {
                    catSel.addEventListener("change", (e) => {
                        this.extractedEntities[idx].category = e.target.value;
                    });
                }

                const statusInp = card.querySelector(".wizard-extracted-status");
                if (statusInp) {
                    statusInp.addEventListener("input", (e) => {
                        this.extractedEntities[idx].status = e.target.value.trim();
                    });
                }

                const delBtn = card.querySelector(".wizard-del-ent-btn");
                if (delBtn) {
                    delBtn.addEventListener("click", () => {
                        this.extractedEntities.splice(idx, 1);
                        this.renderExtractedEntities();
                    });
                }

                const detailsArea = card.querySelector(".wizard-extracted-details");
                if (detailsArea) {
                    detailsArea.addEventListener("input", (e) => {
                        this.extractedEntities[idx].details = e.target.value;
                    });
                }

                const secretsArea = card.querySelector(".wizard-extracted-secrets");
                if (secretsArea) {
                    secretsArea.addEventListener("input", (e) => {
                        this.extractedEntities[idx].gm_secrets = e.target.value;
                    });
                }

                listEl.appendChild(card);
            });
        },

        // --- COMMIT / SAVE CAMPAIGN ---
        async commitCampaign() {
            const commitBtn = document.getElementById("wizard-commit-btn");
            if (commitBtn) {
                commitBtn.disabled = true;
                commitBtn.textContent = this.wizardMode === "edit" ? "💾 Saving Changes..." : "🚀 Launching Campaign...";
            }

            try {
                const nameInput = document.getElementById("wizard-camp-name");
                const rulesetSelect = document.getElementById("wizard-ruleset");
                const customRuleset = document.getElementById("wizard-custom-ruleset");
                const partyLevel = document.getElementById("wizard-party-level");
                const settingBlurb = document.getElementById("wizard-setting-blurb");
                const startLoc = document.getElementById("wizard-starting-location");
                const startLocDesc = document.getElementById("wizard-starting-location-desc");
                const houseRules = document.getElementById("wizard-house-rules");
                const initialHook = document.getElementById("wizard-initial-hook");
                const providerSelect = document.getElementById("wizard-provider-select");
                const { api_key: selectedApiKey, api_key_label: selectedApiKeyLabel } = this.getSelectedApiKeyPayload();
                const rulebookTextInput = document.getElementById("wizard-rulebook-text-input");
                const skipCheck = document.getElementById("wizard-skip-ai-check");

                // Ensure roster text (including prose dossiers) is parsed cleanly before committing
                await this.parseRosterTextIfNeeded(false);

                // Step 4 Guardrail: if creating with docs/sessions/setting and extraction wasn't run yet, run it for review first
                const hasExtractableContent = this.campaignDocuments.length > 0 ||
                    this.parsedSessions.length > 0 ||
                    (this.characterDossiers || []).length > 0 ||
                    Boolean(settingBlurb && settingBlurb.value.trim()) ||
                    Boolean(startLoc && startLoc.value.trim());

                const bypassGuard = Boolean(this._bypassExtractionGuard || (skipCheck && skipCheck.checked));
                this._bypassExtractionGuard = false;

                if (this.wizardMode === "create" && !bypassGuard && !this.hasRunExtraction && this.extractedEntities.length === 0 && hasExtractableContent) {
                    const isConfigured = Boolean(selectedApiKey && selectedApiKey.trim());
                    if (isConfigured) {
                        this.goToStep(4);
                        await this.runLoreExtractionOrSeeding();
                        if (this.extractedEntities.length > 0) {
                            alert("✨ AI Lore Discovery finished! Review the extracted NPCs, Factions, Locations, and Secrets below, then click '🚀 Launch Campaign' to commit.");
                            return;
                        }
                    }
                }

                let rulesetVal = rulesetSelect ? rulesetSelect.value : "D&D 5.5e (2024 Revision)";
                if (rulesetVal === "Custom" && customRuleset && customRuleset.value.trim()) {
                    rulesetVal = customRuleset.value.trim();
                }

                // 1. Gather Players cleanly (Plugin Providers + Smart Parsed Roster)
                const finalPlayers = [];
                const seenPlayerNames = new Set();
                (this.step2Providers || []).forEach(p => {
                    const extra = typeof p.getSelectedCharacters === "function" ? p.getSelectedCharacters() : [];
                    (extra || []).forEach(ch => {
                        const nm = (ch?.character_name || "").trim();
                        if (nm && !seenPlayerNames.has(nm.toLowerCase())) {
                            seenPlayerNames.add(nm.toLowerCase());
                            finalPlayers.push(ch);
                        }
                    });
                });

                (this.parsedRosterPlayers || []).forEach(p => {
                    const nm = (p.character_name || "").trim();
                    if (nm && !seenPlayerNames.has(nm.toLowerCase())) {
                        seenPlayerNames.add(nm.toLowerCase());
                        finalPlayers.push(p);
                    }
                });

                // 2. Gather Rulebooks
                const rulebooksToCommit = [...this.stagedRulebooks];
                if (rulebookTextInput && rulebookTextInput.value.trim()) {
                    rulebooksToCommit.push({
                        title: `${rulesetVal} Reference Notes`,
                        content: rulebookTextInput.value.trim()
                    });
                }

                // 3. Gather Approved Entities directly from state
                const approvedEntities = this.extractedEntities.filter(e => e._selected !== false).map(e => ({
                    name: e.name,
                    aliases: e.aliases || [],
                    category: e.category,
                    sub_category: e.sub_category || null,
                    region: e.region || null,
                    status: e.status || "Active",
                    details: e.details || "",
                    gm_secrets: e.gm_secrets || "",
                    certainty: e.certainty || "Canon",
                    is_major: Boolean(e.is_major)
                }));

                if (this.wizardMode === "edit" && this.activeCampaignId) {
                    // Update existing campaign
                    const updatePayload = {
                        active_ruleset: rulesetVal,
                        party_level: partyLevel ? partyLevel.value : undefined,
                        setting_blurb: settingBlurb ? settingBlurb.value.trim() : undefined,
                        house_rules: houseRules ? houseRules.value.trim() : undefined,
                        starting_location: startLoc ? startLoc.value.trim() : undefined,
                        starting_location_desc: startLocDesc ? startLocDesc.value.trim() : undefined,
                        gemini_api_key: selectedApiKey,
                        api_key_label: selectedApiKeyLabel || undefined,
                        party_overview: this.partyOverview || undefined,
                        character_dossiers: this.characterDossiers || [],
                        rulebooks: rulebooksToCommit,
                        campaign_documents: this.campaignDocuments,
                        players: finalPlayers,
                        sessions: this.parsedSessions,
                        approved_entities: approvedEntities
                    };

                    const res = await fetch(`/api/campaigns/${this.activeCampaignId}/wizard/update`, {
                        method: "PUT",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(updatePayload)
                    });

                    if (!res.ok) {
                        const err = await res.json();
                        throw new Error(err.detail || "Failed to update campaign.");
                    }

                    const result = await res.json();
                    this.close();

                    alert(`💾 Campaign '${result.campaign_name}' updated successfully!\n\n• ${result.added_rulebooks} New Rulebooks Added\n• ${result.added_players} New Players Added\n• ${result.added_sessions} New Sessions Archived\n• ${this.campaignDocuments.length} Campaign Documents Synced\n• ${result.added_entities} New Memory Entities Synced`);

                    if (typeof loadCampaigns === "function") {
                        await loadCampaigns(this.activeCampaignId);
                    }
                } else {
                    // Create new campaign
                    const createPayload = {
                        campaign_name: nameInput ? nameInput.value.trim() : "New Campaign",
                        active_ruleset: rulesetVal,
                        party_level: partyLevel ? partyLevel.value : "Tier 1 (Level 1)",
                        setting_blurb: settingBlurb ? settingBlurb.value.trim() : "",
                        starting_location: startLoc ? startLoc.value.trim() : "",
                        starting_location_desc: startLocDesc ? startLocDesc.value.trim() : "",
                        house_rules: houseRules ? houseRules.value.trim() : "",
                        initial_hook: initialHook ? initialHook.value.trim() : "",
                        party_overview: this.partyOverview || "",
                        character_dossiers: this.characterDossiers || [],
                        campaign_type: this.campaignType,
                        llm_provider: providerSelect ? providerSelect.value : "gemini",
                        api_key: selectedApiKey || "",
                        api_key_label: selectedApiKeyLabel || undefined,
                        rulebooks: rulebooksToCommit,
                        campaign_documents: this.campaignDocuments,
                        players: finalPlayers,
                        sessions: this.parsedSessions,
                        approved_entities: approvedEntities
                    };

                    const res = await fetch("/api/campaigns/wizard/commit", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(createPayload)
                    });

                    if (!res.ok) {
                        const err = await res.json();
                        throw new Error(err.detail || "Failed to commit campaign.");
                    }

                    const result = await res.json();
                    this.close();

                    alert(`🎉 Campaign '${result.campaign_name}' successfully launched!\n\n• Ruleset: ${result.active_ruleset}\n• ${result.sessions_count} Sessions Archived in Layer 3\n• ${result.players_count} Player Characters Added\n• ${this.campaignDocuments.length} World Documents Stored\n• ${result.entities_count} Lore Entities & Locations Synced`);

                    if (typeof loadCampaigns === "function") {
                        await loadCampaigns(result.campaign_id);
                    }

                    this.injectFirstTurnPromptChips(result.campaign_name);
                }
            } catch (err) {
                console.error("[Wizard] Launch/Save failed:", err);
                alert("Operation failed: " + err.message);
            } finally {
                if (commitBtn) {
                    commitBtn.disabled = false;
                    commitBtn.textContent = this.wizardMode === "edit" ? "💾 Save Changes & Sync" : "🚀 Launch Campaign";
                }
            }
        },

        injectFirstTurnPromptChips(campName) {
            // Provide helpful starter suggestion chips in the Loremaster chat pane
            const chatContainer = document.getElementById("chat-messages-loremaster");
            if (!chatContainer) return;

            const banner = document.createElement("div");
            banner.className = "chat-bubble agent";
            banner.style.cssText = "background: rgba(212,175,55,0.08); border: 1px solid var(--accent-gold); margin: 8px 0;";
            banner.innerHTML = `
                <div class="chat-avatar" style="background: var(--accent-gold); color: #000; font-weight: bold;">GM</div>
                <div class="chat-text">
                    <strong style="color: var(--accent-gold);">✨ Welcome to ${campName}!</strong>
                    <div style="font-size: 0.74rem; color: var(--color-text-muted); margin: 4px 0 8px 0;">
                        Your campaign memory, active ruleset, and party roster have been seeded. Here are quick actions you can try:
                    </div>
                    <div style="display: flex; flex-wrap: wrap; gap: 6px;">
                        <button type="button" class="wizard-starter-chip" data-agent="loremaster" data-prompt="Give me a vivid narrative intro to our campaign setting and a dramatic opening hook for our adventurers." style="font-size: 0.7rem; padding: 4px 8px; background: rgba(0,0,0,0.4); border: 1px solid var(--accent-gold); color: var(--accent-gold); border-radius: 4px; cursor: pointer;">
                            📜 Loremaster: Setting Intro &amp; Hook
                        </button>
                        <button type="button" class="wizard-starter-chip" data-agent="the_smith" data-prompt="Inspect our party composition and suggest an appropriate balanced encounter or challenge rating for our starting region." style="font-size: 0.7rem; padding: 4px 8px; background: rgba(0,0,0,0.4); border: 1px solid var(--accent-red); color: var(--accent-red); border-radius: 4px; cursor: pointer;">
                            ⚔️ The Smith: Check Party Balance
                        </button>
                        <button type="button" class="wizard-starter-chip" data-agent="the_artist" data-prompt="Generate a scenic landscape depiction of our starting location to set the atmosphere." style="font-size: 0.7rem; padding: 4px 8px; background: rgba(0,0,0,0.4); border: 1px solid #38bdf8; color: #38bdf8; border-radius: 4px; cursor: pointer;">
                            🎨 The Artist: Starting Location Art
                        </button>
                    </div>
                </div>
            `;
            chatContainer.appendChild(banner);
            chatContainer.scrollTop = chatContainer.scrollHeight;

            banner.querySelectorAll(".wizard-starter-chip").forEach(chip => {
                chip.addEventListener("click", () => {
                    const agent = chip.getAttribute("data-agent");
                    const prompt = chip.getAttribute("data-prompt");

                    // Switch to agent tab if needed
                    const tabBtn = document.querySelector(`.tab-btn[data-tab="${agent}"]`);
                    if (tabBtn) tabBtn.click();

                    const inputEl = document.getElementById(`chat-input-${agent}`);
                    if (inputEl) {
                        inputEl.value = prompt;
                        inputEl.focus();
                    }
                });
            });
        }
    };

    // Initialize when DOM is ready
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => CampaignWizard.init());
    } else {
        CampaignWizard.init();
    }

    window.CampaignWizard = CampaignWizard;
})();
