/**
 * Tactical Battle Map Builder - Client Engine (v1.5.0 - tt-rpg.app Calibrated Architecture)
 * Handles full-screen multi-layer canvas, 5ft visual grid, dual-layer terrain/stamp separation,
 * 1-100 continuous brush scaler with dynamic hover cursor, centered stamp placement with ghost preview,
 * elevation ridge tool with downhill hachures, atmosphere/lighting selection, AI cartographer prompt polisher,
 * live single-master AI synthesis, split-opacity review, and VTT WebP export.
 */

(function () {
    const BMB = {
        campaignId: null,
        currentMapId: null,
        gridWidth: 32,
        gridHeight: 32,
        gridCellSize: 70,
        artStyle: "inked_watercolor",
        strictElevationChokes: true,
        environmentType: "outdoor",
        atmosphere: "daylight",
        renderMode: "single_master",
        gridSnap: false,
        cliffDropDirection: "down",
        elevationData: [],
        palette: {},
        activeSlotKey: "slot_1",
        activeTool: "brush",
        brushWidth: 24,
        activeStamp: null,
        stampSize: 1,
        stampRotation: 0,
        stamps: [],
        selectedStampIndex: null,
        isDraggingStamp: false,
        history: [],
        redoStack: [],
        isDrawing: false,
        startX: 0,
        startY: 0,
        previewSnapshot: null,
        renderedImageUrl: null,
        candidateImages: [],
        currentStrokePoints: [],
        activeLightboxIndex: 0,
        zoomLevel: 1.0,
        panX: 0,
        panY: 0,
        isPanning: false,
        panStartX: 0,
        panStartY: 0,
        customStamps: [],
        sceneStamps: [],
        _stampEditContext: null,
        coreStampDefaults: {
            door: {
                type: "door",
                label: "Door",
                icon: "🚪",
                directive: "Heavy reinforced iron-banded timber dungeon door set flush into the adjacent wall boundary (strictly 5 feet across)."
            },
            bridge: {
                type: "bridge",
                label: "Bridge",
                icon: "🌉",
                directive: "Rustic wooden suspension bridge constructed of weathered timber planks bound with hemp rope, spanning across the liquid or chasm gap."
            },
            stairs: {
                type: "stairs",
                label: "Stairs",
                icon: "🪜",
                directive: "Weathered architectural stone steps carved directly into the rock face with worn treads and subtle moss, leading up between elevations."
            },
            chest: {
                type: "chest",
                label: "Altar",
                icon: "🏛️",
                directive: "Ancient weathered megalithic altar carved from dark basalt, adorned with eroded runic carvings and nestled naturally into the terrain."
            },
            light: {
                type: "light",
                label: "Light",
                icon: "💡",
                directive: "Active localized light source (brazier, torch sconce, or glowing magical crystal) casting a warm radial halo of ambient illumination across the surrounding ground."
            }
        },
        _draftSaveTimer: null,
        _hasBuiltPalette: false,
        _hasEditedPaletteOrStamps: false,
        _hasPolished: false,
        _needsPolish: false,
        _hasUsedCopilot: false,
        copilotHistory: [],

        // Environment Palettes
        envPalettes: {
            outdoor: {
                "slot_1": { "hex": "#8B8589", "name": "Damp Earth / Forest Floor", "desc": "Rich damp soil or forest floor" },
                "slot_2": { "hex": "#C2B280", "name": "Sandy Path / Trail", "desc": "Worn dirt trail or beach sand" },
                "slot_3": { "hex": "#1F1F1F", "name": "Ancient Stone / Ruin", "desc": "Weathered monolith or bedrock" },
                "slot_4": { "hex": "#1E3F66", "name": "Water / River / Ocean", "desc": "Turquoise shallows to deep blue" },
                "slot_5": { "hex": "#5A3D28", "name": "Cliff Face / Elevation", "desc": "Steep rocky bluff or terrace drop" },
                "slot_6": { "hex": "#3B5323", "name": "Dense Foliage / Canopy", "desc": "Lush grass and forest trees" }
            },
            indoor: {
                "slot_1": { "hex": "#8B8589", "name": "Flagstone Floor", "desc": "Smooth hewn stone tiles or pavers" },
                "slot_2": { "hex": "#C2B280", "name": "Wood Planks / Corridor", "desc": "Aged timber floorboards or runner" },
                "slot_3": { "hex": "#1F1F1F", "name": "Solid Dungeon Wall", "desc": "Dense cut stone masonry wall" },
                "slot_4": { "hex": "#1E3F66", "name": "Pit / Chasm / Liquid", "desc": "Spike pit, acid pool, or flood" },
                "slot_5": { "hex": "#5A3D28", "name": "Elevated Dais / Ledge", "desc": "Raised ritual dais or balcony" },
                "slot_6": { "hex": "#3B5323", "name": "Rubble / Debris / Moss", "desc": "Stone rubble or fungal growth" }
            },
            dwarven_forge: {
                "slot_1": { "hex": "#43464B", "name": "Hewn Basalt Pavers", "desc": "Dark volcanic flagstones with glowing runic mortar" },
                "slot_2": { "hex": "#708090", "name": "Runed Iron Floor Plates", "desc": "Heavy dwarf-forged iron plates bolted into rock" },
                "slot_3": { "hex": "#1A1A1D", "name": "Solid Basalt Bedrock Wall", "desc": "Impassable jagged subterranean bedrock wall", "is_impassable": true },
                "slot_4": { "hex": "#FF4500", "name": "Molten Magma Channel", "desc": "Glowing orange molten lava trench with surface crust", "is_impassable": true },
                "slot_5": { "hex": "#5C4033", "name": "Masterwork Forge Dais", "desc": "Raised granite anvil platform (+15ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#2F2F2F", "name": "Coal Slag & Ash Heaps", "desc": "Crunchy volcanic slag and pulverized charcoal" }
            },
            sunken_crypt: {
                "slot_1": { "hex": "#555D50", "name": "Cracked Mossy Pavers", "desc": "Slippery tomb flagstones lined with damp lichen" },
                "slot_2": { "hex": "#778899", "name": "Sarcophagus Alcoves", "desc": "Carved limestone crypt chambers and ossuary niches" },
                "slot_3": { "hex": "#1C1C1C", "name": "Ancient Dungeon Wall", "desc": "Impassable thick hewn stone masonry barrier", "is_impassable": true },
                "slot_4": { "hex": "#2E4A3E", "name": "Murky Stagnant Flood", "desc": "Calf-deep murky green floodwater concealing submerged tiles" },
                "slot_5": { "hex": "#696969", "name": "Elevated Tomb Altar", "desc": "Raised sepulcher platform (+10ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#8FBC8F", "name": "Bone Piles & Rubble", "desc": "Shattered skeletal remains and crumbled ceiling stone" }
            },
            mountain_canyon: {
                "slot_1": { "hex": "#8B8589", "name": "Canyon Floor with Scree", "desc": "Hard-packed canyon floor with talus rock debris" },
                "slot_2": { "hex": "#C2B280", "name": "Dirt Canyon Trail", "desc": "Worn dirt roadway trodden by pack mules" },
                "slot_3": { "hex": "#1F1F1F", "name": "Bottomless Chasm Fissure", "desc": "Impassable vertical fault abyss dropping into blackness", "is_impassable": true },
                "slot_4": { "hex": "#2B4C6F", "name": "Rushing Mountain Stream", "desc": "Frothing mountain torrent over polished riverstones" },
                "slot_5": { "hex": "#5A3D28", "name": "Elevated Granite Cliff Bluff", "desc": "Towering vertical rock strata (+20ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#334D2E", "name": "Alpine Pines & Scrub", "desc": "Gnarly mountain pine roots and hardy scrub bushes" }
            },
            gothic_cloister: {
                "slot_1": { "hex": "#6E736E", "name": "Weathered Cloister Pavers", "desc": "Chiseled abbey courtyard tiles worn smooth by pilgrims" },
                "slot_2": { "hex": "#9E978E", "name": "Arched Colonnade Walkway", "desc": "Covered arcade corridor bordered by gothic columns" },
                "slot_3": { "hex": "#1F1F1F", "name": "Buttressed Abbey Wall", "desc": "Impassable fortified limestone exterior wall", "is_impassable": true },
                "slot_4": { "hex": "#1E3F66", "name": "Reflection Fountain Basin", "desc": "Carved stone ornamental fountain with translucent water" },
                "slot_5": { "hex": "#5E4838", "name": "High Altar Dais", "desc": "Elevated sanctuary dais (+10ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#2D4123", "name": "Overgrown Cloister Garden", "desc": "Wild creeping ivy, thorny rose brambles, and medicinal herbs" }
            },
            astral_void: {
                "slot_1": { "hex": "#0A0814", "name": "Infinite Astral Void", "desc": "Star-studded cosmic space dropping into an infinite starry abyss" },
                "slot_2": { "hex": "#475569", "name": "Shattered Astral Monolith", "desc": "Ancient cosmic basalt stone floating suspended in zero-g" },
                "slot_3": { "hex": "#A855F7", "name": "Glowing Eldritch Sigil", "desc": "Pulsing violet and magenta runic circle carved with alien symbols" },
                "slot_4": { "hex": "#1E293B", "name": "Crystalline Floating Debris", "desc": "Suspended crystal shards and orbiting asteroid rubble" },
                "slot_5": { "hex": "#64748B", "name": "High Planar Sanctum", "desc": "Raised ritual dais (+20ft elevation) overlooking the cosmic void", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#38BDF8", "name": "Planar Energy Shallows", "desc": "Translucent cyan planar rift current flowing across rock" }
            },
            swamp_ruins: {
                "slot_1": { "hex": "#3D4A3E", "name": "Damp Peat Soil & Mud", "desc": "Soggy dark peat bog with decaying leaves and brackish puddles" },
                "slot_2": { "hex": "#8A795D", "name": "Rotting Timber Boardwalk", "desc": "Weathered wooden plank pathway raised slightly above the muck" },
                "slot_3": { "hex": "#1C241D", "name": "Twisted Mangrove Roots", "desc": "Impassable tangled cypress roots and dense marsh barrier", "is_impassable": true },
                "slot_4": { "hex": "#2B3D26", "name": "Murky Swamp Water", "desc": "Stagnant murky green bog water with duckweed and submerged snags" },
                "slot_5": { "hex": "#5A4D3B", "name": "Sunken Witch Mound", "desc": "Raised mossy earthen hillock or sunken altar mound (+10ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#4E6E45", "name": "Weeping Willows & Reeds", "desc": "Dense weeping willow branches, reeds, and hanging spanish moss" }
            },
            desert_oasis: {
                "slot_1": { "hex": "#D4AF37", "name": "Wind-Rippled Sand Dunes", "desc": "Soft golden desert sands with fine windblown ripple ridges" },
                "slot_2": { "hex": "#E6C280", "name": "Sun-Baked Stone Pavers", "desc": "Ancient cracked sandstone courtyard pavers bleached by sun" },
                "slot_3": { "hex": "#2B2118", "name": "Sandstone Canyon Wall", "desc": "Impassable sheer red-gold sandstone bedrock cliff face", "is_impassable": true },
                "slot_4": { "hex": "#008080", "name": "Crystalline Oasis Pool", "desc": "Translucent turquoise natural spring water bordered by date palms" },
                "slot_5": { "hex": "#8C6239", "name": "Carved Sandstone Terrace", "desc": "Raised desert temple terrace and columned ruin ledge (+15ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#3A5F0B", "name": "Lush Date Palm Canopy", "desc": "Vibrant emerald palm fronds, papyrus reeds, and desert shrubbery" }
            },
            frozen_tundra: {
                "slot_1": { "hex": "#D8E2DC", "name": "Wind-Packed Hard Snow", "desc": "Crusted snowpack and hard-packed glacial powder with boot tracks" },
                "slot_2": { "hex": "#A8B5B2", "name": "Frost-Cracked Cobblestones", "desc": "Icy cobblestone trail dusted with drifting snow" },
                "slot_3": { "hex": "#19222D", "name": "Glacial Blue Ice Wall", "desc": "Impassable sheer vertical wall of compressed blue glacial ice", "is_impassable": true },
                "slot_4": { "hex": "#1B3B5F", "name": "Frozen Abyss Crevasse", "desc": "Bottomless glacial chasm revealing deep navy and cyan ice chasms" },
                "slot_5": { "hex": "#5B6B7C", "name": "Elevated Glacial Shelf", "desc": "Raised permafrost terrace and wind-scoured ice bluff (+20ft elevation)", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#4A5A52", "name": "Hoarfrost Pines & Rocks", "desc": "Dense snow-laden evergreen firs and rime-frosted boulders" }
            },
            underdark_chasm: {
                "slot_1": { "hex": "#3E384D", "name": "Purple Fungal Turf", "desc": "Soft violet subterranean moss and luminous fungal spore growth" },
                "slot_2": { "hex": "#5C526B", "name": "Drow Carved Basalt", "desc": "Smooth hewn obsidian pavers with web-patterned silver inlay" },
                "slot_3": { "hex": "#120E1C", "name": "Bottomless Underdark Chasm", "desc": "Impassable sheer subterranean chasm falling into eternal darkness", "is_impassable": true },
                "slot_4": { "hex": "#0D2B45", "name": "Black Subterranean River", "desc": "Cold, glassy subterranean river reflecting faint bioluminescent light" },
                "slot_5": { "hex": "#6C5B7B", "name": "Raised Spider-Sanctum Dais", "desc": "Carved obsidian altar platform (+15ft elevation) overlooking the cavern", "elevation_tier": "plateau_1" },
                "slot_6": { "hex": "#8A2BE2", "name": "Giant Luminescent Fungi", "desc": "Towering bioluminescent mushroom caps emitting soft azure and violet glow" }
            }
        },

        // Context-rich Starter Prompts & 1-Click Suggestion Chips
        presetStarters: {
            outdoor: "Temperate forest glade bordered by mossy stones, a winding dirt trail, and a clear shallow stream.",
            indoor: "Dungeon stronghold with hewn flagstone rooms, heavy oak timber doors, and fortified stone walls.",
            dwarven_forge: "Subterranean fortress forge carved from dark basalt, bubbling molten lava channels, massive iron anvils, and glowing rune-carved floor plates.",
            sunken_crypt: "Flooded limestone burial vault with cracked stone sarcophagi, murky stagnant water pools, bone piles, and lichen-covered flagstone corridors.",
            mountain_canyon: "High-altitude mountain gorge with towering sheer granite cliffs, rushing whitewater stream, and loose talus scree along the switchback trails.",
            gothic_cloister: "Moonlit gothic monastery courtyard paved in worn flagstones, vaulted stone colonnades, and central decorative reflection pool bordered by ivy.",
            astral_void: "Shattered obsidian planar temple floating suspended in the cosmic astral void, surrounded by orbiting crystal shards and glowing purple runes.",
            swamp_ruins: "Murky sunken swamp with rotting wooden boardwalks crossing black peat bogs, weeping willow roots, and half-submerged mossy stone altar.",
            desert_oasis: "Wind-sculpted golden sand dunes surrounding a crystal-clear natural spring pool, shaded by date palms with ancient sandstone masonry ruins.",
            frozen_tundra: "Glacial blue ice sheet cleft by deep crevasse chasms, wind-blown snowdrifts, and frost-rimed monolithic stone arches.",
            underdark_chasm: "Subterranean fungal grove with towering violet bioluminescent mushrooms, black subterranean river, and carved drow obsidian bridge."
        },
        presetSuggestions: {
            outdoor: ["+ Campfire & Bedrolls", "+ Fallen Hollow Log", "+ Stepping Stones", "+ Overgrown Dolmen"],
            indoor: ["+ Iron Wall Sconces", "+ Heavy Oak Chest", "+ Bloodstained Table", "+ Weapon Rack"],
            dwarven_forge: ["+ Molten Iron Crucible", "+ Gilded Anvil Dais", "+ Quenched Trough", "+ Blast Furnace"],
            sunken_crypt: ["+ Desecrated Sarcophagus", "+ Waterlogged Torches", "+ Iron Portcullis", "+ Scattered Skulls"],
            mountain_canyon: ["+ Rope Bridge", "+ Scree Slide", "+ Eyrie Bluff", "+ Cascading Waterfall"],
            gothic_cloister: ["+ Gargoyle Perch", "+ Stained Glass Shards", "+ Overgrown Fountain", "+ Weathered Statues"],
            astral_void: ["+ Drifting Comet Tail", "+ Void Portal Vortex", "+ Levitating Monolith", "+ Cosmic Silver Chords"],
            swamp_ruins: ["+ Rotten Rowboat", "+ Sunken Idol", "+ Witch Hut Stilts", "+ Will-o'-Wisp Grove"],
            desert_oasis: ["+ Camel Caravan Camp", "+ Crumbling Obelisk", "+ Palm Frond Pavilions", "+ Spring Caustics"],
            frozen_tundra: ["+ Mammoth Bones", "+ Shivering Campfire", "+ Ice Bridge Span", "+ Ancient Runestone"],
            underdark_chasm: ["+ Drow Web Netting", "+ Glowing Spores", "+ Stalagmite Cluster", "+ Sacrificial Altar"]
        },

        // DOM elements
        modal: null,
        drawingCanvas: null,
        stampCanvas: null,
        gridCanvas: null,
        drawCtx: null,
        stampCtx: null,
        gridCtx: null,
        underlayImg: null,
        canvasWrapper: null,
        brushCursor: null,
        viewport: null,
        inpaintBox: null,
        isSelectingInpaint: false,
        inpaintStartCell: null,
        inpaintCurrentCell: null,
        inpaintHistoryCount: 0,
        inpaintRedoCount: 0,
        plateHistory: [],
        cloudImageUrl: null,
        currentPrepCardId: null,
        resolutionTier: "auto",
        deliveryMode: "live",
        batchJobId: null,
        batchStatus: "none",
        batchError: null,
        pendingBatchMeta: null,
        _batchPollTimer: null,

        init() {
            this.cacheDOM();
            this.customStamps = [];
            this.bindEvents();
            this.renderStampButtons();
            this.resetPaletteToDefault();
            this.updateRenderOptionsUI();
            this.updateBatchStatusUI();
        },

        cacheDOM() {
            this.modal = document.getElementById("battle-map-builder-modal");
            this.drawingCanvas = document.getElementById("bmb-drawing-canvas");
            this.stampCanvas = document.getElementById("bmb-stamp-canvas");
            this.gridCanvas = document.getElementById("bmb-grid-canvas");
            this.underlayImg = document.getElementById("bmb-underlay-plate");
            this.canvasWrapper = document.getElementById("bmb-canvas-wrapper");
            this.brushCursor = document.getElementById("bmb-brush-cursor");
            this.viewport = document.getElementById("bmb-viewport");

            if (this.drawingCanvas) this.drawCtx = this.drawingCanvas.getContext("2d");
            if (this.stampCanvas) this.stampCtx = this.stampCanvas.getContext("2d");
            if (this.gridCanvas) this.gridCtx = this.gridCanvas.getContext("2d");
        },

        bindEvents() {
            // Global click delegation for any builder openers
            document.addEventListener("click", (e) => {
                const trigger = e.target.closest(".open-bmb-trigger, #open-battle-map-builder-btn, #artist-open-battle-map-builder-btn, #smith-open-battle-map-builder-btn");
                if (trigger) {
                    e.preventDefault();
                    this.open();
                }
            });

            // Close button and backdrop click
            const closeBtn = document.getElementById("bmb-close-btn");
            if (closeBtn) closeBtn.addEventListener("click", () => this.close());

            if (this.modal) {
                this.modal.addEventListener("click", (e) => {
                    if (e.target === this.modal) this.close();
                });
            }

            // Grid size presets
            document.querySelectorAll(".bmb-size-btn").forEach(btn => {
                btn.addEventListener("click", () => {
                    const w = parseInt(btn.dataset.w, 10);
                    const h = parseInt(btn.dataset.h, 10);
                    this.setGridDimensions(w, h);
                });
            });

            // Orientation Flip button
            const flipBtn = document.getElementById("bmb-flip-orientation-btn");
            if (flipBtn) {
                flipBtn.addEventListener("click", () => this.flipOrientation());
            }

            // Live Draft Autosave listeners
            const mapNameInput = document.getElementById("bmb-map-name");
            if (mapNameInput) {
                mapNameInput.addEventListener("input", () => this.debounceDraftSave());
            }
            const scenePromptInput = document.getElementById("bmb-scene-prompt");
            if (scenePromptInput) {
                scenePromptInput.addEventListener("input", () => {
                    this.debounceDraftSave();
                    this.updateWorkflowStepper();
                });
            }

            // Custom Grid Dimensions Apply button & Enter keys
            const applyBtn = document.getElementById("bmb-apply-custom-dim-btn");
            if (applyBtn) {
                applyBtn.addEventListener("click", () => this.applyCustomDimensions());
            }
            const customWInput = document.getElementById("bmb-custom-w");
            const customHInput = document.getElementById("bmb-custom-h");
            if (customWInput) {
                customWInput.addEventListener("keydown", (e) => {
                    if (e.key === "Enter") this.applyCustomDimensions();
                });
            }
            if (customHInput) {
                customHInput.addEventListener("keydown", (e) => {
                    if (e.key === "Enter") this.applyCustomDimensions();
                });
            }

            // Environment Mode (Outdoor / Indoor)
            const outdoorBtn = document.getElementById("bmb-env-outdoor-btn");
            const indoorBtn = document.getElementById("bmb-env-indoor-btn");
            if (outdoorBtn) {
                outdoorBtn.addEventListener("click", () => {
                    outdoorBtn.classList.add("active");
                    if (indoorBtn) indoorBtn.classList.remove("active");
                    this.setEnvironmentType("outdoor");
                });
            }
            if (indoorBtn) {
                indoorBtn.addEventListener("click", () => {
                    indoorBtn.classList.add("active");
                    if (outdoorBtn) outdoorBtn.classList.remove("active");
                    this.setEnvironmentType("indoor");
                });
            }

            // Atmosphere & Lighting Dropdown
            const atmosSelect = document.getElementById("bmb-atmosphere-select");
            if (atmosSelect) {
                atmosSelect.addEventListener("change", (e) => {
                    this.atmosphere = e.target.value;
                });
            }

            // Biome Preset Dropdown
            const biomeSelect = document.getElementById("bmb-biome-preset-select");
            if (biomeSelect) {
                biomeSelect.addEventListener("change", (e) => {
                    const val = e.target.value;
                    if (val) this.setBiomePreset(val);
                });
            }

            // Unlock / Reset Biome Presets Escape Hatch
            const unlockBiomeBtn = document.getElementById("bmb-unlock-biome-btn");
            if (unlockBiomeBtn) {
                unlockBiomeBtn.addEventListener("click", () => {
                    if (!confirm("Reset custom palette and scene stamps back to default so you can choose a Biome Preset?\n\n(Your written Scene Description will be kept.)")) {
                        return;
                    }
                    this._hasBuiltPalette = false;
                    this._hasEditedPaletteOrStamps = false;
                    this.sceneStamps = [];
                    this.resetPaletteToDefault();
                    this.updateWorkflowStepper();
                    this.debounceDraftSave();
                });
            }

            // Artistic Style Dropdown
            const styleSelect = document.getElementById("bmb-art-style-select");
            if (styleSelect) {
                styleSelect.addEventListener("change", (e) => {
                    this.artStyle = e.target.value;
                    this.debounceDraftSave();
                });
            }

            // Strict Elevation Choke Points Checkbox
            const chokeToggle = document.getElementById("bmb-toggle-strict-chokes");
            if (chokeToggle) {
                chokeToggle.addEventListener("change", (e) => {
                    this.strictElevationChokes = e.target.checked;
                });
            }

            // "✨ Polish Description" (1-Click Inline AI Prompt Polish)
            const polishBtn = document.getElementById("bmb-enhance-prompt-btn");
            if (polishBtn) {
                polishBtn.addEventListener("click", () => this.enhancePrompt());
            }

            // "💬 Co-Pilot" (Opens Cartographer Co-Pilot Drawer)
            const copilotBtn = document.getElementById("bmb-open-copilot-btn");
            if (copilotBtn) {
                copilotBtn.addEventListener("click", () => this.openArtistChatDrawer());
            }

            // Art style cards
            document.querySelectorAll(".bmb-style-card").forEach(card => {
                card.addEventListener("click", () => {
                    document.querySelectorAll(".bmb-style-card").forEach(c => c.classList.remove("active"));
                    card.classList.add("active");
                    this.artStyle = card.dataset.style;
                });
            });

            // Derive palette button
            const deriveBtn = document.getElementById("bmb-derive-palette-btn");
            if (deriveBtn) {
                deriveBtn.addEventListener("click", () => this.derivePalette());
            }

            // Custom palette slot modal triggers
            const addSlotBtn = document.getElementById("bmb-add-palette-slot-btn");
            if (addSlotBtn) addSlotBtn.addEventListener("click", () => this.openCustomSlotModal());
            const closeSlotX = document.getElementById("bmb-close-slot-modal-x");
            if (closeSlotX) closeSlotX.addEventListener("click", () => this.closeCustomSlotModal());
            const cancelSlotBtn = document.getElementById("bmb-cancel-slot-modal-btn");
            if (cancelSlotBtn) cancelSlotBtn.addEventListener("click", () => this.closeCustomSlotModal());
            const saveSlotBtn = document.getElementById("bmb-save-slot-modal-btn");
            if (saveSlotBtn) saveSlotBtn.addEventListener("click", () => this.saveCustomSlotModal());

            // Color picker & hex input sync for custom slot modal
            const slotColorPicker = document.getElementById("bmb-slot-color-input");
            const slotHexInput = document.getElementById("bmb-slot-hex-input");
            if (slotColorPicker && slotHexInput) {
                slotColorPicker.addEventListener("input", (e) => {
                    slotHexInput.value = e.target.value.toUpperCase();
                });
                slotHexInput.addEventListener("input", (e) => {
                    if (/^#[0-9a-fA-F]{6}$/.test(e.target.value)) {
                        slotColorPicker.value = e.target.value;
                    }
                });
            }

            // Custom stamp modal triggers
            const addStampBtn = document.getElementById("bmb-add-custom-stamp-btn");
            if (addStampBtn) addStampBtn.addEventListener("click", () => this.openCustomStampModal());
            const closeStampX = document.getElementById("bmb-close-stamp-modal-x");
            if (closeStampX) closeStampX.addEventListener("click", () => this.closeCustomStampModal());
            const cancelStampBtn = document.getElementById("bmb-cancel-stamp-modal-btn");
            if (cancelStampBtn) cancelStampBtn.addEventListener("click", () => this.closeCustomStampModal());
            const saveStampBtn = document.getElementById("bmb-save-custom-stamp-btn");
            if (saveStampBtn) saveStampBtn.addEventListener("click", () => this.saveCustomStampModal());

            // Emoji quick picks in custom stamp modal
            document.querySelectorAll(".bmb-emoji-pick-btn").forEach(btn => {
                btn.addEventListener("click", () => {
                    const iconInput = document.getElementById("bmb-custom-stamp-icon");
                    if (iconInput) iconInput.value = btn.dataset.emoji;
                });
            });

            // Modal backdrop clicks
            const slotModal = document.getElementById("bmb-custom-slot-modal");
            if (slotModal) {
                slotModal.addEventListener("click", (e) => {
                    if (e.target === slotModal) this.closeCustomSlotModal();
                });
            }
            const stampModal = document.getElementById("bmb-custom-stamp-modal");
            if (stampModal) {
                stampModal.addEventListener("click", (e) => {
                    if (e.target === stampModal) this.closeCustomStampModal();
                });
            }
            const inpaintModal = document.getElementById("bmb-inpaint-modal");
            if (inpaintModal) {
                inpaintModal.addEventListener("click", (e) => {
                    if (e.target === inpaintModal) this.closeInpaintModal();
                });
            }
            const closeInpaintX = document.getElementById("bmb-close-inpaint-modal-x");
            if (closeInpaintX) closeInpaintX.addEventListener("click", () => this.closeInpaintModal());
            const cancelInpaintBtn = document.getElementById("bmb-cancel-inpaint-modal-btn");
            if (cancelInpaintBtn) cancelInpaintBtn.addEventListener("click", () => this.closeInpaintModal());
            const executeInpaintBtn = document.getElementById("bmb-execute-inpaint-btn");
            if (executeInpaintBtn) executeInpaintBtn.addEventListener("click", () => this.executeInpaint());
            const enhanceInpaintBtn = document.getElementById("bmb-enhance-inpaint-prompt-btn");
            if (enhanceInpaintBtn) enhanceInpaintBtn.addEventListener("click", () => this.enhanceInpaintPrompt());
            document.querySelectorAll(".bmb-inpaint-chip").forEach(chip => {
                chip.addEventListener("click", () => {
                    const input = document.getElementById("bmb-inpaint-prompt-input");
                    if (!input) return;
                    const text = chip.dataset.chip || "";
                    const existing = input.value.trim();
                    input.value = existing ? `${existing} ${text}` : text;
                    input.focus();
                });
            });
            const undoInpaintBtn = document.getElementById("bmb-undo-inpaint-btn");
            if (undoInpaintBtn) undoInpaintBtn.addEventListener("click", () => this.undoInpaint());
            const redoInpaintBtn = document.getElementById("bmb-redo-inpaint-btn");
            if (redoInpaintBtn) redoInpaintBtn.addEventListener("click", () => this.redoInpaint());
            const inpaintToolBtn = document.getElementById("bmb-tool-inpaint");

            // Drawing tools
            document.querySelectorAll(".bmb-tool-btn").forEach(btn => {
                btn.addEventListener("click", () => {
                    if (btn.dataset.tool === "inpaint" && !this.renderedImageUrl) {
                        alert("Please render a battle map first before using localized inpainting.");
                        return;
                    }
                    document.querySelectorAll(".bmb-tool-btn").forEach(b => b.classList.remove("active"));
                    document.querySelectorAll(".bmb-stamp-btn").forEach(b => b.classList.remove("active"));
                    btn.classList.add("active");
                    this.activeTool = btn.dataset.tool;
                    this.activeStamp = null;

                    if (this.activeTool === "inpaint") {
                        this.setViewMode("art");
                    } else if (this.activeTool === "select_stamp" && this.viewMode === "art") {
                        this.setViewMode("blueprint");
                    }

                    // Auto-select impassable wall swatch when Wall Tool is activated
                    if (this.activeTool === "wall") {
                        const keys = Object.keys(this.palette);
                        const wallSlot = keys.find(k => this.palette[k] && this.palette[k].is_impassable)
                            || (this.palette.slot_3 ? "slot_3" : keys[keys.length - 1]);
                        if (wallSlot) {
                            this.selectPaletteSlot(wallSlot);
                        }
                    }

                    // Toggle visibility of elevation flip button and plateau fill button
                    const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
                    const fillPlateauBtn = document.getElementById("bmb-fill-plateau-btn");
                    if (flipCliffBtn) {
                        flipCliffBtn.style.display = (this.activeTool === "elevation") ? "inline-block" : "none";
                    }
                    if (fillPlateauBtn) {
                        fillPlateauBtn.style.display = (this.activeTool === "elevation") ? "inline-block" : "none";
                    }
                    this.updateToolHint();
                });
            });

            // Elevation Flip Cliff Drop Direction button
            const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
            if (flipCliffBtn) {
                flipCliffBtn.addEventListener("click", () => this.flipDropDirection());
            }

            // Plateau Fill button
            const fillPlateauBtn = document.getElementById("bmb-fill-plateau-btn");
            if (fillPlateauBtn) {
                fillPlateauBtn.addEventListener("click", () => this.activatePlateauFill());
            }

            // Cartographer Master Guide Modal listeners
            const openGuideBtn = document.getElementById("bmb-open-guide-btn");
            const guideModal = document.getElementById("bmb-cartographer-guide-modal");
            const closeGuideX = document.getElementById("bmb-close-guide-modal-x");
            const closeGuideBtn = document.getElementById("bmb-close-guide-modal-btn");
            if (openGuideBtn && guideModal) {
                openGuideBtn.addEventListener("click", () => guideModal.classList.add("active"));
            }
            const openBatchGuideBtn = document.getElementById("bmb-open-batch-guide-btn");
            if (openBatchGuideBtn && guideModal) {
                openBatchGuideBtn.addEventListener("click", () => {
                    guideModal.classList.add("active");
                    const sec = document.getElementById("bmb-guide-resolution-batch");
                    if (sec && typeof sec.scrollIntoView === "function") {
                        setTimeout(() => sec.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
                    }
                });
            }
            const resTierSelect = document.getElementById("bmb-resolution-tier");
            if (resTierSelect) {
                resTierSelect.addEventListener("change", (e) => {
                    this.resolutionTier = e.target.value || "auto";
                    this.updateRenderOptionsUI();
                    this.debounceDraftSave();
                });
            }
            const deliveryLiveBtn = document.getElementById("bmb-delivery-live-btn");
            const deliveryBatchBtn = document.getElementById("bmb-delivery-batch-btn");
            if (deliveryLiveBtn) {
                deliveryLiveBtn.addEventListener("click", () => {
                    this.deliveryMode = "live";
                    this.updateRenderOptionsUI();
                    this.debounceDraftSave();
                });
            }
            if (deliveryBatchBtn) {
                deliveryBatchBtn.addEventListener("click", () => {
                    this.deliveryMode = "batch";
                    this.updateRenderOptionsUI();
                    this.debounceDraftSave();
                });
            }
            const checkBatchBtn = document.getElementById("bmb-check-batch-btn");
            if (checkBatchBtn) {
                checkBatchBtn.addEventListener("click", () => this.pollBatchStatus(false));
            }
            const cancelBatchBtn = document.getElementById("bmb-cancel-batch-btn");
            if (cancelBatchBtn) {
                cancelBatchBtn.addEventListener("click", () => this.cancelBatchRender());
            }
            if (closeGuideX && guideModal) {
                closeGuideX.addEventListener("click", () => guideModal.classList.remove("active"));
            }
            if (closeGuideBtn && guideModal) {
                closeGuideBtn.addEventListener("click", () => guideModal.classList.remove("active"));
            }
            if (guideModal) {
                guideModal.addEventListener("click", (e) => {
                    if (e.target === guideModal) guideModal.classList.remove("active");
                });
            }

            // Stamp Selection, Edit & Deletion controls
            const editStampBtn = document.getElementById("bmb-edit-selected-stamp-btn");
            if (editStampBtn) {
                editStampBtn.addEventListener("click", () => this.openEditSelectedStampModal());
            }
            const delStampBtn = document.getElementById("bmb-delete-selected-stamp-btn");
            if (delStampBtn) {
                delStampBtn.addEventListener("click", () => this.deleteSelectedStamp());
            }
            const delAllTypeBtn = document.getElementById("bmb-delete-all-type-stamps-btn");
            if (delAllTypeBtn) {
                delAllTypeBtn.addEventListener("click", () => this.deleteAllSelectedTypeStamps());
            }
            const removePlacedModalBtn = document.getElementById("bmb-remove-placed-stamps-btn");
            if (removePlacedModalBtn) {
                removePlacedModalBtn.addEventListener("click", () => this.removePlacedStampsFromEditorModal());
            }

            // Global Keyboard Shortcuts (F = flip elevation, Delete = remove stamp, R = rotate)
            document.addEventListener("keydown", (e) => {
                if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT" || e.target.isContentEditable) return;
                if (document.querySelector("#bmb-custom-stamp-modal.active, #bmb-custom-slot-modal.active, #bmb-inpaint-modal.active")) return;
                if (e.key === "f" || e.key === "F") {
                    this.flipDropDirection();
                } else if (e.key === "Delete" || e.key === "Backspace") {
                    if (this.selectedStampIndex !== null) {
                        e.preventDefault();
                        this.deleteSelectedStamp();
                    }
                } else if (e.key === "r" || e.key === "R") {
                    if (this.selectedStampIndex !== null) {
                        e.preventDefault();
                        this.rotateSelectedStamp();
                    }
                }
            });

            // Grid Snapping Toggle button
            const gridSnapBtn = document.getElementById("bmb-grid-snap-btn");
            if (gridSnapBtn) {
                gridSnapBtn.addEventListener("click", () => {
                    this.gridSnap = !this.gridSnap;
                    gridSnapBtn.classList.toggle("active", this.gridSnap);
                    gridSnapBtn.textContent = this.gridSnap ? "⊞ Snap: On" : "⊞ Snap: Off";
                });
            }

            // 1-100 Continuous Brush Scaler
            const brushSlider = document.getElementById("bmb-brush-slider");
            const brushVal = document.getElementById("bmb-brush-val");
            if (brushSlider) {
                brushSlider.addEventListener("input", (e) => {
                    this.setBrushWidth(parseInt(e.target.value, 10));
                });
            }

            // Brush preset chips
            document.querySelectorAll(".bmb-chip-btn[data-width]").forEach(chip => {
                chip.addEventListener("click", () => {
                    const w = parseInt(chip.dataset.width, 10);
                    if (Number.isFinite(w)) this.setBrushWidth(w);
                });
            });

            // Anchor stamps are bound dynamically in renderStampButtons()

            // Stamp sizes
            document.querySelectorAll(".bmb-stamp-size-btn").forEach(btn => {
                btn.addEventListener("click", () => this.setStampSize(btn.dataset.size));
            });

            // Stamp Rotation button
            const rotBtn = document.getElementById("bmb-stamp-rot-btn");
            if (rotBtn) {
                rotBtn.addEventListener("click", () => this.cycleStampRotation());
            }

            // Live full-resolution master synthesis button reference (bound below)
            const renderLiveBtn = document.getElementById("bmb-render-live-btn");

            // Undo / Redo / Clear
            const undoBtn = document.getElementById("bmb-undo-btn");
            if (undoBtn) undoBtn.addEventListener("click", () => this.undo());

            const redoBtn = document.getElementById("bmb-redo-btn");
            if (redoBtn) redoBtn.addEventListener("click", () => this.redo());

            const clearBtn = document.getElementById("bmb-clear-btn");
            if (clearBtn) clearBtn.addEventListener("click", () => this.clearCanvas());

            // Grid overlay toggle
            const gridToggle = document.getElementById("bmb-toggle-grid");
            if (gridToggle) {
                gridToggle.addEventListener("change", (e) => {
                    if (this.gridCanvas) {
                        this.gridCanvas.style.display = e.target.checked ? "block" : "none";
                    }
                    const exportGridToggle = document.getElementById("bmb-export-grid-toggle");
                    if (exportGridToggle) {
                        exportGridToggle.checked = e.target.checked;
                    }
                });
            }

            // View Mode Buttons (Art 100%, Blueprint, Compare, Mask)
            const viewArtBtn = document.getElementById("bmb-view-art-btn");
            if (viewArtBtn) viewArtBtn.addEventListener("click", () => this.setViewMode("art"));
            const viewBpBtn = document.getElementById("bmb-view-blueprint-btn");
            if (viewBpBtn) viewBpBtn.addEventListener("click", () => this.setViewMode("blueprint"));
            const viewCmpBtn = document.getElementById("bmb-view-compare-btn");
            if (viewCmpBtn) viewCmpBtn.addEventListener("click", () => this.setViewMode("compare"));
            const viewMaskBtn = document.getElementById("bmb-view-mask-btn");
            if (viewMaskBtn) viewMaskBtn.addEventListener("click", () => this.setViewMode("mask"));

            // Opacity slider for Compare mode
            const opSlider = document.getElementById("bmb-opacity-slider");
            const opVal = document.getElementById("bmb-opacity-value");
            if (opSlider) {
                opSlider.addEventListener("input", (e) => {
                    const val = e.target.value;
                    if (opVal) opVal.textContent = `${val}%`;
                    if (this.drawingCanvas) {
                        this.drawingCanvas.style.opacity = (val / 100).toString();
                    }
                    if (this.stampCanvas) {
                        this.stampCanvas.style.opacity = (val / 100).toString();
                    }
                });
            }

            // Co-Pilot Drawer Controls
            const closeDrawerBtn = document.getElementById("bmb-close-drawer-btn");
            if (closeDrawerBtn) closeDrawerBtn.addEventListener("click", () => this.closeArtistChatDrawer());
            const drawerSendBtn = document.getElementById("bmb-chat-send-btn");
            if (drawerSendBtn) drawerSendBtn.addEventListener("click", () => this.handleDrawerChatSubmit());
            const drawerInput = document.getElementById("bmb-chat-input");
            if (drawerInput) {
                drawerInput.addEventListener("keydown", (e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        this.handleDrawerChatSubmit();
                    }
                });
                drawerInput.addEventListener("input", () => {
                    drawerInput.style.height = "auto";
                    drawerInput.style.height = `${drawerInput.scrollHeight}px`;
                });
            }
            document.querySelectorAll(".bmb-chip-btn[data-action]").forEach(chip => {
                chip.addEventListener("click", (e) => this.handleDrawerChipClick(e.currentTarget.dataset.action));
            });

            // Dynamic Hover Cursor tracking on canvas wrapper
            if (this.canvasWrapper) {
                this.canvasWrapper.addEventListener("mousemove", (e) => this.updateHoverCursor(e));
                this.canvasWrapper.addEventListener("mouseleave", () => {
                    if (this.brushCursor) this.brushCursor.style.display = "none";
                });
            }

            // Canvas mouse events (attached to drawing canvas)
            if (this.drawingCanvas) {
                this.drawingCanvas.addEventListener("mousedown", (e) => this.onMouseDown(e));
                this.drawingCanvas.addEventListener("mousemove", (e) => this.onMouseMove(e));
                this.drawingCanvas.addEventListener("mouseup", (e) => this.onMouseUp(e));
                this.drawingCanvas.addEventListener("mouseleave", (e) => this.onMouseUp(e));
            }

            // Viewport pan & zoom event listeners
            if (this.viewport) {
                this.viewport.addEventListener("wheel", (e) => this.onWheel(e), { passive: false });
                this.viewport.addEventListener("contextmenu", (e) => e.preventDefault());
            }

            // Window mouse listeners for smooth drag-panning across all panels
            window.addEventListener("mousemove", (e) => {
                if (this.isPanning) this.onPanMove(e);
            });
            window.addEventListener("mouseup", (e) => {
                if (this.isPanning && (e.button === 2 || e.buttons === 0)) {
                    this.endPan();
                }
            });

            // Floating viewport zoom controls
            const zoomInBtn = document.getElementById("bmb-zoom-in-btn");
            if (zoomInBtn) zoomInBtn.addEventListener("click", () => this.setZoom(this.zoomLevel * 1.2));
            const zoomOutBtn = document.getElementById("bmb-zoom-out-btn");
            if (zoomOutBtn) zoomOutBtn.addEventListener("click", () => this.setZoom(this.zoomLevel / 1.2));
            const zoomResetBtn = document.getElementById("bmb-zoom-reset-btn");
            if (zoomResetBtn) zoomResetBtn.addEventListener("click", () => this.resetView());
            const resetPanBtn = document.getElementById("bmb-reset-pan-btn");
            if (resetPanBtn) resetPanBtn.addEventListener("click", () => this.resetPan());

            // Window resize: re-fit canvas display
            window.addEventListener("resize", () => {
                if (this.modal && this.modal.classList.contains("active")) {
                    this.fitCanvasResolution(false);
                }
            });

            // Keyboard shortcuts
            window.addEventListener("keydown", (e) => {
                const lightboxModal = document.getElementById("bmb-candidate-lightbox-modal");
                const isLightboxOpen = lightboxModal && lightboxModal.classList.contains("active");

                if (isLightboxOpen) {
                    if (e.key === "Escape") {
                        e.preventDefault();
                        this.closeCandidateLightbox();
                        return;
                    } else if (e.key === "ArrowLeft") {
                        e.preventDefault();
                        this.prevLightboxCandidate();
                        return;
                    } else if (e.key === "ArrowRight") {
                        e.preventDefault();
                        this.nextLightboxCandidate();
                        return;
                    } else if (e.key === "Enter") {
                        e.preventDefault();
                        this.selectFromLightbox();
                        return;
                    }
                }

                if (!this.modal || this.modal.style.display === "none") return;
                if ((e.key === "r" || e.key === "R") && !e.ctrlKey && !e.metaKey) {
                    const tag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
                    if (tag !== "input" && tag !== "textarea") {
                        e.preventDefault();
                        this.cycleStampRotation();
                        return;
                    }
                }
                if ((e.ctrlKey || e.metaKey) && (e.key === "z" || e.key === "y")) {
                    const tag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
                    if (tag === "input" || tag === "textarea") return;
                    e.preventDefault();
                    if (e.key === "y" || e.shiftKey) this.redo();
                    else this.undo();
                }
            });

            // Primary synthesis button (routes to Live or Batch Queue by deliveryMode)
            if (renderLiveBtn) {
                renderLiveBtn.addEventListener("click", () => {
                    if (this.deliveryMode === "batch") {
                        this.submitBatchRender();
                    } else {
                        this.renderLiveCandidates();
                    }
                });
            }

            // Save map buttons
            const saveBtn = document.getElementById("bmb-save-map-btn");
            if (saveBtn) {
                saveBtn.addEventListener("click", () => this.saveMap());
            }
            const savePruneBtn = document.getElementById("bmb-save-prune-map-btn");
            if (savePruneBtn) {
                savePruneBtn.addEventListener("click", () => this.saveAndPruneMap());
            }

            // Export / Cloud Sync controls
            const downloadWebpBtn = document.getElementById("bmb-download-webp-btn");
            if (downloadWebpBtn) {
                downloadWebpBtn.addEventListener("click", () => this.downloadWebp());
            }
            const pushCloudBtn = document.getElementById("bmb-push-cloud-btn");
            if (pushCloudBtn) {
                pushCloudBtn.addEventListener("click", () => this.pushMapToCloud());
            }
            const copyCloudBtn = document.getElementById("bmb-copy-cloud-url-btn");
            if (copyCloudBtn) {
                copyCloudBtn.addEventListener("click", () => this.copyCloudUrl());
            }
            const revertCloudBtn = document.getElementById("bmb-revert-cloud-btn");
            if (revertCloudBtn) {
                revertCloudBtn.addEventListener("click", () => this.revertMapFromCloud());
            }
            const prepSelect = document.getElementById("bmb-link-prep-card-select");
            if (prepSelect) {
                prepSelect.addEventListener("change", (e) => {
                    this.currentPrepCardId = e.target.value || null;
                });
            }

            // New map button
            const newMapBtn = document.getElementById("bmb-new-map-btn");
            if (newMapBtn) {
                newMapBtn.addEventListener("click", () => this.promptNewMap());
            }

            // Delete map button
            const deleteMapBtn = document.getElementById("bmb-delete-map-btn");
            if (deleteMapBtn) {
                deleteMapBtn.addEventListener("click", () => this.deleteCurrentMap());
            }

            // Step-Back navigation (Edit Blueprint / Back to Sketch)
            const sidebarBackBtn = document.getElementById("bmb-sidebar-back-to-sketch-btn");
            if (sidebarBackBtn) {
                sidebarBackBtn.addEventListener("click", () => this.toggleBlueprintMode());
            }
            const floatingBackBtn = document.getElementById("bmb-floating-back-to-sketch-btn");
            if (floatingBackBtn) {
                floatingBackBtn.addEventListener("click", () => this.toggleBlueprintMode());
            }

            // Saved maps modal controls
            const myMapsBtn = document.getElementById("bmb-saved-maps-btn");
            if (myMapsBtn) myMapsBtn.addEventListener("click", () => this.openSavedMapsModal());

            const closeSavedMapsX = document.getElementById("bmb-close-saved-maps-x");
            if (closeSavedMapsX) closeSavedMapsX.addEventListener("click", () => this.closeSavedMapsModal());

            const closeSavedMapsBtn = document.getElementById("bmb-close-saved-maps-btn");
            if (closeSavedMapsBtn) closeSavedMapsBtn.addEventListener("click", () => this.closeSavedMapsModal());

            // Lightbox Modal Controls
            const lightboxCloseBtn = document.getElementById("bmb-lightbox-close-btn");
            if (lightboxCloseBtn) lightboxCloseBtn.addEventListener("click", () => this.closeCandidateLightbox());

            const lightboxSelectBtn = document.getElementById("bmb-lightbox-select-btn");
            if (lightboxSelectBtn) lightboxSelectBtn.addEventListener("click", () => this.selectFromLightbox());

            const lightboxPrevBtn = document.getElementById("bmb-lightbox-prev-btn");
            if (lightboxPrevBtn) lightboxPrevBtn.addEventListener("click", () => this.prevLightboxCandidate());

            const lightboxNextBtn = document.getElementById("bmb-lightbox-next-btn");
            if (lightboxNextBtn) lightboxNextBtn.addEventListener("click", () => this.nextLightboxCandidate());

            const lightboxModal = document.getElementById("bmb-candidate-lightbox-modal");
            if (lightboxModal) {
                lightboxModal.addEventListener("click", (e) => {
                    if (e.target === lightboxModal) this.closeCandidateLightbox();
                });
            }
        },

        setBrushWidth(w) {
            const numericW = Number(w);
            if (!Number.isFinite(numericW)) return;
            this.brushWidth = Math.max(1, Math.min(100, numericW));
            const slider = document.getElementById("bmb-brush-slider");
            const valDisplay = document.getElementById("bmb-brush-val");
            if (slider) slider.value = this.brushWidth;
            if (valDisplay) valDisplay.textContent = this.brushWidth;

            document.querySelectorAll(".bmb-chip-btn[data-width]").forEach(chip => {
                const cw = parseInt(chip.dataset.width, 10);
                chip.classList.toggle("active", cw === this.brushWidth);
            });
        },

        _hexToRgb(hex) {
            const clean = String(hex || "").trim().replace(/^#/, "");
            if (clean.length !== 6) return null;
            const r = parseInt(clean.slice(0, 2), 16);
            const g = parseInt(clean.slice(2, 4), 16);
            const b = parseInt(clean.slice(4, 6), 16);
            if ([r, g, b].some(Number.isNaN)) return null;
            return [r, g, b];
        },

        remapCanvasPaletteColors(oldPalette, newPalette) {
            if (!this.drawCtx || !this.drawingCanvas || this.drawingCanvas.width <= 0) return;
            if (!oldPalette || !newPalette) return;

            const remaps = [];
            const allKeys = new Set([...Object.keys(oldPalette), ...Object.keys(newPalette)]);
            for (const slotKey of allKeys) {
                const oldHex = oldPalette[slotKey] && oldPalette[slotKey].hex;
                const newHex = newPalette[slotKey] && newPalette[slotKey].hex;
                if (!oldHex || !newHex || oldHex.toUpperCase() === newHex.toUpperCase()) continue;
                const oldRgb = this._hexToRgb(oldHex);
                const newRgb = this._hexToRgb(newHex);
                if (oldRgb && newRgb) {
                    remaps.push({ oldRgb, newRgb });
                }
            }
            if (remaps.length === 0) return;

            const w = this.drawingCanvas.width;
            const h = this.drawingCanvas.height;
            const imgData = this.drawCtx.getImageData(0, 0, w, h);
            const data = imgData.data;

            for (let i = 0; i < data.length; i += 4) {
                if (data[i + 3] < 128) continue;
                const pr = data[i];
                const pg = data[i + 1];
                const pb = data[i + 2];
                let bestDist = 25;
                let bestRgb = null;
                for (let j = 0; j < remaps.length; j++) {
                    const { oldRgb, newRgb } = remaps[j];
                    const dist = Math.abs(pr - oldRgb[0]) + Math.abs(pg - oldRgb[1]) + Math.abs(pb - oldRgb[2]);
                    if (dist < bestDist) {
                        bestDist = dist;
                        bestRgb = newRgb;
                    }
                }
                if (bestRgb) {
                    data[i] = bestRgb[0];
                    data[i + 1] = bestRgb[1];
                    data[i + 2] = bestRgb[2];
                }
            }
            this.drawCtx.putImageData(imgData, 0, 0);
        },

        syncBiomePresetLockState() {
            const biomeSelect = document.getElementById("bmb-biome-preset-select");
            const unlockBtn = document.getElementById("bmb-unlock-biome-btn");
            const locked = this.hasCustomPalette();
            if (biomeSelect) {
                biomeSelect.disabled = locked;
                if (locked) {
                    biomeSelect.value = "";
                    biomeSelect.title = "Biome Presets are disabled while a custom palette is active so your custom swatches and stamps are not overwritten. Click '+ New Map' or '🔒 Locked (Reset)' to start from a preset.";
                } else {
                    biomeSelect.title = "Optional Step 1 starter preset (auto-configures palette, lighting, style, and starter prompt)";
                }
            }
            if (unlockBtn) {
                unlockBtn.style.display = locked ? "inline-flex" : "none";
            }
        },

        updateWorkflowStepper(flags = {}) {
            if (flags.paletteBuilt === true) this._hasBuiltPalette = true;
            if (flags.paletteBuilt === false) this._hasBuiltPalette = false;
            if (flags.editedPaletteOrStamps === true) this._hasEditedPaletteOrStamps = true;
            if (flags.editedPaletteOrStamps === false) this._hasEditedPaletteOrStamps = false;
            if (flags.copilotUsed === true) this._hasUsedCopilot = true;
            if (flags.copilotUsed === false) this._hasUsedCopilot = false;
            if (flags.polished === true) {
                this._hasPolished = true;
                this._needsPolish = false;
            }
            if (flags.polished === false) this._hasPolished = false;
            if (flags.needsPolish === true) this._needsPolish = true;

            const pills = [1, 2, 3, 4, 5, 6, 7].map(n => document.getElementById(`bmb-step-pill-${n}`));
            const [p1, p2, p3, p4, p5, p6, p7] = pills;
            if (!p1 || !p2 || !p3 || !p4 || !p5 || !p6 || !p7) {
                this.syncBiomePresetLockState();
                return;
            }

            const promptVal = document.getElementById("bmb-scene-prompt")?.value.trim() || "";
            const hasDrawOrStamps = Boolean((this.history && this.history.length > 0) || (this.stamps && this.stamps.length > 0) || (this.elevationData && this.elevationData.length > 0));
            const hasPlate = Boolean(this.renderedImageUrl);

            const step1Done = Boolean(promptVal);
            const step2Done = Boolean(this._hasBuiltPalette);
            const step3Done = Boolean(this._hasEditedPaletteOrStamps);
            const step4Done = hasDrawOrStamps;
            const step5Done = Boolean(this._hasPolished && !this._needsPolish);
            const step6Done = Boolean(this._hasUsedCopilot);
            const step7Done = hasPlate;

            pills.forEach(el => el.classList.remove("active", "completed", "needs-polish"));

            if (step1Done) {
                p1.classList.add("completed");
            } else {
                p1.classList.add("active");
            }

            if (step2Done) {
                p2.classList.add("completed");
            } else if (step1Done && !step7Done) {
                p2.classList.add("active");
            }

            if (step3Done) {
                p3.classList.add("completed");
            }

            if (step4Done) {
                p4.classList.add("completed");
            } else if (step2Done && !step5Done && !step7Done) {
                p4.classList.add("active");
            }

            if (this._needsPolish && this._hasPolished) {
                p5.classList.add("needs-polish");
            } else if (step5Done) {
                p5.classList.add("completed");
            }

            if (step6Done) {
                p6.classList.add("completed");
            }

            if (step7Done) {
                p7.classList.add("completed");
            } else if (step2Done || step4Done || step5Done || step6Done) {
                p7.classList.add("active");
            }

            this.syncBiomePresetLockState();
        },

        hasCustomPalette() {
            if (this._hasBuiltPalette) return true;
            if (Array.isArray(this.sceneStamps) && this.sceneStamps.length > 0) return true;
            const env = this.environmentType || "outdoor";
            const base = this.envPalettes[env] || this.envPalettes.outdoor;
            const curKeys = Object.keys(this.palette || {});
            const baseKeys = Object.keys(base || {});
            if (curKeys.length !== baseKeys.length) return true;
            for (const k of baseKeys) {
                const c = this.palette[k];
                const b = base[k];
                if (!c || !b) return true;
                if (String(c.hex || "").toUpperCase() !== String(b.hex || "").toUpperCase()) return true;
                if (String(c.name || "") !== String(b.name || "")) return true;
            }
            return false;
        },

        setEnvironmentType(env, options = {}) {
            const { forceReset = false } = options || {};
            const outdoorBtn = document.getElementById("bmb-env-outdoor-btn");
            const indoorBtn = document.getElementById("bmb-env-indoor-btn");

            if (!forceReset && this.environmentType === env) {
                if (outdoorBtn) outdoorBtn.classList.toggle("active", env === "outdoor");
                if (indoorBtn) indoorBtn.classList.toggle("active", env === "indoor");
                return;
            }

            if (!forceReset && this.hasCustomPalette()) {
                this.environmentType = env;
                if (outdoorBtn) outdoorBtn.classList.toggle("active", env === "outdoor");
                if (indoorBtn) indoorBtn.classList.toggle("active", env === "indoor");
                const replaceDefault = confirm(
                    `Switch to the generic ${env} default palette?\n\nClick OK to replace your custom palette with generic defaults, or Cancel to keep your custom palette and only switch the ${env} environment mode.`
                );
                if (!replaceDefault) {
                    this.debounceDraftSave();
                    this.updateWorkflowStepper();
                    return;
                }
            }

            const wasBlankCanvas = this.history.length === 0 && (!this.stamps || this.stamps.length === 0);
            if (!forceReset && this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                this.pushHistory();
            }

            const oldPalette = JSON.parse(JSON.stringify(this.palette || {}));
            this.environmentType = env;
            if (outdoorBtn) outdoorBtn.classList.toggle("active", env === "outdoor");
            if (indoorBtn) indoorBtn.classList.toggle("active", env === "indoor");
            this.palette = JSON.parse(JSON.stringify(this.envPalettes[env] || this.envPalettes.outdoor));
            if (forceReset) {
                this.sceneStamps = [];
                this.customStamps = [];
                this.renderStampButtons();
            }
            if (!this.palette[this.activeSlotKey]) {
                this.activeSlotKey = "slot_1";
            }
            this.renderPaletteSwatches();
            if (wasBlankCanvas) {
                this.fillBaseLayer();
            } else {
                this.remapCanvasPaletteColors(oldPalette, this.palette);
            }
            this.updateWorkflowStepper();
            if (!forceReset) {
                this.debounceDraftSave();
            }
        },

        setBiomePreset(presetKey) {
            if (!this.envPalettes[presetKey]) return;
            if (this.hasCustomPalette()) {
                if (!confirm("Replace your custom palette with the selected Biome Preset defaults?\n\nClick Cancel to keep your custom palette.")) {
                    const biomeSelect = document.getElementById("bmb-biome-preset-select");
                    if (biomeSelect) biomeSelect.value = "";
                    return;
                }
            }
            const wasBlankCanvas = this.history.length === 0 && (!this.stamps || this.stamps.length === 0);
            if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                this.pushHistory();
            }
            const oldPalette = JSON.parse(JSON.stringify(this.palette || {}));
            this.palette = JSON.parse(JSON.stringify(this.envPalettes[presetKey]));
            const isOutdoor = ["outdoor", "mountain_canyon", "swamp_ruins", "desert_oasis", "frozen_tundra"].includes(presetKey);
            if (isOutdoor) {
                this.environmentType = "outdoor";
                document.getElementById("bmb-env-outdoor-btn")?.classList.add("active");
                document.getElementById("bmb-env-indoor-btn")?.classList.remove("active");
            } else {
                this.environmentType = "indoor";
                document.getElementById("bmb-env-indoor-btn")?.classList.add("active");
                document.getElementById("bmb-env-outdoor-btn")?.classList.remove("active");
            }

            // Context-tailor default atmosphere and art style for specialized biomes
            if (presetKey === "dwarven_forge") {
                this.setAtmosphere("torchlit");
                this.setArtStyle("gritty_dark_fantasy");
            } else if (presetKey === "gothic_cloister") {
                this.setAtmosphere("playable_night");
                this.setArtStyle("grimdark_oil");
            } else if (presetKey === "sunken_crypt") {
                this.setAtmosphere("torchlit");
                this.setArtStyle("grimdark_oil");
            } else if (presetKey === "mountain_canyon") {
                this.setAtmosphere("golden_hour");
                this.setArtStyle("vibrant_fantasy");
            } else if (presetKey === "astral_void") {
                this.setAtmosphere("playable_night");
                this.setArtStyle("eldritch_surreal");
            } else if (presetKey === "swamp_ruins") {
                this.setAtmosphere("foggy_dawn");
                this.setArtStyle("inked_watercolor");
            } else if (presetKey === "desert_oasis") {
                this.setAtmosphere("daylight");
                this.setArtStyle("vibrant_fantasy");
            } else if (presetKey === "frozen_tundra") {
                this.setAtmosphere("daylight");
                this.setArtStyle("inked_watercolor");
            } else if (presetKey === "underdark_chasm") {
                this.setAtmosphere("playable_night");
                this.setArtStyle("gritty_dark_fantasy");
            } else if (presetKey === "outdoor") {
                this.setAtmosphere("daylight");
                this.setArtStyle("inked_watercolor");
            } else if (presetKey === "indoor") {
                this.setAtmosphere("daylight");
                this.setArtStyle("architectural_floorplan");
            }

            // Auto-populate starter prompt if input is blank or previously set to a default starter
            const promptEl = document.getElementById("bmb-scene-prompt");
            if (promptEl) {
                const curVal = promptEl.value.trim();
                const isPreviousStarter = Object.values(this.presetStarters || {}).includes(curVal);
                if (!curVal || isPreviousStarter) {
                    promptEl.value = (this.presetStarters && this.presetStarters[presetKey]) ? this.presetStarters[presetKey] : "";
                }
            }

            // Render 1-click suggestion chips
            this.renderSuggestionChips(presetKey);

            this.renderPaletteSwatches();
            const swatches = document.getElementById("bmb-palette-swatches");
            if (swatches) {
                swatches.classList.add("bmb-palette-pulsing");
                setTimeout(() => swatches.classList.remove("bmb-palette-pulsing"), 1200);
            }
            if (wasBlankCanvas) {
                this.fillBaseLayer();
            } else {
                this.remapCanvasPaletteColors(oldPalette, this.palette);
            }
            this.updateWorkflowStepper({ paletteBuilt: true });
            this.debounceDraftSave();
        },

        renderSuggestionChips(presetKey) {
            const container = document.getElementById("bmb-prompt-suggestion-chips");
            if (!container) return;
            container.innerHTML = "";
            const suggestions = (this.presetSuggestions && this.presetSuggestions[presetKey]) ? this.presetSuggestions[presetKey] : [];
            suggestions.forEach(text => {
                const chip = document.createElement("button");
                chip.type = "button";
                chip.className = "bmb-action-chip";
                chip.style.fontSize = "0.75rem";
                chip.style.padding = "3px 8px";
                chip.style.cursor = "pointer";
                chip.textContent = text;
                chip.title = `Click to append '${text}' to scene prompt`;
                chip.addEventListener("click", () => {
                    const input = document.getElementById("bmb-scene-prompt");
                    if (!input) return;
                    const cur = input.value.trim();
                    const clean = text.replace(/^\+\s*/, "");
                    if (cur) {
                        if (!cur.toLowerCase().includes(clean.toLowerCase())) {
                            input.value = `${cur}, ${clean}`;
                        }
                    } else {
                        input.value = clean;
                    }
                    chip.style.borderColor = "var(--accent-gold)";
                    chip.style.color = "var(--accent-gold)";
                    this.debounceDraftSave();
                });
                container.appendChild(chip);
            });
        },

        setAtmosphere(val) {
            this.atmosphere = val;
            const atmosSelect = document.getElementById("bmb-atmosphere-select");
            if (atmosSelect) atmosSelect.value = val;
        },

        setArtStyle(val) {
            this.artStyle = val;
            const styleSelect = document.getElementById("bmb-art-style-select");
            if (styleSelect) styleSelect.value = val;
        },

        cycleStampRotation() {
            if (this.selectedStampIndex !== null) {
                this.rotateSelectedStamp();
                return;
            }
            this.stampRotation = (this.stampRotation + 90) % 360;
            const rotBtn = document.getElementById("bmb-stamp-rot-btn");
            if (rotBtn) {
                const orientLabel = (this.stampRotation === 0 || this.stampRotation === 180) ? "East-West" : "North-South";
                rotBtn.textContent = `⟳ Rotate: ${this.stampRotation}° (${orientLabel})`;
            }
        },

        flipDropDirection() {
            this.cliffDropDirection = (this.cliffDropDirection === "down") ? "up" : "down";
            const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
            if (flipCliffBtn) {
                flipCliffBtn.textContent = this.cliffDropDirection === "down" ? "⇄ Drop: Down (F)" : "⇄ Drop: Up (F)";
            }
            if (this.elevationData && this.elevationData.length > 0) {
                for (let i = this.elevationData.length - 1; i >= 0; i--) {
                    if (this.elevationData[i].type === "cliff_ridge") {
                        this.elevationData[i].drop_direction = this.cliffDropDirection;
                        break;
                    }
                }
                this.redrawStamps();
            }
        },

        activatePlateauFill() {
            let plateauSlot = Object.keys(this.palette).find(k => this.palette[k] && this.palette[k].elevation_tier === "plateau_1");
            if (!plateauSlot) {
                const candidateKey = this.palette["slot_5"] ? "slot_5" : "slot_6";
                if (this.palette[candidateKey]) {
                    this.palette[candidateKey].elevation_tier = "plateau_1";
                    this.palette[candidateKey].name = (this.palette[candidateKey].name || "") + " (Plateau +15ft)";
                    plateauSlot = candidateKey;
                }
            }
            if (plateauSlot) {
                this.selectPaletteSlot(plateauSlot);
                document.querySelectorAll(".bmb-tool-btn").forEach(b => b.classList.remove("active"));
                const bucketBtn = document.getElementById("bmb-tool-bucket");
                if (bucketBtn) bucketBtn.classList.add("active");
                this.activeTool = "bucket";
                this.activeStamp = null;
                this.renderPaletteSwatches();
            }
        },

        deleteSelectedStamp() {
            if (this.selectedStampIndex === null) return;
            this.pushHistory();
            this.stamps.splice(this.selectedStampIndex, 1);
            this.selectedStampIndex = null;
            this.updateStampSelectionUI();
            this.redrawStamps();
            this.debounceDraftSave();
        },

        deleteAllPlacedStampsOfType(stampType) {
            const normType = String(stampType || "").trim().toLowerCase();
            if (!normType || !Array.isArray(this.stamps)) return 0;
            const prevCount = this.stamps.length;
            const remaining = this.stamps.filter(
                item => item && String(item.type || "").trim().toLowerCase() !== normType
            );
            const removed = prevCount - remaining.length;
            if (removed <= 0) return 0;

            if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                this.pushHistory();
            }
            this.stamps = remaining;
            if (this.selectedStampIndex !== null) {
                const curSel = this.stamps[this.selectedStampIndex];
                if (!curSel || String(curSel.type || "").trim().toLowerCase() === normType) {
                    this.selectedStampIndex = null;
                }
            }
            this.updateStampSelectionUI();
            this.redrawStamps();
            this.updateWorkflowStepper({ editedPaletteOrStamps: true });
            this.debounceDraftSave();
            return removed;
        },

        deleteAllSelectedTypeStamps() {
            if (this.selectedStampIndex === null || !this.stamps[this.selectedStampIndex]) return;
            const s = this.stamps[this.selectedStampIndex];
            this.deleteAllPlacedStampsOfType(s.type);
        },

        removePlacedStampsFromEditorModal() {
            const ctx = this._stampEditContext;
            if (!ctx) return;
            let targetType = ctx.stampType;
            if (ctx.mode === "placed" && typeof ctx.placedIndex === "number" && this.stamps[ctx.placedIndex]) {
                targetType = this.stamps[ctx.placedIndex].type;
            }
            if (targetType) {
                this.deleteAllPlacedStampsOfType(targetType);
            }
            this.closeCustomStampModal();
        },

        rotateSelectedStamp() {
            if (this.selectedStampIndex === null) return;
            const s = this.stamps[this.selectedStampIndex];
            if (s) {
                s.rotation = ((s.rotation || 0) + 90) % 360;
                this.updateStampSelectionUI();
                this.redrawStamps();
                this.debounceDraftSave();
            }
        },

        selectPlacedStamp(idx) {
            this.selectedStampIndex = idx;
            this.updateStampSelectionUI();
            this.redrawStamps();
        },

        deselectPlacedStamp() {
            if (this.selectedStampIndex !== null) {
                this.selectedStampIndex = null;
                this.updateStampSelectionUI();
                this.redrawStamps();
            }
        },

        selectStamp(arg) {
            if (typeof arg === "number") {
                this.selectPlacedStamp(arg);
            } else {
                this.selectStampType(arg);
            }
        },

        deselectStamp() {
            this.deselectPlacedStamp();
        },

        updateStampSelectionUI() {
            const bar = document.getElementById("bmb-stamp-selected-bar");
            const nameEl = document.getElementById("bmb-selected-stamp-name");
            const previewEl = document.getElementById("bmb-selected-stamp-directive-preview");
            const rotBtn = document.getElementById("bmb-stamp-rot-btn");
            const delAllBtn = document.getElementById("bmb-delete-all-type-stamps-btn");
            if (!bar) return;
            if (this.selectedStampIndex !== null && this.stamps[this.selectedStampIndex]) {
                const s = this.stamps[this.selectedStampIndex];
                bar.style.display = "flex";
                const sRot = s.rotation || 0;
                const sOrient = (sRot === 0 || sRot === 180) ? "East-West" : "North-South";
                if (nameEl) nameEl.textContent = `Selected: ${s.label || s.type} (${sRot}°)`;
                if (previewEl) {
                    const def = this.getStampDefinition(s.type);
                    const effDir = (s.directive && String(s.directive).trim()) || (def && def.directive) || "";
                    previewEl.textContent = effDir || "No custom AI directive yet — click ✎ Edit Text to customize.";
                    previewEl.title = effDir;
                }
                if (delAllBtn) {
                    const normType = String(s.type || "").trim().toLowerCase();
                    const sameCount = (this.stamps || []).filter(
                        item => item && String(item.type || "").trim().toLowerCase() === normType
                    ).length;
                    if (sameCount >= 2) {
                        delAllBtn.style.display = "inline-flex";
                        delAllBtn.textContent = `✕ All (${sameCount})`;
                    } else {
                        delAllBtn.style.display = "none";
                    }
                }
                if (rotBtn) rotBtn.textContent = `⟳ Rotate Selected: ${sRot}° (${sOrient})`;
            } else {
                bar.style.display = "none";
                if (previewEl) {
                    previewEl.textContent = "";
                    previewEl.title = "";
                }
                if (delAllBtn) {
                    delAllBtn.style.display = "none";
                }
                if (rotBtn) {
                    const orientLabel = (this.stampRotation === 0 || this.stampRotation === 180) ? "East-West" : "North-South";
                    rotBtn.textContent = `⟳ Rotate: ${this.stampRotation}° (${orientLabel})`;
                }
            }
            this.updateToolHint();
        },

        findStampAtCoords(x, y) {
            const cellW = this.drawingCanvas.width / this.gridWidth;
            const cellH = this.drawingCanvas.height / this.gridHeight;
            const cellX = Math.floor(x / cellW);
            const cellY = Math.floor(y / cellH);

            for (let i = this.stamps.length - 1; i >= 0; i--) {
                const s = this.stamps[i];
                const sc = s.col !== undefined ? s.col : s.x;
                const sr = s.row !== undefined ? s.row : s.y;
                const sz = s.size || 1;
                if (cellX >= sc && cellX < sc + sz && cellY >= sr && cellY < sr + sz) {
                    return i;
                }
            }
            return -1;
        },

        updateHoverCursor(e) {
            if (this.isPanning || !this.brushCursor || !this.canvasWrapper || !this.drawingCanvas) {
                if (this.brushCursor) this.brushCursor.style.display = "none";
                return;
            }
            const rect = this.canvasWrapper.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            if (mouseX < 0 || mouseX > rect.width || mouseY < 0 || mouseY > rect.height) {
                this.brushCursor.style.display = "none";
                return;
            }

            if (this.activeTool === "select_stamp") {
                this.brushCursor.style.display = "none";
                const snapBadge = document.getElementById("bmb-snap-badge");
                if (snapBadge) snapBadge.style.display = "none";
                const coords = this.getCanvasCoords(e);
                const overStamp = this.findStampAtCoords(coords.x, coords.y) !== -1;
                this.canvasWrapper.style.cursor = overStamp ? "pointer" : "default";
                return;
            }
            if (this.canvasWrapper.style.cursor && this.canvasWrapper.style.cursor !== "crosshair") {
                this.canvasWrapper.style.cursor = "";
            }

            this.brushCursor.style.display = "block";
            const localX = mouseX / this.zoomLevel;
            const localY = mouseY / this.zoomLevel;
            this.brushCursor.style.left = `${localX}px`;
            this.brushCursor.style.top = `${localY}px`;

            const displayScale = (rect.width / this.zoomLevel) / this.drawingCanvas.width;

            if (this.activeTool === "bucket") {
                this.brushCursor.classList.remove("stamp-cursor");
                this.brushCursor.textContent = "🪣";
                this.brushCursor.style.transform = "translate(-50%, -50%)";
                this.brushCursor.style.fontSize = "18px";
                this.brushCursor.style.display = "flex";
                this.brushCursor.style.alignItems = "center";
                this.brushCursor.style.justifyContent = "center";
                this.brushCursor.style.width = "24px";
                this.brushCursor.style.height = "24px";
                this.brushCursor.style.borderColor = "transparent";
            } else if (this.activeTool === "inpaint") {
                this.brushCursor.classList.remove("stamp-cursor");
                this.brushCursor.textContent = "✨";
                this.brushCursor.style.transform = "translate(-50%, -50%)";
                this.brushCursor.style.fontSize = "18px";
                this.brushCursor.style.display = "flex";
                this.brushCursor.style.alignItems = "center";
                this.brushCursor.style.justifyContent = "center";
                this.brushCursor.style.width = "28px";
                this.brushCursor.style.height = "28px";
                this.brushCursor.style.borderColor = "var(--accent-gold, #FFD700)";
            } else if (this.activeTool === "stamp" && this.activeStamp) {
                this.brushCursor.classList.add("stamp-cursor");
                const cellW = (this.drawingCanvas.width / this.gridWidth) * displayScale;
                const cellH = (this.drawingCanvas.height / this.gridHeight) * displayScale;
                const stampW = cellW * this.stampSize;
                const stampH = cellH * this.stampSize;
                this.brushCursor.style.width = `${stampW}px`;
                this.brushCursor.style.height = `${stampH}px`;
                this.brushCursor.style.transform = `translate(-50%, -50%) rotate(${this.stampRotation || 0}deg)`;

                const customDef = this.getStampDefinition(this.activeStamp);
                if (customDef && customDef.icon) {
                    this.brushCursor.textContent = customDef.icon;
                    this.brushCursor.style.fontSize = `${Math.max(12, Math.min(stampW, stampH) * 0.55)}px`;
                    this.brushCursor.style.display = "flex";
                    this.brushCursor.style.alignItems = "center";
                    this.brushCursor.style.justifyContent = "center";
                } else {
                    const defaultIcons = { door: "🚪", bridge: "🌉", stairs: "🪜", chest: "🏛️", light: "💡" };
                    this.brushCursor.textContent = defaultIcons[this.activeStamp] || "";
                    this.brushCursor.style.fontSize = `${Math.max(12, Math.min(stampW, stampH) * 0.55)}px`;
                    this.brushCursor.style.display = "flex";
                    this.brushCursor.style.alignItems = "center";
                    this.brushCursor.style.justifyContent = "center";
                }

                // Magnetic Snap check for Door / Bridge / Stairs
                const snapBadge = document.getElementById("bmb-snap-badge");
                if (snapBadge) {
                    let isSnapped = false;
                    if (["door", "stairs", "bridge"].includes(this.activeStamp) && this.drawCtx) {
                        const coords = this.getCanvasCoords(e);
                        const cellPx = Math.max(2, Math.floor(this.drawingCanvas.width / this.gridWidth));
                        const checkRadius = Math.floor(cellPx * 1.5);
                        const sampleX = Math.max(0, Math.min(this.drawingCanvas.width - 1, Math.floor(coords.x)));
                        const sampleY = Math.max(0, Math.min(this.drawingCanvas.height - 1, Math.floor(coords.y)));
                        try {
                            const imgData = this.drawCtx.getImageData(
                                Math.max(0, sampleX - checkRadius),
                                Math.max(0, sampleY - checkRadius),
                                Math.min(this.drawingCanvas.width - Math.max(0, sampleX - checkRadius), checkRadius * 2),
                                Math.min(this.drawingCanvas.height - Math.max(0, sampleY - checkRadius), checkRadius * 2)
                            );
                            const d = imgData.data;
                            for (let i = 0; i < d.length; i += 16) {
                                if (d[i] < 45 && d[i+1] < 45 && d[i+2] < 45 && d[i+3] > 128) {
                                    isSnapped = true;
                                    break;
                                }
                            }
                        } catch (_) {}
                    }
                    if (isSnapped) {
                        snapBadge.style.display = "block";
                        snapBadge.style.left = `${localX + 16}px`;
                        snapBadge.style.top = `${localY - 26}px`;
                    } else {
                        snapBadge.style.display = "none";
                    }
                }
            } else {
                const snapBadge = document.getElementById("bmb-snap-badge");
                if (snapBadge) snapBadge.style.display = "none";
                this.brushCursor.classList.remove("stamp-cursor");
                this.brushCursor.textContent = "";
                this.brushCursor.style.transform = "translate(-50%, -50%)";
                const curSize = Math.max(6, this.brushWidth * displayScale);
                this.brushCursor.style.width = `${curSize}px`;
                this.brushCursor.style.height = `${curSize}px`;
                this.brushCursor.style.borderColor = this.getActiveColor();
            }
        },

        getActiveCampaignId() {
            if (window.currentCampaignId) return window.currentCampaignId;
            if (window.currentCampaign && window.currentCampaign.id) return window.currentCampaign.id;
            const select = document.getElementById("campaign-select");
            if (select) {
                if (select.value) return select.value;
                if (select.options.length > 0 && select.options[0].value) {
                    select.value = select.options[0].value;
                    return select.value;
                }
            }
            return null;
        },

        open(mapId = null, options = {}) {
            this.campaignId = this.getActiveCampaignId();
            if (!this.campaignId) {
                alert("Please select or create an active campaign first.");
                return;
            }
            window.currentCampaignId = this.campaignId;

            if (!this.modal) {
                this.cacheDOM();
            }

            if (this.modal) {
                this.modal.classList.add("active");
                this.modal.style.display = "flex";
                requestAnimationFrame(() => {
                    this.fitCanvasResolution(true);
                });
                const presetPrepCardId = (options && options.prepCardId) ? options.prepCardId : null;
                if (presetPrepCardId) {
                    this.currentPrepCardId = presetPrepCardId;
                }
                this.customStamps = [];
                this.renderStampButtons();
                this.loadPrepCardOptions();
                this.updateSavedMapsCount();
                this.updateToolHint();

                if (options && options.newMap) {
                    this.createNewMap(presetPrepCardId);
                    return;
                }

                const lastMapKey = `bmb_last_map_${this.campaignId}`;
                const storedMapId = localStorage.getItem(lastMapKey);
                const targetId = mapId || storedMapId;

                if (targetId) {
                    this.loadMapById(targetId);
                } else {
                    const restored = this.restoreActiveDraft();
                    if (!restored) {
                        this.createNewMap(presetPrepCardId);
                    }
                }
            }
        },

        close() {
            this.stopBatchPolling();
            if (this.modal) {
                this.modal.classList.remove("active");
                this.modal.style.display = "none";
            }
        },

        promptNewMap() {
            const promptEl = document.getElementById("bmb-scene-prompt");
            const hasContent = Boolean(
                this.currentMapId ||
                (this.history && this.history.length > 0) ||
                (this.stamps && this.stamps.length > 0) ||
                (this.elevationData && this.elevationData.length > 0) ||
                this.renderedImageUrl ||
                (promptEl && promptEl.value.trim())
            );
            if (hasContent && !confirm("Start a brand new battle map? Unsaved blueprint changes on the current canvas will be cleared (saved maps stay in My Maps).")) {
                return;
            }
            this.createNewMap();
        },

        createNewMap(presetPrepCardId = null) {
            this.stopBatchPolling();
            this.currentMapId = null;
            this.batchJobId = null;
            this.batchStatus = "none";
            this.batchError = null;
            this.pendingBatchMeta = null;
            this.stamps = [];
            this.sceneStamps = [];
            this.customStamps = [];
            this.elevationData = [];
            this.history = [];
            this.redoStack = [];
            this.inpaintBox = null;
            this.isSelectingInpaint = false;
            this.inpaintHistoryCount = 0;
            this.inpaintRedoCount = 0;
            this.plateHistory = [];
            this.cloudImageUrl = null;
            this.currentPrepCardId = presetPrepCardId || null;
            this.renderedImageUrl = null;
            this.candidateImages = [];
            this.activeSlotKey = "slot_1";
            this.activeTool = "brush";
            this.activeStamp = null;
            this.stampRotation = 0;
            this.selectedStampIndex = null;

            const nameEl = document.getElementById("bmb-map-name");
            if (nameEl) nameEl.value = "New Battle Map";
            const promptEl = document.getElementById("bmb-scene-prompt");
            if (promptEl) promptEl.value = "";
            const readAloudEl = document.getElementById("bmb-read-aloud-input");
            if (readAloudEl) readAloudEl.value = "";
            const prepSelect = document.getElementById("bmb-link-prep-card-select");
            if (prepSelect) prepSelect.value = this.currentPrepCardId || "";
            const biomeSelect = document.getElementById("bmb-biome-preset-select");
            if (biomeSelect) biomeSelect.value = "";
            const opSlider = document.getElementById("bmb-opacity-slider");
            if (opSlider) opSlider.value = "0";
            const opVal = document.getElementById("bmb-opacity-value");
            if (opVal) opVal.textContent = "0%";

            document.getElementById("bmb-env-outdoor-btn")?.classList.add("active");
            document.getElementById("bmb-env-indoor-btn")?.classList.remove("active");
            this.setAtmosphere("daylight");
            this.setArtStyle("inked_watercolor");
            this.setEnvironmentType("outdoor", { forceReset: true });
            this.setGridDimensions(32, 32);

            document.querySelectorAll(".bmb-tool-btn").forEach(b => b.classList.toggle("active", b.dataset.tool === "brush"));
            document.querySelectorAll(".bmb-stamp-btn").forEach(b => b.classList.remove("active"));
            const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
            if (flipCliffBtn) flipCliffBtn.style.display = "none";
            const fillPlateauBtn = document.getElementById("bmb-fill-plateau-btn");
            if (fillPlateauBtn) fillPlateauBtn.style.display = "none";

            if (this.underlayImg) {
                this.underlayImg.src = "";
                this.underlayImg.style.display = "none";
            }

            const finalPanel = document.getElementById("bmb-final-panel");
            if (finalPanel) finalPanel.style.display = "none";

            this.clearCanvas();
            this.history = [];
            this.redoStack = [];
            if (this._draftSaveTimer) {
                clearTimeout(this._draftSaveTimer);
                this._draftSaveTimer = null;
            }
            if (this.campaignId) {
                localStorage.removeItem(`bmb_last_map_${this.campaignId}`);
                localStorage.removeItem(`bmb_active_draft_${this.campaignId}`);
            }

            this.setViewMode("blueprint");
            this.resetView();
            this.renderSuggestionChips("outdoor");
            this.updateStampSelectionUI();
            this.renderStampButtons();
            this.updateToolHint();
            this._hasBuiltPalette = false;
            this._hasEditedPaletteOrStamps = false;
            this._hasPolished = false;
            this._needsPolish = false;
            this._hasUsedCopilot = false;
            this.copilotHistory = [];
            const chatBox = document.getElementById("bmb-chat-messages");
            if (chatBox) chatBox.innerHTML = "";
            this.updateWorkflowStepper();
            this.updateInpaintHistoryUI();
            this.renderPlateHistoryUI();
            this.updateCloudSyncUI();
            this.updateRenderOptionsUI();
            this.updateBatchStatusUI();
        },

        setGridDimensions(w, h) {
            this.gridWidth = Math.max(10, Math.min(70, w));
            this.gridHeight = Math.max(10, Math.min(70, h));
            this.updateDimensionInputs();
            this.syncPresetActiveState();
            this.fitCanvasResolution();
            this.updateRenderOptionsUI();
            this.debounceDraftSave();
        },

        flipOrientation() {
            const oldW = this.gridWidth;
            const oldH = this.gridHeight;
            this.setGridDimensions(oldH, oldW);
        },

        applyCustomDimensions() {
            const wInput = document.getElementById("bmb-custom-w");
            const hInput = document.getElementById("bmb-custom-h");
            const rawW = parseInt(wInput ? wInput.value : 32, 10) || 32;
            const rawH = parseInt(hInput ? hInput.value : 32, 10) || 32;

            if (rawW > 70 || rawH > 70) {
                alert(`Battle map dimensions are capped at 70x70 max (requested ${rawW}x${rawH}). Dimensions have been set to 70.`);
            }

            const clampedW = Math.max(10, Math.min(70, rawW));
            const clampedH = Math.max(10, Math.min(70, rawH));

            if (wInput) wInput.value = clampedW;
            if (hInput) hInput.value = clampedH;

            this.setGridDimensions(clampedW, clampedH);
        },

        updateDimensionInputs() {
            const wInput = document.getElementById("bmb-custom-w");
            const hInput = document.getElementById("bmb-custom-h");
            if (wInput) wInput.value = this.gridWidth;
            if (hInput) hInput.value = this.gridHeight;
        },

        syncPresetActiveState() {
            let matched = false;
            document.querySelectorAll(".bmb-size-btn").forEach(b => {
                const bw = parseInt(b.dataset.w, 10);
                const bh = parseInt(b.dataset.h, 10);
                if (bw === this.gridWidth && bh === this.gridHeight) {
                    b.classList.add("active");
                    matched = true;
                } else {
                    b.classList.remove("active");
                }
            });

            const customGroup = document.querySelector(".bmb-custom-dim-group");
            if (customGroup) {
                if (!matched) {
                    customGroup.classList.add("active-custom");
                } else {
                    customGroup.classList.remove("active-custom");
                }
            }
        },

        fitCanvasResolution(resetView = true) {
            if (!this.drawingCanvas || !this.stampCanvas || !this.gridCanvas || !this.canvasWrapper) return;

            // Compute available viewport display dimensions dynamically
            const vp = this.viewport || document.getElementById("bmb-viewport");
            const vpRect = vp ? vp.getBoundingClientRect() : null;
            const availW = Math.max(260, (vpRect && vpRect.width > 100 ? vpRect.width : 700) - 40);
            const availH = Math.max(260, (vpRect && vpRect.height > 100 ? vpRect.height : 600) - 72);

            let displayW = availW;
            let displayH = Math.round(availW * (this.gridHeight / this.gridWidth));

            if (displayH > availH) {
                displayH = availH;
                displayW = Math.round(availH * (this.gridWidth / this.gridHeight));
            }

            this.canvasWrapper.style.width = `${displayW}px`;
            this.canvasWrapper.style.height = `${displayH}px`;

            if (resetView) {
                this.resetView();
            } else {
                this.applyCanvasTransform();
            }

            // High-DPI logical canvas resolution (scale up for large grids up to 1400px base)
            const maxCells = Math.max(this.gridWidth, this.gridHeight);
            const logicalBase = maxCells >= 50 ? 1400 : 1024;
            let logicalW = logicalBase;
            let logicalH = logicalBase;

            if (this.gridWidth >= this.gridHeight) {
                logicalH = Math.round(logicalBase * (this.gridHeight / this.gridWidth));
            } else {
                logicalW = Math.round(logicalBase * (this.gridWidth / this.gridHeight));
            }

            // Save drawing canvas contents before resize
            let tempImg = null;
            if (this.drawingCanvas.width > 0 && this.drawingCanvas.height > 0) {
                tempImg = this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
            }

            this.drawingCanvas.width = logicalW;
            this.drawingCanvas.height = logicalH;
            this.stampCanvas.width = logicalW;
            this.stampCanvas.height = logicalH;
            this.gridCanvas.width = logicalW;
            this.gridCanvas.height = logicalH;

            this.fillBaseLayer();
            if (tempImg) {
                this.drawCtx.putImageData(tempImg, 0, 0);
            }

            this.drawGrid();
            this.redrawStamps();
        },

        drawGrid() {
            if (!this.gridCtx) return;
            const ctx = this.gridCtx;
            const w = this.gridCanvas.width;
            const h = this.gridCanvas.height;

            ctx.clearRect(0, 0, w, h);

            const cellW = w / this.gridWidth;
            const cellH = h / this.gridHeight;

            // Semi-transparent tactical grid lines
            ctx.strokeStyle = "rgba(255, 255, 255, 0.18)";
            ctx.lineWidth = 1;

            for (let col = 0; col <= this.gridWidth; col++) {
                const x = col * cellW;
                ctx.beginPath();
                ctx.moveTo(x, 0);
                ctx.lineTo(x, h);
                ctx.stroke();
            }

            for (let row = 0; row <= this.gridHeight; row++) {
                const y = row * cellH;
                ctx.beginPath();
                ctx.moveTo(0, y);
                ctx.lineTo(w, y);
                ctx.stroke();
            }

            // Subtle outer border
            ctx.strokeStyle = "rgba(212, 175, 55, 0.4)";
            ctx.lineWidth = 2;
            ctx.strokeRect(0, 0, w, h);

            // Draw Inpaint Selection Bounding Box if active
            const activeBox = this.inpaintBox || (this.isSelectingInpaint && this.inpaintStartCell && this.inpaintCurrentCell ? {
                col: Math.min(this.inpaintStartCell.col, this.inpaintCurrentCell.col),
                row: Math.min(this.inpaintStartCell.row, this.inpaintCurrentCell.row),
                width: Math.abs(this.inpaintCurrentCell.col - this.inpaintStartCell.col) + 1,
                height: Math.abs(this.inpaintCurrentCell.row - this.inpaintStartCell.row) + 1
            } : null);

            if (activeBox) {
                const boxX = activeBox.col * cellW;
                const boxY = activeBox.row * cellH;
                const boxW = activeBox.width * cellW;
                const boxH = activeBox.height * cellH;

                ctx.save();
                ctx.fillStyle = "rgba(212, 175, 55, 0.22)";
                ctx.fillRect(boxX, boxY, boxW, boxH);

                ctx.strokeStyle = "rgba(255, 215, 0, 0.95)";
                ctx.lineWidth = 2.5;
                ctx.setLineDash([6, 4]);
                ctx.strokeRect(boxX, boxY, boxW, boxH);

                // Small badge in top-left
                ctx.setLineDash([]);
                ctx.fillStyle = "rgba(0, 0, 0, 0.75)";
                const badgeText = `✨ ${activeBox.width}x${activeBox.height} (${activeBox.width*5}x${activeBox.height*5}ft)`;
                ctx.fillRect(boxX, Math.max(0, boxY - 20), 125, 18);
                ctx.fillStyle = "#FFD700";
                ctx.font = "bold 11px sans-serif";
                ctx.fillText(badgeText, boxX + 5, Math.max(0, boxY - 20) + 13);
                ctx.restore();
            }

            // Subtle 5ft/10ft scale indicator in bottom-left corner
            const scaleBarX = 16;
            const scaleBarY = h - 18;
            const twoCellW = cellW * 2;
            ctx.save();
            ctx.fillStyle = "rgba(10, 10, 15, 0.75)";
            ctx.fillRect(scaleBarX - 4, scaleBarY - 14, twoCellW + 8, 20);
            ctx.strokeStyle = "rgba(212, 175, 55, 0.85)";
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(scaleBarX, scaleBarY);
            ctx.lineTo(scaleBarX + twoCellW, scaleBarY);
            ctx.moveTo(scaleBarX, scaleBarY - 4);
            ctx.lineTo(scaleBarX, scaleBarY + 4);
            ctx.moveTo(scaleBarX + cellW, scaleBarY - 3);
            ctx.lineTo(scaleBarX + cellW, scaleBarY + 3);
            ctx.moveTo(scaleBarX + twoCellW, scaleBarY - 4);
            ctx.lineTo(scaleBarX + twoCellW, scaleBarY + 4);
            ctx.stroke();

            ctx.font = "bold 9px monospace";
            ctx.fillStyle = "#d4af37";
            ctx.textAlign = "center";
            ctx.textBaseline = "bottom";
            ctx.fillText("0", scaleBarX, scaleBarY - 4);
            ctx.fillText("5ft", scaleBarX + cellW, scaleBarY - 4);
            ctx.fillText("10ft", scaleBarX + twoCellW, scaleBarY - 4);
            ctx.restore();
        },

        resetPaletteToDefault() {
            this.setEnvironmentType(this.environmentType || "outdoor", { forceReset: true });
        },

        renderPaletteSwatches() {
            const container = document.getElementById("bmb-palette-swatches");
            if (!container) return;

            container.innerHTML = "";
            Object.entries(this.palette).forEach(([key, slot]) => {
                const item = document.createElement("div");
                item.className = `bmb-swatch-item ${key === this.activeSlotKey ? 'active' : ''}`;
                item.dataset.slot = key;

                const isRemovable = key !== "slot_1";

                item.innerHTML = `
                    <label class="bmb-swatch-color-wrapper" title="Click color swatch to change color">
                        <div class="bmb-swatch-color" style="background-color: ${slot.hex};"></div>
                        <input type="color" class="bmb-swatch-color-picker" value="${slot.hex}" title="Pick new color">
                    </label>
                    <div class="bmb-swatch-info">
                        <div class="bmb-swatch-name">
                            ${slot.name}
                            ${slot.is_impassable ? `<span class="bmb-badge" style="background: rgba(180,40,40,0.5); font-size: 0.65rem; margin-left: 4px;" title="Impassable Barrier">🧱 Wall</span>` : ''}
                            ${slot.elevation_tier && slot.elevation_tier !== 'flat' ? `<span class="bmb-badge" style="background: rgba(180,140,20,0.5); font-size: 0.65rem; margin-left: 4px;" title="Elevation Tier">${slot.elevation_tier === 'plateau_1' ? '⛰️ +1' : slot.elevation_tier === 'peak_2' ? '⛰️ +2' : '🕳️ -1'}</span>` : ''}
                        </div>
                        <div class="bmb-swatch-slot">${key.toUpperCase()} (${slot.hex})</div>
                    </div>
                    <div class="bmb-swatch-actions">
                        <button type="button" class="bmb-swatch-edit-btn" title="Edit slot label & description">✏️</button>
                        ${isRemovable ? `<button type="button" class="bmb-swatch-delete-btn" title="Delete palette slot">&times;</button>` : ''}
                    </div>
                `;

                const infoEl = item.querySelector(".bmb-swatch-info");
                if (infoEl) {
                    infoEl.title = slot.desc || "";
                }

                // Live color picker listener
                const picker = item.querySelector(".bmb-swatch-color-picker");
                if (picker) {
                    picker.addEventListener("input", (e) => {
                        e.stopPropagation();
                        const newHex = e.target.value.toUpperCase();
                        slot.hex = newHex;
                        const colDiv = item.querySelector(".bmb-swatch-color");
                        if (colDiv) colDiv.style.backgroundColor = newHex;
                        const slotLabel = item.querySelector(".bmb-swatch-slot");
                        if (slotLabel) slotLabel.textContent = `${key.toUpperCase()} (${newHex})`;
                        this.updateWorkflowStepper({ editedPaletteOrStamps: true });
                        this.debounceDraftSave();
                    });
                }

                // Edit button listener
                const editBtn = item.querySelector(".bmb-swatch-edit-btn");
                if (editBtn) {
                    editBtn.addEventListener("click", (e) => {
                        e.stopPropagation();
                        this.openCustomSlotModal(key);
                    });
                }

                // Delete button listener for custom slots
                const deleteBtn = item.querySelector(".bmb-swatch-delete-btn");
                if (deleteBtn) {
                    deleteBtn.addEventListener("click", (e) => {
                        e.stopPropagation();
                        this.deleteCustomPaletteSlot(key);
                    });
                }

                // Row click selects active drawing slot and guarantees brush activation
                item.addEventListener("click", (e) => {
                    if (e.target.closest(".bmb-swatch-color-wrapper") || e.target.closest(".bmb-swatch-actions")) return;
                    document.querySelectorAll(".bmb-swatch-item").forEach(s => s.classList.remove("active"));
                    item.classList.add("active");
                    this.activeSlotKey = key;

                    // Immediately switch to brush drawing mode with this slot
                    this.activeTool = "brush";
                    this.activeStamp = null;
                    document.querySelectorAll(".bmb-tool-btn").forEach(b => b.classList.remove("active"));
                    document.querySelectorAll(".bmb-stamp-btn").forEach(b => b.classList.remove("active"));
                    const brushBtn = document.querySelector(".bmb-tool-btn[data-tool='brush']");
                    if (brushBtn) brushBtn.classList.add("active");
                    const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
                    if (flipCliffBtn) flipCliffBtn.style.display = "none";
                });

                container.appendChild(item);
            });
        },

        async derivePalette() {
            const promptInput = document.getElementById("bmb-scene-prompt");
            const scenePrompt = promptInput ? promptInput.value.trim() : "";
            if (!scenePrompt) {
                alert("Please enter a scene description first (e.g. 'Mountain peak gnoll village beside a bone-strewn Yeenoghu ritual site').");
                return;
            }

            const deriveBtn = document.getElementById("bmb-derive-palette-btn");
            if (deriveBtn) {
                deriveBtn.disabled = true;
                deriveBtn.textContent = "🎨 Building Palette & Stamps...";
            }

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/generate-palette`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        scene_prompt: scenePrompt,
                        art_style: this.artStyle,
                        environment_type: this.environmentType || "outdoor"
                    })
                });
                if (!res.ok) throw new Error("Failed to derive semantic palette & stamps");
                const data = await res.json();
                if (data.palette_tags) {
                    const wasBlankCanvas = (this.history.length === 0 && (!this.stamps || this.stamps.length === 0));
                    if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                        this.pushHistory();
                    }
                    const oldPalette = JSON.parse(JSON.stringify(this.palette || {}));
                    this.palette = data.palette_tags;
                    if (!this.palette[this.activeSlotKey]) {
                        this.activeSlotKey = "slot_1";
                    }
                    if (Array.isArray(data.scene_stamps)) {
                        this.sceneStamps = data.scene_stamps;
                    }
                    this.renderPaletteSwatches();
                    this.renderStampButtons();
                    if (wasBlankCanvas) {
                        this.fillBaseLayer();
                    } else {
                        this.remapCanvasPaletteColors(oldPalette, this.palette);
                    }
                    const swatches = document.getElementById("bmb-palette-swatches");
                    if (swatches) {
                        swatches.classList.add("bmb-palette-pulsing");
                        setTimeout(() => swatches.classList.remove("bmb-palette-pulsing"), 1200);
                    }
                    this.updateWorkflowStepper({ paletteBuilt: true });
                    this.debounceDraftSave();
                }
            } catch (err) {
                console.error("Error deriving palette:", err);
                alert(`Error deriving palette: ${err.message}`);
            } finally {
                if (deriveBtn) {
                    deriveBtn.disabled = false;
                    deriveBtn.textContent = "🎨 2. Build Palette & Stamps";
                }
            }
        },

        openCustomSlotModal(slotKey = null) {
            const modal = document.getElementById("bmb-custom-slot-modal");
            if (!modal) return;

            const title = document.getElementById("bmb-slot-modal-title");
            const keyInput = document.getElementById("bmb-slot-edit-key");
            const colorInput = document.getElementById("bmb-slot-color-input");
            const hexInput = document.getElementById("bmb-slot-hex-input");
            const nameInput = document.getElementById("bmb-slot-name-input");
            const descInput = document.getElementById("bmb-slot-desc-input");
            const elevInput = document.getElementById("bmb-slot-elevation-input");
            const impassableInput = document.getElementById("bmb-slot-impassable-input");

            if (slotKey && this.palette[slotKey]) {
                const slot = this.palette[slotKey];
                if (title) title.textContent = `Edit ${slotKey.toUpperCase()}`;
                if (keyInput) keyInput.value = slotKey;
                if (colorInput) colorInput.value = slot.hex;
                if (hexInput) hexInput.value = slot.hex;
                if (nameInput) nameInput.value = slot.name;
                if (descInput) descInput.value = slot.desc || "";
                if (elevInput) elevInput.value = slot.elevation_tier || "flat";
                if (impassableInput) impassableInput.checked = Boolean(slot.is_impassable);
            } else {
                const existingIndices = Object.keys(this.palette)
                    .map(k => parseInt(k.replace("slot_", ""), 10))
                    .filter(n => !isNaN(n));
                const nextIdx = existingIndices.length > 0 ? Math.max(...existingIndices) + 1 : 7;
                const newKey = `slot_${nextIdx}`;

                if (title) title.textContent = "Add Custom Palette Slot";
                if (keyInput) keyInput.value = newKey;
                const defaultHex = "#FF4500";
                if (colorInput) colorInput.value = defaultHex;
                if (hexInput) hexInput.value = defaultHex;
                if (nameInput) nameInput.value = "";
                if (descInput) descInput.value = "";
                if (elevInput) elevInput.value = "flat";
                if (impassableInput) impassableInput.checked = false;
            }

            modal.classList.add("active");
            modal.style.display = "flex";
        },

        closeCustomSlotModal() {
            const modal = document.getElementById("bmb-custom-slot-modal");
            if (modal) {
                modal.classList.remove("active");
                modal.style.display = "none";
            }
        },

        saveCustomSlotModal() {
            const keyInput = document.getElementById("bmb-slot-edit-key");
            const hexInput = document.getElementById("bmb-slot-hex-input");
            const nameInput = document.getElementById("bmb-slot-name-input");
            const descInput = document.getElementById("bmb-slot-desc-input");
            const elevInput = document.getElementById("bmb-slot-elevation-input");
            const impassableInput = document.getElementById("bmb-slot-impassable-input");

            const key = keyInput ? keyInput.value.trim() : "";
            if (!key) return;

            let hex = hexInput ? hexInput.value.trim().toUpperCase() : "#FF4500";
            if (!hex.startsWith("#")) hex = `#${hex}`;
            if (!/^#[0-9A-F]{6}$/i.test(hex)) hex = "#FF4500";

            const name = nameInput && nameInput.value.trim() ? nameInput.value.trim() : "Custom Material";
            const desc = descInput && descInput.value.trim() ? descInput.value.trim() : `${name} terrain material`;
            const elevationTier = elevInput ? elevInput.value : "flat";
            const isImpassable = impassableInput ? Boolean(impassableInput.checked) : false;

            this.palette[key] = {
                hex: hex,
                name: name,
                desc: desc,
                elevation_tier: elevationTier,
                is_impassable: isImpassable
            };

            this.activeSlotKey = key;
            this.activeTool = "brush";
            this.activeStamp = null;
            document.querySelectorAll(".bmb-tool-btn").forEach(b => b.classList.remove("active"));
            document.querySelectorAll(".bmb-stamp-btn").forEach(b => b.classList.remove("active"));
            const brushBtn = document.querySelector(".bmb-tool-btn[data-tool='brush']");
            if (brushBtn) brushBtn.classList.add("active");
            const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
            if (flipCliffBtn) flipCliffBtn.style.display = "none";

            this.renderPaletteSwatches();
            this.closeCustomSlotModal();
            this.updateWorkflowStepper({ editedPaletteOrStamps: true });
            this.debounceDraftSave();
        },

        deleteCustomPaletteSlot(slotKey) {
            if (!this.palette[slotKey]) return;
            delete this.palette[slotKey];
            if (this.activeSlotKey === slotKey) {
                this.activeSlotKey = Object.keys(this.palette)[0] || "slot_1";
            }
            this.renderPaletteSwatches();
            this.updateWorkflowStepper({ editedPaletteOrStamps: true });
            this.debounceDraftSave();
        },

        loadCustomStamps() {
            this.customStamps = [];
        },

        saveCustomStampsToStorage() {
            // Custom stamps are stored per map in layers_json.custom_stamps and drafts.
        },

        _reconstructLegacyCustomStamps(stampsList) {
            const seen = new Map();
            (stampsList || []).forEach(s => {
                if (!s) return;
                const rawType = String(s.type || "").trim();
                const normType = rawType.toLowerCase();
                if (!normType.startsWith("custom_") || seen.has(normType)) return;
                seen.set(normType, {
                    type: rawType,
                    label: s.label || rawType,
                    icon: s.icon || "⭐",
                    directive: s.directive || `A prominent tactical ${s.label || rawType} tabletop prop element.`
                });
            });
            return Array.from(seen.values());
        },

        setStampSize(size) {
            const parsed = Math.max(1, Math.min(3, parseInt(size, 10) || 1));
            this.stampSize = parsed;
            document.querySelectorAll(".bmb-stamp-size-btn").forEach(b => {
                b.classList.toggle("active", parseInt(b.dataset.size, 10) === parsed);
            });
        },

        getStampDefinition(stampType) {
            const normType = String(stampType || "").trim().toLowerCase();
            if (!normType) return null;
            return (this.sceneStamps || []).find(cs => cs && String(cs.type || "").trim().toLowerCase() === normType)
                || (this.customStamps || []).find(cs => cs && String(cs.type || "").trim().toLowerCase() === normType)
                || (this.coreStampDefaults && this.coreStampDefaults[normType])
                || null;
        },

        _removeToolbarStampDefinition(stampType, listProp) {
            const normType = String(stampType || "").trim().toLowerCase();
            if (!normType) return;
            const def = this.getStampDefinition(normType);
            const label = (def && def.label) || stampType;
            const placedMatches = (this.stamps || []).filter(
                s => s && String(s.type || "").trim().toLowerCase() === normType
            );
            if (placedMatches.length > 0) {
                const ok = confirm(
                    `Remove '${label}' from the toolbar AND delete its ${placedMatches.length} placed instance${placedMatches.length === 1 ? "" : "s"} from the map canvas?`
                );
                if (!ok) return;
            }

            if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                this.pushHistory();
            }
            if (Array.isArray(this[listProp])) {
                this[listProp] = this[listProp].filter(
                    s => s && String(s.type || "").trim().toLowerCase() !== normType
                );
            }
            if (placedMatches.length > 0) {
                this.stamps = (this.stamps || []).filter(
                    s => s && String(s.type || "").trim().toLowerCase() !== normType
                );
                if (this.selectedStampIndex !== null) {
                    const curSel = this.stamps[this.selectedStampIndex];
                    if (!curSel || String(curSel.type || "").trim().toLowerCase() === normType) {
                        this.selectedStampIndex = null;
                    }
                }
                this.updateStampSelectionUI();
                this.redrawStamps();
            }

            if (String(this.activeStamp || "").trim().toLowerCase() === normType) {
                this.activeStamp = "door";
                this.selectStamp("door");
            }
            this.renderStampButtons();
            this.updateWorkflowStepper({ editedPaletteOrStamps: true });
            this.debounceDraftSave();
        },

        deleteSceneStamp(stampType) {
            this._removeToolbarStampDefinition(stampType, "sceneStamps");
        },

        _createStampButtonWrapper(s, { isSceneStamp = false, allowDelete = true, onEdit = null, onDelete = null } = {}) {
            const wrap = document.createElement("div");
            wrap.className = "bmb-custom-stamp-wrapper";

            const btn = document.createElement("button");
            btn.type = "button";
            const activeCls = this.activeTool === "stamp" && this.activeStamp === s.type ? "active" : "";
            const sceneCls = isSceneStamp ? "is-scene-stamp" : "";
            btn.className = `bmb-stamp-btn ${sceneCls} ${activeCls}`.trim();
            btn.dataset.stamp = s.type;
            btn.title = s.directive || s.title || s.label;
            btn.textContent = `${s.icon || "⭐"} ${s.label}`;

            btn.addEventListener("click", () => {
                this.selectStamp(s.type);
                if (this.activeStamp === s.type && s.default_size) {
                    this.setStampSize(s.default_size);
                }
            });

            wrap.appendChild(btn);

            if (typeof onEdit === "function") {
                const editBtn = document.createElement("button");
                editBtn.type = "button";
                editBtn.className = "bmb-stamp-edit-badge";
                editBtn.textContent = "✎";
                editBtn.title = `Edit ${s.label} text & AI directive`;
                editBtn.setAttribute("aria-label", `Edit ${s.label} text`);
                editBtn.addEventListener("click", (e) => {
                    e.stopPropagation();
                    onEdit(s.type);
                });
                wrap.appendChild(editBtn);
            }

            if (allowDelete && typeof onDelete === "function") {
                const del = document.createElement("span");
                del.className = "bmb-stamp-delete-badge";
                del.innerHTML = "&times;";
                del.title = `Remove ${s.label} stamp`;
                del.addEventListener("click", (e) => {
                    e.stopPropagation();
                    onDelete(s.type);
                });
                wrap.appendChild(del);
            }

            return wrap;
        },

        renderStampButtons() {
            const container = document.getElementById("bmb-stamp-buttons");
            if (!container) return;

            container.innerHTML = "";
            const coreTypes = new Set(["door", "bridge", "stairs", "chest", "light"]);
            const nonCoreSceneStamps = (this.sceneStamps || []).filter(
                s => s && !coreTypes.has(String(s.type || "").trim().toLowerCase())
            );
            const hasSceneStamps = nonCoreSceneStamps.length > 0;

            const baseCoreOrder = hasSceneStamps
                ? ["door", "light", "stairs", "bridge"]
                : ["door", "bridge", "stairs", "chest", "light"];

            if (hasSceneStamps) {
                const coreHeader = document.createElement("div");
                coreHeader.className = "bmb-stamp-section-label";
                coreHeader.textContent = "Core Utilities";
                container.appendChild(coreHeader);
            }

            baseCoreOrder.forEach(typeKey => {
                const baseDef = (this.coreStampDefaults && this.coreStampDefaults[typeKey]) || {
                    type: typeKey,
                    label: typeKey,
                    icon: "⭐",
                    directive: ""
                };
                const override = (this.sceneStamps || []).find(
                    s => s && String(s.type || "").trim().toLowerCase() === typeKey
                );
                const mergedCore = override
                    ? {
                        ...baseDef,
                        ...override,
                        label: override.label || baseDef.label,
                        icon: override.icon || baseDef.icon,
                        directive: override.directive || baseDef.directive
                    }
                    : baseDef;

                container.appendChild(
                    this._createStampButtonWrapper(mergedCore, {
                        isSceneStamp: false,
                        allowDelete: false,
                        onEdit: (t) => this.openStampEditorModal({ mode: "core", stampType: t })
                    })
                );
            });

            if (hasSceneStamps) {
                const sceneHeader = document.createElement("div");
                sceneHeader.className = "bmb-stamp-section-label";
                sceneHeader.textContent = "Scene Stamps (AI)";
                container.appendChild(sceneHeader);

                nonCoreSceneStamps.forEach(s => {
                    container.appendChild(
                        this._createStampButtonWrapper(s, {
                            isSceneStamp: true,
                            allowDelete: true,
                            onEdit: (t) => this.openStampEditorModal({ mode: "scene", stampType: t }),
                            onDelete: (t) => this.deleteSceneStamp(t)
                        })
                    );
                });
            }

            if (this.customStamps && this.customStamps.length > 0) {
                if (hasSceneStamps) {
                    const customHeader = document.createElement("div");
                    customHeader.className = "bmb-stamp-section-label";
                    customHeader.textContent = "Custom Stamps";
                    container.appendChild(customHeader);
                }
                this.customStamps.forEach(s => {
                    container.appendChild(
                        this._createStampButtonWrapper(s, {
                            isSceneStamp: false,
                            allowDelete: true,
                            onEdit: (t) => this.openStampEditorModal({ mode: "custom", stampType: t }),
                            onDelete: (t) => this.deleteCustomStamp(t)
                        })
                    );
                });
            }
        },

        updateToolHint() {
            const hintEl = document.getElementById("bmb-hint-text");
            if (!hintEl) return;
            switch (this.activeTool) {
                case "brush":
                    hintEl.innerHTML = "🖌️ <strong>Brush:</strong> Click &amp; drag to paint terrain. Black contours automatically separate distinct zones.";
                    break;
                case "line":
                    hintEl.innerHTML = "📏 <strong>Line:</strong> Click &amp; drag to draw straight stone walls, narrow bridges, or beam walkways.";
                    break;
                case "rect":
                    hintEl.innerHTML = "⬛ <strong>Rect:</strong> Click &amp; drag to draw rectangular rooms, plazas, or buildings.";
                    break;
                case "circle":
                    hintEl.innerHTML = "⭕ <strong>Circle:</strong> Click &amp; drag from center outward. Hold <kbd>Shift</kbd> for symmetric circular arenas &amp; rotunda chambers.";
                    break;
                case "bucket":
                    hintEl.innerHTML = "🪣 <strong>Bucket:</strong> Click any region to flood-fill the entire contiguous area with the active terrain swatch.";
                    break;
                case "wall":
                    hintEl.innerHTML = "🧱 <strong>Wall:</strong> Draws impassable fortified masonry barriers that block monster movement.";
                    break;
                case "elevation":
                    hintEl.innerHTML = "⛰️ <strong>Cliff Ridge:</strong> Draws vertical rock strata. Press <kbd>F</kbd> to flip downhill drop; click <em>Plateau</em> to tag high ground.";
                    break;
                case "eraser":
                    hintEl.innerHTML = "🧹 <strong>Eraser:</strong> Click &amp; drag to paint over mistakes with the active base ground swatch.";
                    break;
                case "stamp":
                    if (this.selectedStampIndex !== null) {
                        hintEl.innerHTML = "📍 <strong>Selected Prop:</strong> Drag to reposition. Press <kbd>R</kbd> to rotate 90°, <kbd>Delete</kbd> to remove.";
                    } else if (this.activeStamp) {
                        hintEl.innerHTML = `📍 <strong>Place Prop:</strong> Click on canvas to drop ${this.activeStamp}. Click button again to toggle off.`;
                    } else {
                        hintEl.innerHTML = "📍 <strong>Props &amp; Stamps:</strong> Select a prop from the toolbar to drop doors, stairs, lights, or traps.";
                    }
                    break;
                case "inpaint":
                    hintEl.innerHTML = "✨ <strong>Inpaint:</strong> Box-select any 2x2+ grid area on the rendered map plate to re-generate it with focused instructions.";
                    break;
                case "select_stamp":
                    hintEl.innerHTML = "👆 <strong>Select / Edit Stamps:</strong> Click any placed stamp (even deleted toolbar types) to drag, edit text (✎), rotate (<kbd>R</kbd>), or remove (<kbd>Del</kbd>). Clicking empty canvas never drops a new stamp.";
                    break;
                default:
                    hintEl.innerHTML = "💡 Select a drawing tool or terrain swatch to begin drafting your battle map.";
                    break;
            }
        },

        selectStampType(stampType) {
            if (this.activeStamp === stampType && this.activeTool === "stamp") {
                // Toggle off stamp mode back to brush
                document.querySelectorAll(".bmb-stamp-btn").forEach(b => b.classList.remove("active"));
                this.activeStamp = null;
                this.activeTool = "brush";
                const brushBtn = document.querySelector(".bmb-tool-btn[data-tool='brush']");
                if (brushBtn) brushBtn.classList.add("active");
                this.updateToolHint();
                return;
            }

            document.querySelectorAll(".bmb-stamp-btn").forEach(b => b.classList.remove("active"));
            document.querySelectorAll(".bmb-tool-btn").forEach(b => b.classList.remove("active"));

            const activeBtn = document.querySelector(`.bmb-stamp-btn[data-stamp='${stampType}']`);
            if (activeBtn) activeBtn.classList.add("active");

            this.activeStamp = stampType;
            this.activeTool = "stamp";

            const flipCliffBtn = document.getElementById("bmb-flip-elevation-btn");
            if (flipCliffBtn) flipCliffBtn.style.display = "none";
            const fillPlateauBtn = document.getElementById("bmb-fill-plateau-btn");
            if (fillPlateauBtn) fillPlateauBtn.style.display = "none";

            this.updateToolHint();
        },

        openCustomStampModal() {
            this.openStampEditorModal({ mode: "create" });
        },

        openEditSelectedStampModal() {
            if (this.selectedStampIndex === null || !this.stamps[this.selectedStampIndex]) return;
            this.openStampEditorModal({ mode: "placed", placedIndex: this.selectedStampIndex });
        },

        openStampEditorModal(ctx) {
            const modal = document.getElementById("bmb-custom-stamp-modal");
            if (!modal) return;

            const safeCtx = ctx && ctx.mode ? ctx : { mode: "create" };
            const titleEl = document.getElementById("bmb-custom-stamp-modal-title");
            const saveBtn = document.getElementById("bmb-save-custom-stamp-btn");
            const nameInput = document.getElementById("bmb-custom-stamp-name");
            const iconInput = document.getElementById("bmb-custom-stamp-icon");
            const dirInput = document.getElementById("bmb-custom-stamp-directive");
            const syncRow = document.getElementById("bmb-custom-stamp-sync-row");
            const syncCheckbox = document.getElementById("bmb-custom-stamp-sync-placed");
            const syncLabel = document.getElementById("bmb-custom-stamp-sync-label");
            const removePlacedBtn = document.getElementById("bmb-remove-placed-stamps-btn");

            if (safeCtx.mode === "placed") {
                const s = (typeof safeCtx.placedIndex === "number") ? this.stamps[safeCtx.placedIndex] : null;
                if (!s) return;
                const normType = String(s.type || "").trim().toLowerCase();
                const def = this.getStampDefinition(normType);
                const labelVal = s.label || (def && def.label) || s.type;
                const iconVal = s.icon || (def && def.icon) || "⭐";
                const dirVal = (s.directive && String(s.directive).trim()) || (def && def.directive) || "";
                const sameTypeCount = (this.stamps || []).filter(
                    item => item && String(item.type || "").trim().toLowerCase() === normType
                ).length;
                const otherCount = Math.max(0, sameTypeCount - 1);

                if (titleEl) titleEl.textContent = `Edit Placed Stamp: ${labelVal}`;
                if (saveBtn) saveBtn.textContent = "Save Stamp";
                if (nameInput) nameInput.value = labelVal;
                if (iconInput) iconInput.value = iconVal;
                if (dirInput) dirInput.value = dirVal;
                if (removePlacedBtn) {
                    removePlacedBtn.style.display = "inline-flex";
                    removePlacedBtn.textContent = sameTypeCount > 1
                        ? `🗑️ Remove All ${sameTypeCount} Placed`
                        : "🗑️ Remove Placed";
                }
                if (syncRow && syncCheckbox && syncLabel) {
                    syncRow.style.display = "block";
                    if (otherCount === 0) {
                        syncCheckbox.checked = true;
                        syncLabel.textContent = "Also update toolbar stamp definition for future placements";
                    } else {
                        syncCheckbox.checked = false;
                        syncLabel.textContent = `Also update toolbar definition & ${otherCount} other '${labelVal}' stamp${otherCount === 1 ? "" : "s"} on canvas`;
                    }
                }
            } else if (safeCtx.mode === "core" || safeCtx.mode === "scene" || safeCtx.mode === "custom") {
                const normType = String(safeCtx.stampType || "").trim().toLowerCase();
                const def = this.getStampDefinition(normType);
                if (!def) return;
                const labelVal = def.label || normType;
                const placedCount = (this.stamps || []).filter(
                    item => String(item.type || "").trim().toLowerCase() === normType
                ).length;

                if (titleEl) titleEl.textContent = `Edit Stamp: ${labelVal}`;
                if (saveBtn) saveBtn.textContent = "Save Stamp";
                if (nameInput) nameInput.value = labelVal;
                if (iconInput) iconInput.value = def.icon || "⭐";
                if (dirInput) dirInput.value = def.directive || "";
                if (removePlacedBtn) {
                    if (placedCount > 0) {
                        removePlacedBtn.style.display = "inline-flex";
                        removePlacedBtn.textContent = `🗑️ Remove ${placedCount} Placed`;
                    } else {
                        removePlacedBtn.style.display = "none";
                    }
                }
                if (syncRow && syncCheckbox && syncLabel) {
                    if (placedCount > 0) {
                        syncRow.style.display = "block";
                        syncCheckbox.checked = true;
                        syncLabel.textContent = `Also update ${placedCount} placed '${labelVal}' stamp${placedCount === 1 ? "" : "s"} on canvas`;
                    } else {
                        syncRow.style.display = "none";
                    }
                }
            } else {
                if (titleEl) titleEl.textContent = "Create Custom Tactical Stamp";
                if (saveBtn) saveBtn.textContent = "Add Stamp";
                if (nameInput) nameInput.value = "";
                if (iconInput) iconInput.value = "👑";
                if (dirInput) dirInput.value = "";
                if (syncRow) syncRow.style.display = "none";
                if (removePlacedBtn) removePlacedBtn.style.display = "none";
            }

            this._stampEditContext = safeCtx;
            modal.classList.add("active");
            modal.style.display = "flex";
        },

        closeCustomStampModal() {
            const modal = document.getElementById("bmb-custom-stamp-modal");
            this._stampEditContext = null;
            if (modal) {
                modal.classList.remove("active");
                modal.style.display = "none";
            }
        },

        _upsertSceneStampDef(stampType, label, icon, directive) {
            const normType = String(stampType || "").trim().toLowerCase();
            if (!normType) return;
            if (!Array.isArray(this.sceneStamps)) {
                this.sceneStamps = [];
            }
            const existingIdx = this.sceneStamps.findIndex(
                ss => ss && String(ss.type || "").trim().toLowerCase() === normType
            );
            if (existingIdx >= 0) {
                const prev = this.sceneStamps[existingIdx] || {};
                this.sceneStamps[existingIdx] = {
                    ...prev,
                    type: prev.type || normType,
                    label: label,
                    icon: icon,
                    directive: directive
                };
            } else {
                this.sceneStamps.push({
                    type: normType,
                    label: label,
                    icon: icon,
                    directive: directive
                });
            }
        },

        saveCustomStampModal() {
            const ctx = this._stampEditContext || { mode: "create" };
            const nameInput = document.getElementById("bmb-custom-stamp-name");
            const iconInput = document.getElementById("bmb-custom-stamp-icon");
            const dirInput = document.getElementById("bmb-custom-stamp-directive");
            const syncCheckbox = document.getElementById("bmb-custom-stamp-sync-placed");

            const label = nameInput ? nameInput.value.trim() : "";
            if (!label) {
                alert("Please provide a name for the stamp.");
                return;
            }

            const icon = iconInput && iconInput.value.trim() ? iconInput.value.trim() : "⭐";
            const rawDir = dirInput ? dirInput.value.trim() : "";
            const syncAll = syncCheckbox ? Boolean(syncCheckbox.checked) : false;

            const safePushCanvasHistory = () => {
                if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                    this.pushHistory();
                }
            };

            if (ctx.mode === "create") {
                const directive = rawDir || `A prominent tactical ${label} tabletop prop element.`;
                const baseType = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "custom";
                let type = `custom_${baseType}`;
                let counter = 1;
                while (this.customStamps.some(s => s.type === type)) {
                    type = `custom_${baseType}_${counter++}`;
                }

                safePushCanvasHistory();
                this.customStamps.push({
                    type: type,
                    label: label,
                    icon: icon,
                    directive: directive
                });

                this.saveCustomStampsToStorage();
                this.renderStampButtons();
                this.selectStamp(type);
                this.closeCustomStampModal();
                this.updateWorkflowStepper({ editedPaletteOrStamps: true });
                this.debounceDraftSave();
                return;
            }

            if (ctx.mode === "placed") {
                if (typeof ctx.placedIndex !== "number" || !this.stamps[ctx.placedIndex]) {
                    this.closeCustomStampModal();
                    return;
                }
                const target = this.stamps[ctx.placedIndex];
                const normType = String(target.type || "").trim().toLowerCase();
                const fallbackDir = (this.coreStampDefaults && this.coreStampDefaults[normType] && this.coreStampDefaults[normType].directive)
                    || `A prominent tactical ${label} tabletop prop element.`;
                const directive = rawDir || fallbackDir;

                safePushCanvasHistory();
                target.label = label;
                target.icon = icon;
                target.directive = directive;

                if (syncAll) {
                    for (const item of this.stamps) {
                        if (item && String(item.type || "").trim().toLowerCase() === normType) {
                            item.label = label;
                            item.icon = icon;
                            item.directive = directive;
                        }
                    }
                    const customIdx = (this.customStamps || []).findIndex(
                        cs => cs && String(cs.type || "").trim().toLowerCase() === normType
                    );
                    if (customIdx >= 0) {
                        this.customStamps[customIdx] = {
                            ...this.customStamps[customIdx],
                            label: label,
                            icon: icon,
                            directive: directive
                        };
                        this.saveCustomStampsToStorage();
                    } else if (normType.startsWith("custom_")) {
                        this.customStamps.push({
                            type: target.type || normType,
                            label: label,
                            icon: icon,
                            directive: directive
                        });
                        this.saveCustomStampsToStorage();
                    } else {
                        this._upsertSceneStampDef(normType, label, icon, directive);
                    }
                }
            } else {
                const normType = String(ctx.stampType || "").trim().toLowerCase();
                const fallbackDir = (this.coreStampDefaults && this.coreStampDefaults[normType] && this.coreStampDefaults[normType].directive)
                    || `A prominent tactical ${label} tabletop prop element.`;
                const directive = rawDir || fallbackDir;

                const matchingPlaced = (this.stamps || []).filter(
                    item => item && String(item.type || "").trim().toLowerCase() === normType
                );

                if (syncAll && matchingPlaced.length > 0) {
                    safePushCanvasHistory();
                }

                if (ctx.mode === "custom") {
                    const customIdx = (this.customStamps || []).findIndex(
                        cs => cs && String(cs.type || "").trim().toLowerCase() === normType
                    );
                    if (customIdx >= 0) {
                        this.customStamps[customIdx] = {
                            ...this.customStamps[customIdx],
                            label: label,
                            icon: icon,
                            directive: directive
                        };
                        this.saveCustomStampsToStorage();
                    }
                } else {
                    this._upsertSceneStampDef(normType, label, icon, directive);
                }

                if (syncAll && matchingPlaced.length > 0) {
                    for (const item of matchingPlaced) {
                        item.label = label;
                        item.icon = icon;
                        item.directive = directive;
                    }
                }
            }

            this.renderStampButtons();
            this.redrawStamps();
            this.updateStampSelectionUI();
            this.closeCustomStampModal();
            this.updateWorkflowStepper({ editedPaletteOrStamps: true });
            this.debounceDraftSave();
        },

        deleteCustomStamp(stampType) {
            this._removeToolbarStampDefinition(stampType, "customStamps");
        },

        openInpaintModal(box) {
            const modal = document.getElementById("bmb-inpaint-modal");
            if (!modal) return;
            const summary = document.getElementById("bmb-inpaint-region-summary");
            if (summary) {
                summary.innerHTML = `Columns <strong>${box.col}</strong> to <strong>${box.col + box.width - 1}</strong>, Rows <strong>${box.row}</strong> to <strong>${box.row + box.height - 1}</strong> (${box.width}x${box.height} cells &bull; ${box.width * 5}x${box.height * 5} ft)`;
            }
            const input = document.getElementById("bmb-inpaint-prompt-input");
            if (input) {
                input.value = "";
            }
            const spinner = document.getElementById("bmb-inpaint-spinner");
            if (spinner) spinner.style.display = "none";
            const execBtn = document.getElementById("bmb-execute-inpaint-btn");
            if (execBtn) execBtn.disabled = false;
            const enhanceBtn = document.getElementById("bmb-enhance-inpaint-prompt-btn");
            if (enhanceBtn) {
                enhanceBtn.disabled = false;
                enhanceBtn.textContent = "✨ Polish with Co-Pilot (Inspects Region)";
            }

            modal.classList.add("active");
            modal.style.display = "flex";
            if (input) setTimeout(() => input.focus(), 80);
        },

        closeInpaintModal() {
            const modal = document.getElementById("bmb-inpaint-modal");
            if (modal) {
                modal.classList.remove("active");
                modal.style.display = "none";
            }
            this.inpaintBox = null;
            this.isSelectingInpaint = false;
            this.drawGrid();
        },

        _applyUpdatedPlateUrl(imageUrl) {
            this.renderedImageUrl = imageUrl;
            if (this.underlayImg) {
                this.underlayImg.src = imageUrl;
                this.underlayImg.style.display = "block";
            }
            if (this.candidateImages && this.candidateImages.length > 0) {
                this.candidateImages[this.selectedCandidateIndex || 0] = imageUrl;
            }
        },

        downloadWebp() {
            if (!this.currentMapId || !this.renderedImageUrl) {
                alert("Please generate a battle map first before downloading.");
                return;
            }
            const includeGrid = document.getElementById("bmb-export-grid-toggle")?.checked ?? true;
            window.location.href = `/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/download?include_grid=${includeGrid}`;
        },

        updateCloudSyncUI() {
            const pushBtn = document.getElementById("bmb-push-cloud-btn");
            const copyBtn = document.getElementById("bmb-copy-cloud-url-btn");
            const revBtn = document.getElementById("bmb-revert-cloud-btn");
            const hasCloud = Boolean(this.cloudImageUrl);
            if (pushBtn) {
                pushBtn.textContent = hasCloud ? "☁️ Re-Sync Cloud" : "☁️ Push to Cloud";
            }
            if (copyBtn) copyBtn.style.display = hasCloud ? "inline-block" : "none";
            if (revBtn) revBtn.style.display = hasCloud ? "inline-block" : "none";
        },

        async pushMapToCloud() {
            if (!this.currentMapId || !this.renderedImageUrl) {
                alert("Please generate a battle map first before pushing to Cloud Storage.");
                return;
            }
            const includeGrid = document.getElementById("bmb-export-grid-toggle")?.checked ?? true;
            const pushBtn = document.getElementById("bmb-push-cloud-btn");
            const origText = pushBtn ? pushBtn.textContent : "☁️ Push to Cloud";
            if (pushBtn) {
                pushBtn.disabled = true;
                pushBtn.textContent = "⏳ Uploading...";
            }
            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/upload-cloud`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ include_grid: includeGrid })
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) throw new Error(data.detail || `Server returned ${res.status}`);
                this.cloudImageUrl = data.cloud_image_url || null;
                this.updateCloudSyncUI();
                if (this.cloudImageUrl && navigator.clipboard) {
                    navigator.clipboard.writeText(this.cloudImageUrl).catch(() => {});
                }
                if (typeof window.refreshPrepCardsBattleMaps === "function") {
                    window.refreshPrepCardsBattleMaps();
                }
                alert(`${data.message}${this.cloudImageUrl ? `\n\nCloud URL copied to clipboard:\n${this.cloudImageUrl}` : ""}`);
            } catch (err) {
                alert(`Failed to upload battle map to cloud storage: ${err.message}`);
            } finally {
                if (pushBtn) {
                    pushBtn.disabled = false;
                    this.updateCloudSyncUI();
                    if (!this.cloudImageUrl && origText) pushBtn.textContent = origText;
                }
            }
        },

        async revertMapFromCloud() {
            if (!this.currentMapId || !this.cloudImageUrl) return;
            if (!confirm("Delete this battle map from remote Cloud Storage? Your local map stays intact.")) return;
            const revBtn = document.getElementById("bmb-revert-cloud-btn");
            if (revBtn) revBtn.disabled = true;
            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/revert-cloud`, {
                    method: "POST"
                });
                const data = await res.json().catch(() => ({}));
                if (!res.ok) throw new Error(data.detail || `Server returned ${res.status}`);
                this.cloudImageUrl = null;
                this.updateCloudSyncUI();
                if (typeof window.refreshPrepCardsBattleMaps === "function") {
                    window.refreshPrepCardsBattleMaps();
                }
                alert(data.message || "Removed remote cloud map and reverted to local storage.");
            } catch (err) {
                alert(`Failed to delete cloud battle map: ${err.message}`);
            } finally {
                if (revBtn) revBtn.disabled = false;
            }
        },

        copyCloudUrl() {
            if (!this.cloudImageUrl) return;
            navigator.clipboard?.writeText(this.cloudImageUrl);
            const copyBtn = document.getElementById("bmb-copy-cloud-url-btn");
            if (copyBtn) {
                const orig = copyBtn.textContent;
                copyBtn.textContent = "✅ Copied!";
                setTimeout(() => { copyBtn.textContent = orig; }, 1500);
            }
        },

        updateInpaintHistoryUI() {
            const undoChip = document.getElementById("bmb-undo-inpaint-btn");
            const redoChip = document.getElementById("bmb-redo-inpaint-btn");
            const histCount = this.inpaintHistoryCount || 0;
            const redoCount = this.inpaintRedoCount || 0;

            if (undoChip) {
                undoChip.style.display = histCount > 0 ? "inline-flex" : "none";
                undoChip.textContent = histCount > 0 ? `↩️ Undo Inpaint (${histCount})` : "↩️ Undo Inpaint";
            }
            if (redoChip) {
                redoChip.style.display = redoCount > 0 ? "inline-flex" : "none";
                redoChip.textContent = redoCount > 0 ? `↪️ Redo Inpaint (${redoCount})` : "↪️ Redo Inpaint";
            }

            const sidebarUndo = document.getElementById("bmb-undo-btn");
            const sidebarRedo = document.getElementById("bmb-redo-btn");
            const isInpaintContext = !this.isBlueprintMode || this.viewMode === "art" || this.activeTool === "inpaint";
            if (sidebarUndo) {
                sidebarUndo.title = (isInpaintContext && histCount > 0)
                    ? `Undo Inpaint (${histCount} saved) (Ctrl+Z)`
                    : "Undo Sketch Stroke / Stamp (Ctrl+Z)";
            }
            if (sidebarRedo) {
                sidebarRedo.title = (isInpaintContext && redoCount > 0)
                    ? `Redo Inpaint (${redoCount} available) (Ctrl+Y)`
                    : "Redo Sketch Stroke / Stamp (Ctrl+Y)";
            }
            const pruneBtn = document.getElementById("bmb-save-prune-map-btn");
            if (pruneBtn) {
                const prunable = (Array.isArray(this.plateHistory) ? this.plateHistory.length : 0) + histCount + redoCount;
                pruneBtn.textContent = prunable > 0
                    ? `🧹 Save & Prune (${prunable})`
                    : "🧹 Save & Prune Old Renders";
            }
        },

        async enhanceInpaintPrompt() {
            if (!this.inpaintBox || !this.currentMapId) {
                alert("Please select a region on the canvas first.");
                return;
            }
            const promptInput = document.getElementById("bmb-inpaint-prompt-input");
            const enhanceBtn = document.getElementById("bmb-enhance-inpaint-prompt-btn");
            const rawPrompt = promptInput ? promptInput.value.trim() : "";

            if (enhanceBtn) {
                enhanceBtn.disabled = true;
                enhanceBtn.textContent = "✨ Inspecting region & polishing...";
            }

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/enhance-inpaint-prompt`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        col: this.inpaintBox.col,
                        row: this.inpaintBox.row,
                        width: this.inpaintBox.width,
                        height: this.inpaintBox.height,
                        region_prompt: rawPrompt,
                        art_style: this.artStyle,
                        atmosphere: this.atmosphere
                    })
                });
                if (!res.ok) {
                    const errData = await res.json().catch(() => ({}));
                    throw new Error(errData.detail || `Server returned ${res.status}`);
                }
                const data = await res.json();
                if (data.enhanced_prompt && promptInput) {
                    promptInput.value = data.enhanced_prompt;
                    promptInput.focus();
                }
                if (enhanceBtn) {
                    enhanceBtn.textContent = "✓ Polished with Region Vision!";
                    setTimeout(() => {
                        enhanceBtn.textContent = "✨ Polish with Co-Pilot (Inspects Region)";
                        enhanceBtn.disabled = false;
                    }, 1800);
                }
            } catch (err) {
                alert(`Failed to polish inpaint prompt: ${err.message}`);
                if (enhanceBtn) {
                    enhanceBtn.textContent = "✨ Polish with Co-Pilot (Inspects Region)";
                    enhanceBtn.disabled = false;
                }
            }
        },

        async _stepInpaintHistory(direction) {
            if (!this.currentMapId) return;
            const endpoint = direction === "redo" ? "redo-inpaint" : "undo-inpaint";
            const btn = document.getElementById(direction === "redo" ? "bmb-redo-inpaint-btn" : "bmb-undo-inpaint-btn");
            if (btn) btn.disabled = true;

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/${endpoint}`, {
                    method: "POST"
                });
                if (!res.ok) {
                    const errData = await res.json().catch(() => ({}));
                    throw new Error(errData.detail || `Server returned ${res.status}`);
                }
                const data = await res.json();
                this._applyUpdatedPlateUrl(data.image_url);
                this.inpaintHistoryCount = data.inpaint_history_count || 0;
                this.inpaintRedoCount = data.inpaint_redo_count || 0;
                if (data.export_webp_bytes) {
                    this.updateFinalSizeBadge(data.export_webp_bytes);
                }
                this.updateInpaintHistoryUI();
                this.setViewMode("art");
                this.saveActiveDraft();
            } catch (err) {
                alert(`Inpaint ${direction} error: ${err.message}`);
            } finally {
                if (btn) btn.disabled = false;
            }
        },

        async undoInpaint() {
            return this._stepInpaintHistory("undo");
        },

        async redoInpaint() {
            return this._stepInpaintHistory("redo");
        },

        async executeInpaint() {
            if (!this.inpaintBox || !this.currentMapId) {
                alert("Please select a region on the canvas first.");
                return;
            }
            const promptInput = document.getElementById("bmb-inpaint-prompt-input");
            const regionPrompt = promptInput ? promptInput.value.trim() : "";
            if (!regionPrompt) {
                alert("Please provide specific instructions for what changes should occur in this region.");
                return;
            }

            const spinner = document.getElementById("bmb-inpaint-spinner");
            const execBtn = document.getElementById("bmb-execute-inpaint-btn");
            if (spinner) spinner.style.display = "flex";
            if (execBtn) execBtn.disabled = true;

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/inpaint-region`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        col: this.inpaintBox.col,
                        row: this.inpaintBox.row,
                        width: this.inpaintBox.width,
                        height: this.inpaintBox.height,
                        region_prompt: regionPrompt,
                        art_style: this.artStyle,
                        atmosphere: this.atmosphere,
                        strict_elevation_chokes: this.strictElevationChokes
                    })
                });

                if (!res.ok) {
                    const errData = await res.json().catch(() => ({}));
                    throw new Error(errData.detail || `Server returned ${res.status}`);
                }

                const data = await res.json();
                this._applyUpdatedPlateUrl(data.image_url);
                this.inpaintHistoryCount = typeof data.inpaint_history_count === "number"
                    ? data.inpaint_history_count
                    : (this.inpaintHistoryCount + 1);
                this.inpaintRedoCount = typeof data.inpaint_redo_count === "number"
                    ? data.inpaint_redo_count
                    : 0;
                if (data.export_webp_bytes) {
                    this.updateFinalSizeBadge(data.export_webp_bytes);
                }
                this.updateInpaintHistoryUI();
                this.saveActiveDraft();

                const completedBox = this.inpaintBox;
                this.closeInpaintModal();
                alert(`✨ Successfully inpainted tactical sub-region (${completedBox.width}x${completedBox.height} cells)!`);
            } catch (err) {
                alert(`Error during localized inpainting: ${err.message}`);
                if (spinner) spinner.style.display = "none";
                if (execBtn) execBtn.disabled = false;
            }
        },

        async enhancePrompt() {
            const promptInput = document.getElementById("bmb-scene-prompt");
            const rawPrompt = promptInput ? promptInput.value.trim() : "";
            const enhanceBtn = document.getElementById("bmb-enhance-prompt-btn");

            if (enhanceBtn) {
                enhanceBtn.disabled = true;
                enhanceBtn.textContent = "✨ Polishing...";
            }

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/enhance-prompt`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        scene_prompt: rawPrompt,
                        palette_tags: this.palette,
                        stamps_data: this.stamps,
                        environment_type: this.environmentType,
                        atmosphere: this.atmosphere,
                        art_style: this.artStyle
                    })
                });

                if (!res.ok) throw new Error("Failed to polish scene prompt");
                const data = await res.json();
                if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                    this.pushHistory();
                }
                if (data.enhanced_prompt && promptInput) {
                    promptInput.value = data.enhanced_prompt;
                }
                if (data.palette_tags && typeof data.palette_tags === "object") {
                    for (const [k, v] of Object.entries(data.palette_tags)) {
                        if (this.palette[k] && typeof v === "object") {
                            if (v.desc) this.palette[k].desc = v.desc;
                            if (v.name) this.palette[k].name = v.name;
                        }
                    }
                    this.renderPaletteSwatches();
                    const swatches = document.getElementById("bmb-palette-swatches");
                    if (swatches) {
                        swatches.classList.add("bmb-palette-pulsing");
                        setTimeout(() => swatches.classList.remove("bmb-palette-pulsing"), 1200);
                    }
                }
                if (data.stamp_directives && typeof data.stamp_directives === "object") {
                    for (const [stType, directive] of Object.entries(data.stamp_directives)) {
                        const normType = stType.toLowerCase();
                        for (const s of this.stamps) {
                            if (String(s.type).toLowerCase() === normType) {
                                s.directive = directive;
                            }
                        }
                        if (Array.isArray(this.sceneStamps)) {
                            for (const ss of this.sceneStamps) {
                                if (String(ss.type).toLowerCase() === normType) {
                                    ss.directive = directive;
                                }
                            }
                        }
                        if (Array.isArray(this.customStamps)) {
                            for (const cs of this.customStamps) {
                                if (String(cs.type).toLowerCase() === normType) {
                                    cs.directive = directive;
                                }
                            }
                        }
                    }
                    this.renderStampButtons();
                }
                this.updateWorkflowStepper({ polished: true });
                this.debounceDraftSave();
                if (enhanceBtn) {
                    enhanceBtn.textContent = "✓ Polished!";
                    setTimeout(() => {
                        if (enhanceBtn) {
                            enhanceBtn.disabled = false;
                            enhanceBtn.textContent = "✨ 5. Polish Scene & Props";
                        }
                    }, 1500);
                }
            } catch (err) {
                console.error("Error polishing prompt:", err);
                alert(`Error polishing prompt: ${err.message}`);
            } finally {
                if (enhanceBtn && enhanceBtn.textContent !== "✓ Polished!") {
                    enhanceBtn.disabled = false;
                    enhanceBtn.textContent = "✨ 5. Polish Scene & Props";
                }
            }
        },

        getCanvasCoords(e) {
            const rect = this.drawingCanvas.getBoundingClientRect();
            const scaleX = this.drawingCanvas.width / rect.width;
            const scaleY = this.drawingCanvas.height / rect.height;
            let rawX = (e.clientX - rect.left) * scaleX;
            let rawY = (e.clientY - rect.top) * scaleY;

            if (this.gridSnap) {
                const cellW = this.drawingCanvas.width / this.gridWidth;
                const cellH = this.drawingCanvas.height / this.gridHeight;
                rawX = Math.round(rawX / cellW) * cellW;
                rawY = Math.round(rawY / cellH) * cellH;
            }

            if (e.shiftKey && this.isDrawing && this.startX !== undefined && this.startY !== undefined && (this.activeTool === "line" || this.activeTool === "wall" || this.activeTool === "rect" || this.activeTool === "circle")) {
                const dx = rawX - this.startX;
                const dy = rawY - this.startY;
                const absX = Math.abs(dx);
                const absY = Math.abs(dy);
                if (this.activeTool === "circle") {
                    const cellW = this.drawingCanvas.width / this.gridWidth;
                    const snappedRadius = Math.round(Math.hypot(dx, dy) / cellW) * cellW;
                    const angle = Math.atan2(dy, dx);
                    rawX = this.startX + Math.cos(angle) * snappedRadius;
                    rawY = this.startY + Math.sin(angle) * snappedRadius;
                } else if (absX > absY * 2) {
                    rawY = this.startY;
                } else if (absY > absX * 2) {
                    rawX = this.startX;
                } else {
                    const avg = (absX + absY) / 2;
                    rawX = this.startX + Math.sign(dx || 1) * avg;
                    rawY = this.startY + Math.sign(dy || 1) * avg;
                }
            }

            return { x: rawX, y: rawY };
        },

        getCellCoords(x, y) {
            const cellW = this.drawingCanvas.width / this.gridWidth;
            const cellH = this.drawingCanvas.height / this.gridHeight;
            const col = Math.max(0, Math.min(this.gridWidth - 1, Math.floor(x / cellW)));
            const row = Math.max(0, Math.min(this.gridHeight - 1, Math.floor(y / cellH)));
            return { col, row };
        },

        pushHistory() {
            if (!this.drawCtx) return;
            const promptEl = document.getElementById("bmb-scene-prompt");
            this.history.push({
                imageData: this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height),
                stamps: JSON.parse(JSON.stringify(this.stamps)),
                elevation: JSON.parse(JSON.stringify(this.elevationData)),
                palette: JSON.parse(JSON.stringify(this.palette || {})),
                sceneStamps: JSON.parse(JSON.stringify(this.sceneStamps || [])),
                customStamps: JSON.parse(JSON.stringify(this.customStamps || [])),
                scenePrompt: promptEl ? promptEl.value : ""
            });
            if (this.history.length > 30) this.history.shift();
            this.redoStack = [];
        },

        undo() {
            const isInpaintView = !this.isBlueprintMode || this.viewMode === "art" || this.activeTool === "inpaint";
            if (isInpaintView) {
                if (this.inpaintHistoryCount > 0) {
                    this.undoInpaint();
                    return;
                }
                if (this.viewMode === "art") return;
            }
            if (this.history.length === 0) return;
            const prev = this.history.pop();
            const promptEl = document.getElementById("bmb-scene-prompt");
            this.redoStack.push({
                imageData: this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height),
                stamps: JSON.parse(JSON.stringify(this.stamps)),
                elevation: JSON.parse(JSON.stringify(this.elevationData)),
                palette: JSON.parse(JSON.stringify(this.palette || {})),
                sceneStamps: JSON.parse(JSON.stringify(this.sceneStamps || [])),
                customStamps: JSON.parse(JSON.stringify(this.customStamps || [])),
                scenePrompt: promptEl ? promptEl.value : ""
            });
            this.drawCtx.putImageData(prev.imageData, 0, 0);
            this.stamps = prev.stamps || [];
            if (this.selectedStampIndex !== null && !this.stamps[this.selectedStampIndex]) {
                this.selectedStampIndex = null;
            }
            this.elevationData = prev.elevation || [];
            if (prev.palette && Object.keys(prev.palette).length > 0) {
                this.palette = JSON.parse(JSON.stringify(prev.palette));
                if (!this.palette[this.activeSlotKey]) {
                    this.activeSlotKey = Object.keys(this.palette)[0] || "slot_1";
                }
                this.renderPaletteSwatches();
            }
            let stampBtnsDirty = false;
            if (Array.isArray(prev.sceneStamps)) {
                this.sceneStamps = JSON.parse(JSON.stringify(prev.sceneStamps));
                stampBtnsDirty = true;
            }
            if (Array.isArray(prev.customStamps)) {
                this.customStamps = JSON.parse(JSON.stringify(prev.customStamps));
                stampBtnsDirty = true;
            }
            if (stampBtnsDirty) {
                this.renderStampButtons();
            }
            if (promptEl && typeof prev.scenePrompt === "string") {
                promptEl.value = prev.scenePrompt;
            }
            this.updateStampSelectionUI();
            this.redrawStamps();
            this.updateWorkflowStepper();
            this.debounceDraftSave();
        },

        redo() {
            const isInpaintView = !this.isBlueprintMode || this.viewMode === "art" || this.activeTool === "inpaint";
            if (isInpaintView) {
                if (this.inpaintRedoCount > 0) {
                    this.redoInpaint();
                    return;
                }
                if (this.viewMode === "art") return;
            }
            if (this.redoStack.length === 0) return;
            const next = this.redoStack.pop();
            const promptEl = document.getElementById("bmb-scene-prompt");
            this.history.push({
                imageData: this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height),
                stamps: JSON.parse(JSON.stringify(this.stamps)),
                elevation: JSON.parse(JSON.stringify(this.elevationData)),
                palette: JSON.parse(JSON.stringify(this.palette || {})),
                sceneStamps: JSON.parse(JSON.stringify(this.sceneStamps || [])),
                customStamps: JSON.parse(JSON.stringify(this.customStamps || [])),
                scenePrompt: promptEl ? promptEl.value : ""
            });
            this.drawCtx.putImageData(next.imageData, 0, 0);
            this.stamps = next.stamps || [];
            if (this.selectedStampIndex !== null && !this.stamps[this.selectedStampIndex]) {
                this.selectedStampIndex = null;
            }
            this.elevationData = next.elevation || [];
            if (next.palette && Object.keys(next.palette).length > 0) {
                this.palette = JSON.parse(JSON.stringify(next.palette));
                if (!this.palette[this.activeSlotKey]) {
                    this.activeSlotKey = Object.keys(this.palette)[0] || "slot_1";
                }
                this.renderPaletteSwatches();
            }
            let stampBtnsDirty = false;
            if (Array.isArray(next.sceneStamps)) {
                this.sceneStamps = JSON.parse(JSON.stringify(next.sceneStamps));
                stampBtnsDirty = true;
            }
            if (Array.isArray(next.customStamps)) {
                this.customStamps = JSON.parse(JSON.stringify(next.customStamps));
                stampBtnsDirty = true;
            }
            if (stampBtnsDirty) {
                this.renderStampButtons();
            }
            if (promptEl && typeof next.scenePrompt === "string") {
                promptEl.value = next.scenePrompt;
            }
            this.updateStampSelectionUI();
            this.redrawStamps();
            this.updateWorkflowStepper();
            this.debounceDraftSave();
        },

        getBaseColor() {
            return (this.palette && this.palette.slot_1 && this.palette.slot_1.hex)
                ? this.palette.slot_1.hex
                : "#8B8589";
        },

        fillBaseLayer(hex = null) {
            if (!this.drawCtx || !this.drawingCanvas || this.drawingCanvas.width <= 0) return;
            const baseColor = hex || this.getBaseColor();
            this.drawCtx.fillStyle = baseColor;
            this.drawCtx.fillRect(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
        },

        clearCanvas() {
            if (!this.drawCtx || !this.stampCtx) return;
            this.pushHistory();
            this.fillBaseLayer();
            this.stampCtx.clearRect(0, 0, this.stampCanvas.width, this.stampCanvas.height);
            this.stamps = [];
            this.elevationData = [];
            this.selectedStampIndex = null;
            this.updateStampSelectionUI();
            this.redrawStamps();
            this.debounceDraftSave();
        },

        floodFill(startX, startY) {
            if (!this.drawCtx || !this.drawingCanvas) return;
            const w = this.drawingCanvas.width;
            const h = this.drawingCanvas.height;
            if (startX < 0 || startX >= w || startY < 0 || startY >= h) return;

            const imgData = this.drawCtx.getImageData(0, 0, w, h);
            const data = imgData.data;

            // Active fill color in RGBA
            const hex = this.getActiveColor();
            const fillR = parseInt(hex.slice(1, 3), 16) || 0;
            const fillG = parseInt(hex.slice(3, 5), 16) || 0;
            const fillB = parseInt(hex.slice(5, 7), 16) || 0;
            const fillA = 255;

            const startIndex = (startY * w + startX) * 4;
            const targetR = data[startIndex];
            const targetG = data[startIndex + 1];
            const targetB = data[startIndex + 2];
            const targetA = data[startIndex + 3];

            // If target already matches fill color, return early
            if (
                Math.abs(targetR - fillR) < 6 &&
                Math.abs(targetG - fillG) < 6 &&
                Math.abs(targetB - fillB) < 6 &&
                Math.abs(targetA - fillA) < 6
            ) {
                return;
            }

            const tolerance = 28; // Anti-aliasing boundary tolerance
            const queue = new Int32Array(w * h * 2);
            let qHead = 0;
            let qTail = 0;

            queue[qTail++] = startX;
            queue[qTail++] = startY;

            const visited = new Uint8Array(w * h);
            visited[startY * w + startX] = 1;

            while (qHead < qTail) {
                const x = queue[qHead++];
                const y = queue[qHead++];
                const idx = (y * w + x) * 4;

                data[idx] = fillR;
                data[idx + 1] = fillG;
                data[idx + 2] = fillB;
                data[idx + 3] = fillA;

                const nxList = [x + 1, x - 1, x, x];
                const nyList = [y, y, y + 1, y - 1];

                for (let i = 0; i < 4; i++) {
                    const nx = nxList[i];
                    const ny = nyList[i];
                    if (nx >= 0 && nx < w && ny >= 0 && ny < h) {
                        const nPos = ny * w + nx;
                        if (!visited[nPos]) {
                            visited[nPos] = 1;
                            const nIdx = nPos * 4;
                            if (
                                Math.abs(data[nIdx] - targetR) <= tolerance &&
                                Math.abs(data[nIdx + 1] - targetG) <= tolerance &&
                                Math.abs(data[nIdx + 2] - targetB) <= tolerance &&
                                Math.abs(data[nIdx + 3] - targetA) <= tolerance
                            ) {
                                queue[qTail++] = nx;
                                queue[qTail++] = ny;
                            }
                        }
                    }
                }
            }

            this.drawCtx.putImageData(imgData, 0, 0);
            this.debounceDraftSave();
        },

        getActiveColor() {
            const slot = this.palette[this.activeSlotKey];
            return slot ? slot.hex : "#8B8589";
        },

        onMouseDown(e) {
            if (e.button === 2) {
                // Right click: start drag panning
                this.isPanning = true;
                this.panStartX = e.clientX;
                this.panStartY = e.clientY;
                if (this.viewport) this.viewport.classList.add("is-panning");
                if (this.brushCursor) this.brushCursor.style.display = "none";
                return;
            }
            if (e.button !== 0) return; // Only left-click for drawing/stamping
            if (this.isPanning) this.endPan();

            if (this.viewMode === "art" && this.activeTool !== "inpaint") {
                this.setViewMode("blueprint");
            }

            const coords = this.getCanvasCoords(e);
            this.startX = coords.x;
            this.startY = coords.y;

            if (this.activeTool === "inpaint") {
                if (!this.renderedImageUrl) {
                    alert("Please render a battle map first before using localized inpainting.");
                    return;
                }
                this.isSelectingInpaint = true;
                const cell = this.getCellCoords(coords.x, coords.y);
                this.inpaintStartCell = cell;
                this.inpaintCurrentCell = cell;
                this.inpaintBox = null;
                if (this.gridCanvas) this.gridCanvas.style.display = "block";
                this.drawGrid();
                return;
            }

            if (this.activeTool === "bucket") {
                this.pushHistory();
                this.floodFill(Math.floor(coords.x), Math.floor(coords.y));
                return;
            }

            if (this.activeTool === "select_stamp") {
                const clickedStampIdx = this.findStampAtCoords(coords.x, coords.y);
                if (clickedStampIdx !== -1) {
                    this.selectStamp(clickedStampIdx);
                    this.isDraggingStamp = true;
                    this.hasPushedDragHistory = false;
                } else {
                    this.deselectStamp();
                }
                return;
            }

            if (this.activeTool === "stamp") {
                const clickedStampIdx = this.findStampAtCoords(coords.x, coords.y);
                if (clickedStampIdx !== -1) {
                    this.selectStamp(clickedStampIdx);
                    this.isDraggingStamp = true;
                    this.hasPushedDragHistory = false;
                    return;
                } else if (this.activeStamp) {
                    this.pushHistory();
                    this.placeAnchorStamp(coords.x, coords.y);
                    this.deselectStamp();
                    return;
                } else {
                    this.deselectStamp();
                }
            } else {
                this.deselectStamp();
            }

            this.isDrawing = true;
            this.pushHistory();

            if (this.activeTool === "brush" || this.activeTool === "wall") {
                this.previewSnapshot = this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
                this.currentStrokePoints = [coords];
                this.drawContinuousStroke(this.currentStrokePoints);
            } else if (this.activeTool === "elevation") {
                this.previewSnapshot = this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
                this.currentStrokePoints = [coords];
            } else if (this.activeTool === "eraser") {
                this.erasePoint(coords.x, coords.y);
            } else if (this.activeTool === "line" || this.activeTool === "rect" || this.activeTool === "circle") {
                this.previewSnapshot = this.drawCtx.getImageData(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
            }
        },

        onMouseMove(e) {
            if (this.isSelectingInpaint) {
                const coords = this.getCanvasCoords(e);
                const cell = this.getCellCoords(coords.x, coords.y);
                this.inpaintCurrentCell = cell;
                if (this.gridCanvas) this.gridCanvas.style.display = "block";
                this.drawGrid();
                return;
            }
            if (this.isDraggingStamp && this.selectedStampIndex !== null) {
                const coords = this.getCanvasCoords(e);
                const cellW = this.drawingCanvas.width / this.gridWidth;
                const cellH = this.drawingCanvas.height / this.gridHeight;
                const cellX = Math.floor(coords.x / cellW);
                const cellY = Math.floor(coords.y / cellH);
                const s = this.stamps[this.selectedStampIndex];
                if (s) {
                    const newCol = Math.max(0, Math.min(this.gridWidth - s.size, cellX));
                    const newRow = Math.max(0, Math.min(this.gridHeight - s.size, cellY));
                    if (s.col !== newCol || s.row !== newRow) {
                        if (!this.hasPushedDragHistory) {
                            this.pushHistory();
                            this.hasPushedDragHistory = true;
                        }
                        s.col = newCol;
                        s.row = newRow;
                        s.x = newCol;
                        s.y = newRow;
                        this.redrawStamps();
                    }
                }
                return;
            }
            if (this.isPanning || !this.isDrawing) return;
            const coords = this.getCanvasCoords(e);

            if (this.activeTool === "brush" || this.activeTool === "wall") {
                const pts = this.currentStrokePoints;
                if (pts.length >= 2) {
                    const pPrev = pts[pts.length - 1];
                    const smoothed = {
                        x: pPrev.x * 0.25 + coords.x * 0.75,
                        y: pPrev.y * 0.25 + coords.y * 0.75
                    };
                    pts.push(smoothed);
                } else {
                    pts.push(coords);
                }
                if (this.previewSnapshot) {
                    this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                }
                this.drawContinuousStroke(this.currentStrokePoints);
            } else if (this.activeTool === "elevation") {
                this.currentStrokePoints.push(coords);
                if (this.previewSnapshot) {
                    this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                }
                this.drawElevationRidge(this.currentStrokePoints);
            } else if (this.activeTool === "eraser") {
                this.eraseSegment(this.startX, this.startY, coords.x, coords.y);
                this.startX = coords.x;
                this.startY = coords.y;
            } else if (this.activeTool === "line") {
                if (this.previewSnapshot) this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                this.drawLine(this.startX, this.startY, coords.x, coords.y);
            } else if (this.activeTool === "rect") {
                if (this.previewSnapshot) this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                this.drawRect(this.startX, this.startY, coords.x, coords.y);
            } else if (this.activeTool === "circle") {
                if (this.previewSnapshot) this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                this.drawCircle(this.startX, this.startY, coords.x, coords.y);
            }
        },

        onMouseUp(e) {
            if (this.isPanning && (e && (e.button === 2 || e.buttons === 0))) {
                this.endPan();
            }
            if (this.isSelectingInpaint) {
                this.isSelectingInpaint = false;
                if (this.inpaintStartCell && this.inpaintCurrentCell) {
                    const minCol = Math.min(this.inpaintStartCell.col, this.inpaintCurrentCell.col);
                    const maxCol = Math.max(this.inpaintStartCell.col, this.inpaintCurrentCell.col);
                    const minRow = Math.min(this.inpaintStartCell.row, this.inpaintCurrentCell.row);
                    const maxRow = Math.max(this.inpaintStartCell.row, this.inpaintCurrentCell.row);
                    const width = maxCol - minCol + 1;
                    const height = maxRow - minRow + 1;

                    if (width >= 2 || height >= 2) {
                        this.inpaintBox = { col: minCol, row: minRow, width: width, height: height };
                        this.openInpaintModal(this.inpaintBox);
                    } else {
                        this.inpaintBox = null;
                    }
                }
                this.drawGrid();
                return;
            }
            if (this.isDraggingStamp) {
                this.isDraggingStamp = false;
                this.hasPushedDragHistory = false;
                this.debounceDraftSave();
            }
            if (!this.isDrawing) return;
            this.isDrawing = false;

            if (this.activeTool === "circle" && this.startX !== undefined && this.startY !== undefined) {
                const coords = this.getCanvasCoords(e);
                const radius = Math.hypot(coords.x - this.startX, coords.y - this.startY);
                if (radius >= 4) {
                    this.drawCircle(this.startX, this.startY, coords.x, coords.y);
                } else if (this.previewSnapshot) {
                    this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                }
            } else if ((this.activeTool === "line" || this.activeTool === "rect") && this.previewSnapshot && this.startX !== undefined && this.startY !== undefined) {
                const coords = this.getCanvasCoords(e);
                const dist = Math.hypot(coords.x - this.startX, coords.y - this.startY);
                if (dist < 4) {
                    this.drawCtx.putImageData(this.previewSnapshot, 0, 0);
                }
            }

            if ((this.activeTool === "wall" || this.activeTool === "elevation") && this.currentStrokePoints.length >= 2) {
                const pStart = this.currentStrokePoints[0];
                const pEnd = this.currentStrokePoints[this.currentStrokePoints.length - 1];
                const startCell = this.getCellCoords(pStart.x, pStart.y);
                const endCell = this.getCellCoords(pEnd.x, pEnd.y);
                this.elevationData.push({
                    type: (this.activeTool === "wall") ? "impassable_wall" : "cliff_ridge",
                    drop_direction: this.cliffDropDirection,
                    start_cell: startCell,
                    end_cell: endCell,
                    points: this.currentStrokePoints.slice()
                });
                if (this.activeTool === "elevation") {
                    this.redrawStamps();
                }
            }

            this.previewSnapshot = null;
            this.currentStrokePoints = [];
            this.updateWorkflowStepper();
            this.debounceDraftSave();
        },

        drawContinuousStroke(points) {
            if (!this.drawCtx || !points || points.length === 0) return;
            const ctx = this.drawCtx;
            const color = this.getActiveColor();
            const isImpassable = (this.activeTool === "wall") || Boolean(this.palette[this.activeSlotKey] && this.palette[this.activeSlotKey].is_impassable);
            const fillColor = (this.activeTool === "wall") ? "#3D3D45" : color;

            // Single click / dot
            if (points.length === 1) {
                const p = points[0];
                ctx.save();
                if (isImpassable) {
                    ctx.fillStyle = "#111114";
                    ctx.beginPath();
                    ctx.arc(p.x, p.y, (this.brushWidth + 4) / 2, 0, Math.PI * 2);
                    ctx.fill();
                }

                ctx.fillStyle = fillColor;
                ctx.beginPath();
                ctx.arc(p.x, p.y, this.brushWidth / 2, 0, Math.PI * 2);
                ctx.fill();
                ctx.restore();
                return;
            }

            ctx.save();
            ctx.lineCap = "round";
            ctx.lineJoin = "round";

            // Pass 1: Dark outer contour only for impassable walls/barriers
            if (isImpassable) {
                ctx.strokeStyle = "#111114";
                ctx.lineWidth = this.brushWidth + 4;
                ctx.beginPath();
                ctx.moveTo(points[0].x, points[0].y);
                for (let i = 1; i < points.length; i++) {
                    ctx.lineTo(points[i].x, points[i].y);
                }
                ctx.stroke();
            }

            // Pass 2: Clean color fill
            ctx.strokeStyle = fillColor;
            ctx.lineWidth = this.brushWidth;
            ctx.beginPath();
            ctx.moveTo(points[0].x, points[0].y);
            for (let i = 1; i < points.length; i++) {
                ctx.lineTo(points[i].x, points[i].y);
            }
            ctx.stroke();

            ctx.restore();
        },

        drawElevationRidge(points) {
            if (!this.drawCtx || !points || points.length < 2) return;
            const ctx = this.drawCtx;
            ctx.save();
            ctx.lineCap = "round";
            ctx.lineJoin = "round";

            // Ridge line in dark weathered stone
            ctx.strokeStyle = "#3E2E20";
            ctx.lineWidth = 6;
            ctx.beginPath();
            ctx.moveTo(points[0].x, points[0].y);
            for (let i = 1; i < points.length; i++) {
                ctx.lineTo(points[i].x, points[i].y);
            }
            ctx.stroke();

            // Downhill hachure ticks
            ctx.strokeStyle = "#251B12";
            ctx.lineWidth = 2;
            const sign = (this.cliffDropDirection === "down" ? 1 : -1);
            const tickLength = 10;
            let distAccum = 0;

            for (let i = 1; i < points.length; i++) {
                const p1 = points[i - 1];
                const p2 = points[i];
                const dx = p2.x - p1.x;
                const dy = p2.y - p1.y;
                const segLen = Math.hypot(dx, dy);
                if (segLen === 0) continue;

                const nx = (-dy / segLen) * sign;
                const ny = (dx / segLen) * sign;

                distAccum += segLen;
                if (distAccum >= 14) {
                    distAccum = 0;
                    ctx.beginPath();
                    ctx.moveTo(p2.x, p2.y);
                    ctx.lineTo(p2.x + nx * tickLength, p2.y + ny * tickLength);
                    ctx.stroke();
                }
            }

            ctx.restore();
        },

        erasePoint(x, y) {
            const ctx = this.drawCtx;
            const baseColor = (this.palette && this.palette.slot_1 && this.palette.slot_1.hex) ? this.palette.slot_1.hex : "#8B8589";
            ctx.save();
            ctx.fillStyle = baseColor;
            ctx.beginPath();
            ctx.arc(x, y, this.brushWidth / 2, 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
        },

        eraseSegment(x1, y1, x2, y2) {
            const ctx = this.drawCtx;
            const baseColor = (this.palette && this.palette.slot_1 && this.palette.slot_1.hex) ? this.palette.slot_1.hex : "#8B8589";
            ctx.save();
            ctx.lineCap = "round";
            ctx.lineJoin = "round";
            ctx.lineWidth = this.brushWidth;
            ctx.strokeStyle = baseColor;
            ctx.beginPath();
            ctx.moveTo(x1, y1);
            ctx.lineTo(x2, y2);
            ctx.stroke();
            ctx.restore();
        },

        drawLine(x1, y1, x2, y2) {
            const ctx = this.drawCtx;
            const color = this.getActiveColor();

            ctx.save();
            ctx.lineCap = "round";

            // Black border
            ctx.strokeStyle = "#000000";
            ctx.lineWidth = this.brushWidth + 4;
            ctx.beginPath();
            ctx.moveTo(x1, y1);
            ctx.lineTo(x2, y2);
            ctx.stroke();

            // Inner fill
            ctx.strokeStyle = color;
            ctx.lineWidth = this.brushWidth;
            ctx.beginPath();
            ctx.moveTo(x1, y1);
            ctx.lineTo(x2, y2);
            ctx.stroke();

            ctx.restore();
        },

        drawRect(x1, y1, x2, y2) {
            const ctx = this.drawCtx;
            const color = this.getActiveColor();
            const left = Math.min(x1, x2);
            const top = Math.min(y1, y2);
            const w = Math.abs(x2 - x1);
            const h = Math.abs(y2 - y1);

            ctx.save();
            ctx.fillStyle = color;
            ctx.strokeStyle = "#000000";
            ctx.lineWidth = 3;

            ctx.fillRect(left, top, w, h);
            ctx.strokeRect(left, top, w, h);
            ctx.restore();
        },

        drawCircle(x1, y1, x2, y2) {
            const ctx = this.drawCtx;
            const color = this.getActiveColor();
            const radius = Math.hypot(x2 - x1, y2 - y1);

            ctx.save();
            ctx.fillStyle = color;
            ctx.strokeStyle = "#000000";
            ctx.lineWidth = 3;

            ctx.beginPath();
            ctx.arc(x1, y1, radius, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
            ctx.restore();
        },

        // --- Centered Stamp Placement on Dedicated Overlay Canvas ---

        placeAnchorStamp(x, y) {
            if (!this.stampCtx || !this.activeStamp) return;

            const w = this.drawingCanvas.width;
            const h = this.drawingCanvas.height;
            const cellW = w / this.gridWidth;
            const cellH = h / this.gridHeight;

            // Centered calculation: cursor is at the exact center of the S x S stamp
            const centerCol = (x / cellW) - (this.stampSize / 2);
            const centerRow = (y / cellH) - (this.stampSize / 2);
            const snappedCol = Math.max(0, Math.min(this.gridWidth - this.stampSize, Math.round(centerCol)));
            const snappedRow = Math.max(0, Math.min(this.gridHeight - this.stampSize, Math.round(centerRow)));

            // Deduplication: prevent stacking the exact same stamp at the exact same coordinates, update rotation if changed
            const existingIdx = this.stamps.findIndex(s => s.type === this.activeStamp && s.col === snappedCol && s.row === snappedRow && s.size === this.stampSize);
            if (existingIdx !== -1) {
                if ((this.stamps[existingIdx].rotation || 0) !== (this.stampRotation || 0)) {
                    this.stamps[existingIdx].rotation = this.stampRotation || 0;
                    this.redrawStamps();
                }
                return;
            }

            const customDef = this.getStampDefinition(this.activeStamp);

            this.stamps.push({
                type: this.activeStamp,
                label: customDef ? customDef.label : this.activeStamp,
                icon: customDef ? customDef.icon : null,
                directive: customDef ? customDef.directive : null,
                col: snappedCol,
                row: snappedRow,
                size: this.stampSize,
                x: snappedCol,
                y: snappedRow,
                rotation: this.stampRotation || 0
            });

            this.redrawStamps();
            this.updateWorkflowStepper(this._hasPolished ? { needsPolish: true } : {});
        },

        redrawStamps() {
            if (!this.stampCtx || !this.stampCanvas) return;
            const ctx = this.stampCtx;
            ctx.clearRect(0, 0, this.stampCanvas.width, this.stampCanvas.height);

            const cellW = this.stampCanvas.width / this.gridWidth;
            const cellH = this.stampCanvas.height / this.gridHeight;

            this.stamps.forEach((s, idx) => {
                const stampPixelW = cellW * s.size;
                const stampPixelH = cellH * s.size;
                const stampLeft = s.col * cellW;
                const stampTop = s.row * cellH;
                const rot = s.rotation || 0;

                ctx.save();
                ctx.lineWidth = 3;

                // Center rotation
                if (rot !== 0) {
                    const cx = stampLeft + stampPixelW / 2;
                    const cy = stampTop + stampPixelH / 2;
                    ctx.translate(cx, cy);
                    ctx.rotate(rot * Math.PI / 180);
                    ctx.translate(-cx, -cy);
                }

                if (s.type === "door") {
                    ctx.fillStyle = "#FF00FF";
                    ctx.strokeStyle = "#000000";
                    ctx.fillRect(stampLeft, stampTop + (stampPixelH * 0.25), stampPixelW, stampPixelH * 0.5);
                    ctx.strokeRect(stampLeft, stampTop + (stampPixelH * 0.25), stampPixelW, stampPixelH * 0.5);
                } else if (s.type === "bridge") {
                    ctx.fillStyle = "#D2B48C";
                    ctx.strokeStyle = "#000000";
                    ctx.fillRect(stampLeft, stampTop, stampPixelW, stampPixelH);
                    ctx.strokeRect(stampLeft, stampTop, stampPixelW, stampPixelH);
                    ctx.strokeStyle = "#5C4033";
                    ctx.lineWidth = 2;
                    for (let i = 1; i <= 3; i++) {
                        const stepY = stampTop + (stampPixelH * (i / 4));
                        ctx.beginPath();
                        ctx.moveTo(stampLeft, stepY);
                        ctx.lineTo(stampLeft + stampPixelW, stepY);
                        ctx.stroke();
                    }
                } else if (s.type === "stairs") {
                    ctx.fillStyle = "#FFFFFF";
                    ctx.strokeStyle = "#000000";
                    ctx.fillRect(stampLeft, stampTop, stampPixelW, stampPixelH);
                    ctx.strokeRect(stampLeft, stampTop, stampPixelW, stampPixelH);
                    ctx.fillStyle = "#666666";
                    for (let i = 1; i <= 4; i += 2) {
                        ctx.fillRect(stampLeft, stampTop + (stampPixelH * (i / 5)), stampPixelW, stampPixelH / 5);
                    }
                } else if (s.type === "chest") {
                    ctx.fillStyle = "#FF8C00";
                    ctx.strokeStyle = "#000000";
                    ctx.beginPath();
                    ctx.moveTo(stampLeft + stampPixelW / 2, stampTop);
                    ctx.lineTo(stampLeft + stampPixelW, stampTop + stampPixelH / 2);
                    ctx.lineTo(stampLeft + stampPixelW / 2, stampTop + stampPixelH);
                    ctx.lineTo(stampLeft, stampTop + stampPixelH / 2);
                    ctx.closePath();
                    ctx.fill();
                    ctx.stroke();
                } else if (s.type === "light") {
                    ctx.fillStyle = "#00FFFF";
                    ctx.strokeStyle = "#000000";
                    ctx.beginPath();
                    ctx.arc(stampLeft + stampPixelW / 2, stampTop + stampPixelH / 2, stampPixelW * 0.4, 0, Math.PI * 2);
                    ctx.fill();
                    ctx.stroke();
                } else {
                    // Custom stamp tactical rendering
                    ctx.fillStyle = "rgba(212, 175, 55, 0.25)";
                    ctx.strokeStyle = "#d4af37";
                    ctx.lineWidth = 2;
                    ctx.fillRect(stampLeft, stampTop, stampPixelW, stampPixelH);
                    ctx.strokeRect(stampLeft, stampTop, stampPixelW, stampPixelH);

                    const icon = s.icon || "⭐";
                    const fontSize = Math.max(14, Math.min(stampPixelW, stampPixelH) * 0.55);
                    ctx.font = `${Math.round(fontSize)}px sans-serif`;
                    ctx.textAlign = "center";
                    ctx.textBaseline = "middle";
                    ctx.fillText(icon, stampLeft + stampPixelW / 2, stampTop + stampPixelH / 2);
                }

                // Visual Selection Outline with corner handles for active stamp
                if (this.selectedStampIndex === idx) {
                    ctx.save();
                    ctx.strokeStyle = "#22c55e";
                    ctx.lineWidth = 2.5;
                    ctx.setLineDash([4, 4]);
                    ctx.strokeRect(stampLeft - 2, stampTop - 2, stampPixelW + 4, stampPixelH + 4);
                    ctx.fillStyle = "#22c55e";
                    const hs = 6;
                    ctx.fillRect(stampLeft - 4, stampTop - 4, hs, hs);
                    ctx.fillRect(stampLeft + stampPixelW - 2, stampTop - 4, hs, hs);
                    ctx.fillRect(stampLeft - 4, stampTop + stampPixelH - 2, hs, hs);
                    ctx.fillRect(stampLeft + stampPixelW - 2, stampTop + stampPixelH - 2, hs, hs);
                    ctx.restore();
                }

                ctx.restore();
            });

            // Visual Elevation Drop Direction Indicators on Stamp Canvas (keeps conditioning clean!)
            if (this.elevationData && this.elevationData.length > 0) {
                this.elevationData.forEach(elev => {
                    if (elev.type === "cliff_ridge" && elev.points && elev.points.length >= 2) {
                        const pts = elev.points;
                        const midIdx = Math.floor(pts.length / 2);
                        const midP = pts[midIdx];
                        const prevP = pts[Math.max(0, midIdx - 1)];
                        const dx = midP.x - prevP.x;
                        const dy = midP.y - prevP.y;
                        const segLen = Math.hypot(dx, dy) || 1;
                        const sign = (elev.drop_direction === "down" ? 1 : -1);
                        const nx = (-dy / segLen) * sign;
                        const ny = (dx / segLen) * sign;

                        ctx.save();
                        ctx.font = "bold 9px monospace";
                        ctx.textAlign = "center";
                        ctx.textBaseline = "middle";

                        // High side indicator
                        const highX = midP.x - nx * 14;
                        const highY = midP.y - ny * 14;
                        ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
                        ctx.fillRect(highX - 18, highY - 7, 36, 14);
                        ctx.fillStyle = "#4ade80";
                        ctx.fillText("▲ HIGH", highX, highY);

                        // Low side indicator
                        const lowX = midP.x + nx * 18;
                        const lowY = midP.y + ny * 18;
                        ctx.fillStyle = "rgba(15, 23, 42, 0.85)";
                        ctx.fillRect(lowX - 16, lowY - 7, 32, 14);
                        ctx.fillStyle = "#f87171";
                        ctx.fillText("▼ LOW", lowX, lowY);

                        ctx.restore();
                    }
                });
            }
        },

        // --- Sanitized Conditioning Export (Terrain & Elevation ONLY, ZERO Stamps) ---

        exportCleanBlueprintBase64() {
            // Note: drawingCanvas contains ONLY terrain fills and elevation contours.
            // Stamps live on stampCanvas, ensuring 100% clean, unpolluted AI input!
            return this.drawingCanvas.toDataURL("image/png");
        },

        // --- AI Synthesis Pipeline ---

        getCanvasPaletteMatchRatio() {
            if (!this.drawCtx || !this.drawingCanvas || this.drawingCanvas.width <= 0) {
                return { ratio: 1.0, sampled: 0, isNonBlank: false };
            }
            const paletteRgbs = Object.values(this.palette || {})
                .map(slot => this._hexToRgb(slot && slot.hex))
                .filter(Boolean);
            if (paletteRgbs.length === 0) {
                return { ratio: 0.0, sampled: 1, isNonBlank: true };
            }

            const w = this.drawingCanvas.width;
            const h = this.drawingCanvas.height;
            const data = this.drawCtx.getImageData(0, 0, w, h).data;
            let sampled = 0;
            let matched = 0;
            let firstSample = null;
            let hasMultipleColors = false;

            for (let y = 0; y < h; y += 16) {
                for (let x = 0; x < w; x += 16) {
                    const idx = (y * w + x) * 4;
                    if (data[idx + 3] < 128) continue;
                    const r = data[idx];
                    const g = data[idx + 1];
                    const b = data[idx + 2];
                    // Skip barrier contour outline (#111114)
                    if (Math.abs(r - 17) + Math.abs(g - 17) + Math.abs(b - 20) <= 30) continue;

                    if (!firstSample) {
                        firstSample = [r, g, b];
                    } else if (Math.abs(r - firstSample[0]) + Math.abs(g - firstSample[1]) + Math.abs(b - firstSample[2]) > 25) {
                        hasMultipleColors = true;
                    }

                    sampled++;
                    for (let p = 0; p < paletteRgbs.length; p++) {
                        const pr = paletteRgbs[p][0];
                        const pg = paletteRgbs[p][1];
                        const pb = paletteRgbs[p][2];
                        const diffSq = (r - pr) * (r - pr) + (g - pg) * (g - pg) + (b - pb) * (b - pb);
                        if (diffSq <= 55 * 55) {
                            matched++;
                            break;
                        }
                    }
                }
            }

            return {
                ratio: sampled > 0 ? matched / sampled : 1.0,
                sampled,
                isNonBlank: hasMultipleColors
            };
        },

        formatByteSize(bytes) {
            if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes <= 0) return "";
            if (bytes >= 1024 * 1024) {
                return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
            }
            return `${Math.round(bytes / 1024)} KB`;
        },

        updateFinalSizeBadge(bytes) {
            const sizeLabel = document.getElementById("bmb-final-size-label");
            if (!sizeLabel) return;
            const formatted = this.formatByteSize(bytes);
            if (formatted) {
                sizeLabel.textContent = formatted;
            }
        },

        getEffectiveResolution(tier = this.resolutionTier, delivery = this.deliveryMode) {
            const norm = String(tier || "auto").toUpperCase();
            if (norm === "1K" || norm === "2K" || norm === "4K") return norm;
            const maxDim = Math.max(this.gridWidth || 32, this.gridHeight || 32);
            if (maxDim <= 40) return "2K";
            return delivery === "batch" ? "4K" : "2K";
        },

        updateRenderOptionsUI() {
            const resSelect = document.getElementById("bmb-resolution-tier");
            if (resSelect) resSelect.value = this.resolutionTier || "auto";

            const liveBtn = document.getElementById("bmb-delivery-live-btn");
            const batchBtn = document.getElementById("bmb-delivery-batch-btn");
            if (liveBtn) liveBtn.classList.toggle("active", this.deliveryMode !== "batch");
            if (batchBtn) batchBtn.classList.toggle("active", this.deliveryMode === "batch");

            const resolved = this.getEffectiveResolution(this.resolutionTier, this.deliveryMode);
            const isBatch = this.deliveryMode === "batch";
            const costs = isBatch
                ? { "1K": "~$0.017", "2K": "~$0.025", "4K": "~$0.057" }
                : { "1K": "~$0.034", "2K": "~$0.050–$0.06", "4K": "~$0.113–$0.12" };

            const maxDim = Math.max(this.gridWidth || 32, this.gridHeight || 32);
            let extraHint = "";
            if (isBatch) {
                extraHint = " (50% Off • Async up to 24h)";
            } else if (maxDim > 40 && resolved === "2K") {
                extraHint = " (~15s • Tip: Batch 4K is ~$0.06)";
            } else {
                extraHint = " (~10–25s)";
            }

            const costHint = document.getElementById("bmb-render-cost-hint");
            if (costHint) {
                costHint.textContent = `Resolves to ${resolved} • ${costs[resolved] || "~$0.06"} ${isBatch ? "Batch" : "Live"}${extraHint}`;
            }

            const mainBtn = document.getElementById("bmb-render-live-btn");
            if (mainBtn && !mainBtn.disabled) {
                mainBtn.textContent = isBatch
                    ? `📦 7. Queue Batch Map (${resolved} • 50% Off)`
                    : `✨ 7. Generate Master Map (${resolved} Live)`;
            }
        },

        updateBatchStatusUI() {
            const banner = document.getElementById("bmb-batch-status-banner");
            const textEl = document.getElementById("bmb-batch-status-text");
            const checkBtn = document.getElementById("bmb-check-batch-btn");
            const cancelBtn = document.getElementById("bmb-cancel-batch-btn");
            if (!banner || !textEl) return;

            const status = (this.batchStatus || "none").toLowerCase();
            banner.classList.remove("queued", "running", "failed");

            if (status !== "queued" && status !== "running" && status !== "failed") {
                banner.style.display = "none";
                return;
            }

            banner.style.display = "flex";
            banner.classList.add(status);
            const resSize = this.pendingBatchMeta?.resolved_image_size || "";
            const resSuffix = resSize ? ` (${resSize})` : "";

            if (status === "queued") {
                textEl.textContent = `⏳ Batch job queued${resSuffix}. You can keep editing or close the app; checking automatically.`;
                if (checkBtn) checkBtn.style.display = "inline-block";
                if (cancelBtn) cancelBtn.style.display = "inline-block";
            } else if (status === "running") {
                textEl.textContent = `⚙️ Batch job actively rendering${resSuffix} on Gemini servers...`;
                if (checkBtn) checkBtn.style.display = "inline-block";
                if (cancelBtn) cancelBtn.style.display = "inline-block";
            } else if (status === "failed") {
                textEl.textContent = `⚠️ Batch job failed: ${this.batchError || "Unknown error"}`;
                if (checkBtn) checkBtn.style.display = "none";
                if (cancelBtn) cancelBtn.style.display = "none";
            }
        },

        startBatchPolling() {
            this.stopBatchPolling();
            const st = (this.batchStatus || "none").toLowerCase();
            if (!this.currentMapId || (st !== "queued" && st !== "running")) return;
            this._batchPollTimer = setInterval(() => {
                if (!this.modal || !this.modal.classList.contains("active")) {
                    this.stopBatchPolling();
                    return;
                }
                this.pollBatchStatus(true);
            }, 20000);
        },

        stopBatchPolling() {
            if (this._batchPollTimer) {
                clearInterval(this._batchPollTimer);
                this._batchPollTimer = null;
            }
        },

        _applyFinalPlateToUI({ imageUrl, fileSizeBytes, readAloudText, gridWidth, gridHeight, plateHistory = null }) {
            const finalPanel = document.getElementById("bmb-final-panel");
            this.renderedImageUrl = imageUrl;
            this.inpaintHistoryCount = 0;
            this.inpaintRedoCount = 0;
            if (Array.isArray(plateHistory)) {
                this.plateHistory = plateHistory;
            }
            this.cloudImageUrl = null;
            if (finalPanel) finalPanel.style.display = "flex";

            if (this.underlayImg && imageUrl) {
                this.underlayImg.src = imageUrl;
                this.underlayImg.style.display = "block";
            }
            this.setViewMode("art");
            this.updateInpaintHistoryUI();
            this.renderPlateHistoryUI();
            this.updateCloudSyncUI();

            const gw = gridWidth || this.gridWidth;
            const gh = gridHeight || this.gridHeight;
            const dimsLabel = document.getElementById("bmb-final-dims-label");
            if (dimsLabel) {
                dimsLabel.textContent = `${gw}x${gh} (${gw * this.gridCellSize}x${gh * this.gridCellSize}px)`;
            }
            if (typeof fileSizeBytes === "number" && fileSizeBytes > 0) {
                this.updateFinalSizeBadge(fileSizeBytes);
            }
            const readAloudInput = document.getElementById("bmb-read-aloud-input");
            if (readAloudInput && readAloudText !== undefined) {
                readAloudInput.value = readAloudText || "";
            }

            this.isBlueprintMode = false;
            this.updateStepperNav();
            this.updateWorkflowStepper();
            this.updateSavedMapsCount();
            this.saveActiveDraft();
        },

        async _ensureMapRecord(mapName, scenePrompt) {
            if (this.currentMapId) return true;
            try {
                const createRes = await fetch(`/api/campaigns/${this.campaignId}/battle-maps`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        name: mapName,
                        grid_width: this.gridWidth,
                        grid_height: this.gridHeight,
                        grid_cell_size: this.gridCellSize,
                        art_style: this.artStyle,
                        environment_type: this.environmentType || "outdoor",
                        scene_prompt: scenePrompt,
                        palette_tags: this.palette,
                        scene_stamps: this.sceneStamps || [],
                        custom_stamps: this.customStamps || []
                    })
                });
                if (!createRes.ok) throw new Error("Failed to create battle map record");
                const created = await createRes.json();
                this.currentMapId = created.id;
                localStorage.setItem(`bmb_last_map_${this.campaignId}`, created.id);
                return true;
            } catch (err) {
                alert(`Failed to initialize battle map: ${err.message}`);
                return false;
            }
        },

        _buildRenderPayload(scenePrompt) {
            return {
                sketch_data_url: this.exportCleanBlueprintBase64(),
                scene_prompt: scenePrompt,
                art_style: this.artStyle,
                palette_tags: this.palette,
                stamps_data: this.stamps,
                scene_stamps: this.sceneStamps || [],
                custom_stamps: this.customStamps || [],
                atmosphere: this.atmosphere,
                environment_type: this.environmentType,
                elevation_data: this.elevationData,
                render_mode: "single_master",
                strict_elevation_chokes: this.strictElevationChokes,
                resolution_tier: this.resolutionTier || "auto"
            };
        },

        _confirmPaletteAlignment() {
            const alignment = this.getCanvasPaletteMatchRatio();
            if (alignment.isNonBlank && alignment.sampled > 0 && alignment.ratio < 0.35) {
                return confirm(
                    "Warning: Your painted blueprint colors do not match your current sidebar palette slots (the palette may have been reset or changed).\n\n" +
                    "Rendering now may cause mismatched terrain. Click OK to render anyway, or Cancel to fix your palette first."
                );
            }
            return true;
        },

        async renderLiveCandidates() {
            const scenePrompt = document.getElementById("bmb-scene-prompt").value.trim();
            const mapName = document.getElementById("bmb-map-name").value.trim() || "New Battle Map";

            if (!this._confirmPaletteAlignment()) return;
            if (!(await this._ensureMapRecord(mapName, scenePrompt))) return;

            const renderBtn = document.getElementById("bmb-render-live-btn");
            const spinner = document.getElementById("bmb-render-spinner");
            const spinnerText = document.getElementById("bmb-render-spinnerText");
            if (renderBtn) renderBtn.disabled = true;
            if (spinner) spinner.style.display = "flex";
            if (spinnerText) {
                const resolved = this.getEffectiveResolution(this.resolutionTier, "live");
                spinnerText.textContent = `Synthesizing ${resolved} lossless master plate...`;
            }

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/render-live`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(this._buildRenderPayload(scenePrompt))
                });

                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || "Generation failed");
                }

                if (data.billing_required) {
                    alert(`Notice: ${data.message}`);
                }

                this.stopBatchPolling();
                this.batchStatus = "none";
                this.batchError = null;
                this.pendingBatchMeta = null;
                this.updateBatchStatusUI();

                if (data.candidates && data.candidates.length > 0) {
                    this.candidateImages = data.candidates;
                    await this.selectCandidate(data.candidates[0]);
                }

            } catch (err) {
                console.error("Battle map generation error:", err);
                alert(`Error generating battle map: ${err.message}`);
            } finally {
                if (renderBtn) renderBtn.disabled = false;
                if (spinner) spinner.style.display = "none";
                this.updateRenderOptionsUI();
            }
        },

        async submitBatchRender() {
            const scenePrompt = document.getElementById("bmb-scene-prompt").value.trim();
            const mapName = document.getElementById("bmb-map-name").value.trim() || "New Battle Map";

            if (!this._confirmPaletteAlignment()) return;
            if (!(await this._ensureMapRecord(mapName, scenePrompt))) return;

            const renderBtn = document.getElementById("bmb-render-live-btn");
            const spinner = document.getElementById("bmb-render-spinner");
            const spinnerText = document.getElementById("bmb-render-spinnerText");
            if (renderBtn) renderBtn.disabled = true;
            if (spinner) spinner.style.display = "flex";
            if (spinnerText) {
                const resolved = this.getEffectiveResolution(this.resolutionTier, "batch");
                spinnerText.textContent = `Submitting ${resolved} Batch Queue job (50% off)...`;
            }

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/render-batch`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(this._buildRenderPayload(scenePrompt))
                });
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || "Batch submission failed");
                }
                if (data.billing_required) {
                    alert(`Notice: ${data.message}`);
                    return;
                }
                this.batchJobId = data.batch_job_id || null;
                this.batchStatus = data.batch_status || "queued";
                this.batchError = null;
                this.pendingBatchMeta = { resolved_image_size: data.resolved_image_size };
                this.updateBatchStatusUI();
                this.startBatchPolling();
                this.updateSavedMapsCount();
            } catch (err) {
                console.error("Battle map batch submission error:", err);
                alert(`Error queuing batch battle map: ${err.message}`);
            } finally {
                if (renderBtn) renderBtn.disabled = false;
                if (spinner) spinner.style.display = "none";
                this.updateRenderOptionsUI();
            }
        },

        async pollBatchStatus(silent = false) {
            if (!this.currentMapId || !this.campaignId) return;
            const checkBtn = document.getElementById("bmb-check-batch-btn");
            if (!silent && checkBtn) {
                checkBtn.disabled = true;
                checkBtn.textContent = "⏳ Checking...";
            }
            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/batch-status`);
                const data = await res.json();
                if (!res.ok) {
                    throw new Error(data.detail || `Server returned ${res.status}`);
                }

                this.batchJobId = data.batch_job_id || this.batchJobId;
                this.batchStatus = data.batch_status || "none";
                this.batchError = data.batch_error || null;
                this.pendingBatchMeta = data.pending_batch_meta || null;

                if (this.batchStatus === "completed") {
                    this.stopBatchPolling();
                    this.updateBatchStatusUI();
                    if (data.image_url) {
                        this._applyFinalPlateToUI({
                            imageUrl: data.image_url,
                            fileSizeBytes: data.file_size_bytes,
                            readAloudText: data.read_aloud_text,
                            plateHistory: data.plate_history,
                        });
                    }
                    if (!silent) {
                        alert("✨ Batch battle map completed and loaded!");
                    }
                } else if (this.batchStatus === "failed" || this.batchStatus === "cancelled" || this.batchStatus === "none") {
                    this.stopBatchPolling();
                    this.updateBatchStatusUI();
                    this.updateSavedMapsCount();
                    if (!silent && this.batchStatus === "failed") {
                        alert(`Batch job failed: ${this.batchError || data.message}`);
                    }
                } else {
                    this.updateBatchStatusUI();
                    if (!silent) {
                        alert(data.message || `Batch status: ${this.batchStatus}`);
                    }
                }
            } catch (err) {
                if (!silent) {
                    alert(`Failed to check batch status: ${err.message}`);
                }
            } finally {
                if (!silent && checkBtn) {
                    checkBtn.disabled = false;
                    checkBtn.textContent = "🔄 Check Status";
                }
            }
        },

        async cancelBatchRender() {
            if (!this.currentMapId || !this.campaignId) return;
            if (!confirm("Cancel the queued Gemini Batch job for this battle map?")) return;
            const cancelBtn = document.getElementById("bmb-cancel-batch-btn");
            if (cancelBtn) cancelBtn.disabled = true;
            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/cancel-batch`, {
                    method: "POST"
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || "Cancel failed");
                this.stopBatchPolling();
                this.batchStatus = data.batch_status || "cancelled";
                this.pendingBatchMeta = null;
                this.batchError = null;
                this.updateBatchStatusUI();
                this.updateSavedMapsCount();
            } catch (err) {
                alert(`Error cancelling batch job: ${err.message}`);
            } finally {
                if (cancelBtn) cancelBtn.disabled = false;
            }
        },

        renderCandidateCards(candidates) {
            const section = document.getElementById("bmb-candidates-section");
            const grid = document.getElementById("bmb-candidates-grid");
            if (!section || !grid) return;

            section.style.display = "block";
            grid.innerHTML = "";
            this.candidateImages = candidates;
            this.isBlueprintMode = false;
            this.updateStepperNav();

            candidates.forEach((url, idx) => {
                const card = document.createElement("div");
                card.className = "bmb-candidate-card";
                card.title = `Candidate Option ${idx + 1} - Click to inspect larger or select`;
                card.innerHTML = `
                    <img src="${url}" alt="Candidate ${idx + 1}">
                    <span class="bmb-card-enlarge-badge">🔍 Inspect</span>
                `;

                card.addEventListener("click", () => {
                    document.querySelectorAll(".bmb-candidate-card").forEach(c => c.classList.remove("selected"));
                    card.classList.add("selected");
                    this.openCandidateLightbox(idx);
                });

                grid.appendChild(card);
            });
        },

        openCandidateLightbox(index = 0) {
            if (!this.candidateImages || this.candidateImages.length === 0) return;
            const modal = document.getElementById("bmb-candidate-lightbox-modal");
            const img = document.getElementById("bmb-lightbox-img");
            const label = document.getElementById("bmb-lightbox-index-label");
            const dimInfo = document.getElementById("bmb-lightbox-dim-info");
            if (!modal || !img) return;

            this.activeLightboxIndex = Math.max(0, Math.min(this.candidateImages.length - 1, index));
            const currentUrl = this.candidateImages[this.activeLightboxIndex];

            img.src = currentUrl;
            if (label) label.textContent = `Candidate Option ${this.activeLightboxIndex + 1} of ${this.candidateImages.length}`;
            if (dimInfo) {
                dimInfo.textContent = `Encounter Grid: ${this.gridWidth}x${this.gridHeight} cells (${this.gridWidth * 5}ft x ${this.gridHeight * 5}ft) • ${this.artStyle.replace(/_/g, ' ')} • ${this.atmosphere.replace(/_/g, ' ')}`;
            }

            modal.classList.add("active");
            modal.style.display = "flex";
        },

        closeCandidateLightbox() {
            const modal = document.getElementById("bmb-candidate-lightbox-modal");
            if (modal) {
                modal.classList.remove("active");
                modal.style.display = "none";
            }
        },

        prevLightboxCandidate() {
            if (!this.candidateImages || this.candidateImages.length === 0) return;
            const newIndex = (this.activeLightboxIndex - 1 + this.candidateImages.length) % this.candidateImages.length;
            this.openCandidateLightbox(newIndex);
        },

        nextLightboxCandidate() {
            if (!this.candidateImages || this.candidateImages.length === 0) return;
            const newIndex = (this.activeLightboxIndex + 1) % this.candidateImages.length;
            this.openCandidateLightbox(newIndex);
        },

        selectFromLightbox() {
            if (!this.candidateImages || this.candidateImages.length === 0) return;
            const selectedUrl = this.candidateImages[this.activeLightboxIndex];

            const cards = document.querySelectorAll(".bmb-candidate-card");
            if (cards && cards[this.activeLightboxIndex]) {
                cards.forEach(c => c.classList.remove("selected"));
                cards[this.activeLightboxIndex].classList.add("selected");
            }

            this.closeCandidateLightbox();
            this.selectCandidate(selectedUrl);
        },

        async selectCandidate(candidateUrl) {
            const finalPanel = document.getElementById("bmb-final-panel");
            const spinner = document.getElementById("bmb-render-spinner");
            const spinnerText = spinner ? spinner.querySelector("span") : null;

            if (spinner) {
                spinner.style.display = "flex";
                if (spinnerText) spinnerText.textContent = "Forging full-resolution master battle map with AI micro-details (70 PPI VTT pitch)...";
            }
            if (finalPanel) finalPanel.style.display = "none";

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/select-candidate`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        candidate_url: candidateUrl,
                        atmosphere: this.atmosphere,
                        environment_type: this.environmentType
                    })
                });

                if (!res.ok) throw new Error("Failed to process selected candidate");
                const data = await res.json();

                this._applyFinalPlateToUI({
                    imageUrl: data.image_url,
                    fileSizeBytes: data.file_size_bytes,
                    readAloudText: data.read_aloud_text,
                    plateHistory: data.plate_history,
                });
            } catch (err) {
                console.error("Master plate synthesis error:", err);
                alert(`Error synthesizing master plate: ${err.message}`);
            } finally {
                if (spinner) {
                    spinner.style.display = "none";
                    if (spinnerText) spinnerText.textContent = "Synthesizing full-resolution master plate...";
                }
            }
        },

        _escapeHtml(str) {
            return String(str ?? "")
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#39;");
        },

        renderPlateHistoryUI() {
            const section = document.getElementById("bmb-plate-history-section");
            const list = document.getElementById("bmb-plate-history-list");
            const countEl = document.getElementById("bmb-plate-history-count");
            const pruneBtn = document.getElementById("bmb-save-prune-map-btn");
            const hist = Array.isArray(this.plateHistory) ? this.plateHistory : [];
            const inpaintTotal = (this.inpaintHistoryCount || 0) + (this.inpaintRedoCount || 0);
            const prunableCount = hist.length + inpaintTotal;

            if (countEl) countEl.textContent = String(hist.length);
            if (section) section.style.display = hist.length > 0 ? "flex" : "none";

            if (list) {
                list.innerHTML = "";
                hist.forEach((entry, idx) => {
                    if (!entry || !entry.image_url) return;
                    const item = document.createElement("button");
                    item.type = "button";
                    item.className = "bmb-plate-hist-item";
                    const thumbSrc = entry.thumbnail_url || entry.image_url;
                    const labelText = entry.label || `Render ${idx + 1}`;
                    const timeTag = (entry.created_at || "").replace(" UTC", "");
                    const mbTag = entry.disk_bytes ? ` (${(entry.disk_bytes / (1024 * 1024)).toFixed(1)} MB)` : "";
                    item.title = `Roll back to ${labelText}${timeTag ? " • " + timeTag : ""}${mbTag}`;
                    item.innerHTML = `
                        <img class="bmb-plate-hist-thumb" src="${this._escapeHtml(thumbSrc)}" alt="${this._escapeHtml(labelText)}">
                        <span class="bmb-plate-hist-meta">${this._escapeHtml(labelText)}</span>
                    `;
                    item.addEventListener("click", () => this.restorePlateFromHistory(entry.image_url));
                    list.appendChild(item);
                });
            }

            if (pruneBtn) {
                pruneBtn.textContent = prunableCount > 0
                    ? `🧹 Save & Prune (${prunableCount})`
                    : "🧹 Save & Prune Old Renders";
            }
        },

        async restorePlateFromHistory(imageUrl) {
            if (!this.currentMapId || !this.campaignId || !imageUrl) return;
            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/select-plate`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ image_url: imageUrl })
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || "Failed to switch plate");

                this._applyUpdatedPlateUrl(data.image_url);
                this.plateHistory = Array.isArray(data.plate_history) ? data.plate_history : [];
                this.inpaintHistoryCount = data.inpaint_history_count || 0;
                this.inpaintRedoCount = data.inpaint_redo_count || 0;
                if (data.export_webp_bytes) {
                    this.updateFinalSizeBadge(data.export_webp_bytes);
                }
                this.renderPlateHistoryUI();
                this.updateInpaintHistoryUI();
                this.setViewMode("art");
                this.saveActiveDraft();
            } catch (err) {
                console.error("Plate rollback error:", err);
                alert(`Failed to roll back plate: ${err.message}`);
            }
        },

        async saveMap(opts = {}) {
            const silent = Boolean(opts && opts.silent);
            if (!this.currentMapId) {
                alert("Please generate or select a battle map first.");
                return false;
            }

            const mapName = document.getElementById("bmb-map-name").value.trim() || "Untitled Battle Map";
            const scenePrompt = document.getElementById("bmb-scene-prompt").value.trim();
            const readAloud = document.getElementById("bmb-read-aloud-input") ? document.getElementById("bmb-read-aloud-input").value.trim() : "";
            const prepCardSelect = document.getElementById("bmb-link-prep-card-select");
            const prepCardId = prepCardSelect ? prepCardSelect.value : "";
            this.currentPrepCardId = prepCardId || null;

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}`, {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        name: mapName,
                        environment_type: this.environmentType || "outdoor",
                        scene_prompt: scenePrompt,
                        read_aloud_text: readAloud,
                        prep_card_id: prepCardId,
                        palette_tags: this.palette,
                        stamps_data: this.stamps,
                        scene_stamps: this.sceneStamps || [],
                        custom_stamps: this.customStamps || [],
                        sketch_data_url: this.exportCleanBlueprintBase64()
                    })
                });

                if (!res.ok) throw new Error("Failed to save battle map");
                const saved = await res.json().catch(() => null);
                if (saved && Array.isArray(saved.plate_history)) {
                    this.plateHistory = saved.plate_history;
                    this.renderPlateHistoryUI();
                }
                if (!silent) {
                    alert(`Battle Map '${mapName}' successfully saved to campaign!`);
                }
                this.updateSavedMapsCount();
                if (typeof window.refreshPrepCardsBattleMaps === "function") {
                    window.refreshPrepCardsBattleMaps();
                }
                return true;

            } catch (err) {
                console.error("Save battle map error:", err);
                alert(`Error saving battle map: ${err.message}`);
                return false;
            }
        },

        async saveAndPruneMap() {
            if (!this.currentMapId) {
                alert("Please generate or select a battle map first.");
                return;
            }
            const pastCount = Array.isArray(this.plateHistory) ? this.plateHistory.length : 0;
            const inpaintCount = (this.inpaintHistoryCount || 0) + (this.inpaintRedoCount || 0);
            const totalDiskBytes = (this.plateHistory || []).reduce((acc, item) => acc + (item?.disk_bytes || 0), 0);
            const mbNote = totalDiskBytes > 0 ? ` (~${(totalDiskBytes / (1024 * 1024)).toFixed(1)} MB tracked)` : "";
            const confirmMsg = (pastCount + inpaintCount) > 0
                ? `Save this battle map and permanently delete ${pastCount} past render(s) and ${inpaintCount} inpaint snapshot(s)${mbNote} for this map from disk?\n\nOnly your current active plate will be kept locally.`
                : "Save this battle map and clear any stale local iteration files for this map?";
            if (!confirm(confirmMsg)) return;

            const ok = await this.saveMap({ silent: true });
            if (!ok) return;

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}/prune-iterations`, {
                    method: "POST"
                });
                const data = await res.json();
                if (!res.ok) throw new Error(data.detail || "Failed to prune iterations");

                this.plateHistory = Array.isArray(data.plate_history) ? data.plate_history : [];
                this.inpaintHistoryCount = data.inpaint_history_count || 0;
                this.inpaintRedoCount = data.inpaint_redo_count || 0;
                this.renderPlateHistoryUI();
                this.updateInpaintHistoryUI();
                this.saveActiveDraft();
                const mapName = document.getElementById("bmb-map-name")?.value.trim() || "Battle Map";
                alert(`Battle Map '${mapName}' saved!\n${data.message}`);
            } catch (err) {
                console.error("Prune iterations error:", err);
                alert(`Map was saved, but pruning old renders failed: ${err.message}`);
            }
        },

        backToSketch() {
            this.setViewMode("blueprint");
        },

        showRenderedPlate() {
            const plateUrl = this.renderedImageUrl || (this.candidateImages && this.candidateImages.length > 0 ? this.candidateImages[0] : null);
            if (plateUrl && this.underlayImg) {
                this.underlayImg.src = plateUrl;
            }
            this.setViewMode("art");
        },

        setViewMode(mode = "blueprint") {
            this.viewMode = mode;
            const artBtn = document.getElementById("bmb-view-art-btn");
            const bpBtn = document.getElementById("bmb-view-blueprint-btn");
            const cmpBtn = document.getElementById("bmb-view-compare-btn");
            const maskBtn = document.getElementById("bmb-view-mask-btn");
            const opWrapper = document.getElementById("bmb-opacity-control-wrapper");
            const opSlider = document.getElementById("bmb-opacity-slider");
            const opVal = document.getElementById("bmb-opacity-value");

            if (artBtn) artBtn.classList.toggle("active", mode === "art");
            if (bpBtn) bpBtn.classList.toggle("active", mode === "blueprint");
            if (cmpBtn) cmpBtn.classList.toggle("active", mode === "compare");
            if (maskBtn) maskBtn.classList.toggle("active", mode === "mask");

            const hasPlate = Boolean(this.renderedImageUrl || (this.candidateImages && this.candidateImages.length > 0));

            // Reset canvas filters and overlay states
            if (this.drawingCanvas) this.drawingCanvas.style.filter = "none";
            if (this.stampCanvas) {
                this.stampCanvas.style.display = "block";
                this.stampCanvas.style.opacity = "1";
            }
            const showGridCheckbox = document.getElementById("bmb-toggle-grid");
            const gridVisible = showGridCheckbox ? showGridCheckbox.checked : true;
            if (this.gridCanvas) this.gridCanvas.style.display = gridVisible ? "block" : "none";

            if (mode === "art") {
                if (this.underlayImg && hasPlate) {
                    this.underlayImg.style.display = "block";
                }
                if (this.drawingCanvas) {
                    this.drawingCanvas.style.opacity = "0";
                }
                if (this.stampCanvas) {
                    this.stampCanvas.style.display = "none";
                }
                if (opWrapper) opWrapper.style.display = "none";
                this.isBlueprintMode = false;
            } else if (mode === "blueprint") {
                if (this.underlayImg) {
                    this.underlayImg.style.display = "none";
                }
                if (this.drawingCanvas) {
                    this.drawingCanvas.style.opacity = "1";
                }
                if (opWrapper) opWrapper.style.display = "none";
                this.isBlueprintMode = true;
            } else if (mode === "compare") {
                if (this.underlayImg && hasPlate) {
                    this.underlayImg.style.display = "block";
                }
                if (opWrapper) opWrapper.style.display = "flex";
                if (opSlider && opSlider.value === "0") {
                    opSlider.value = "50";
                    if (opVal) opVal.textContent = "50%";
                }
                const blend = opSlider ? parseInt(opSlider.value, 10) / 100 : 0.5;
                if (this.drawingCanvas) {
                    this.drawingCanvas.style.opacity = blend.toString();
                }
                if (this.stampCanvas) {
                    this.stampCanvas.style.opacity = blend.toString();
                }
                this.isBlueprintMode = false;
            } else if (mode === "mask") {
                // Diagnostic Conditioning Mask Preview (Terrain + Walls only, softened, stamps & grid hidden)
                if (this.underlayImg) this.underlayImg.style.display = "none";
                if (this.stampCanvas) this.stampCanvas.style.display = "none";
                if (this.gridCanvas) this.gridCanvas.style.display = "none";
                if (opWrapper) opWrapper.style.display = "none";
                if (this.drawingCanvas) {
                    this.drawingCanvas.style.opacity = "1";
                    this.drawingCanvas.style.filter = "blur(1.5px)";
                }
                this.isBlueprintMode = true;
            }
            this.updateStepperNav();
            this.updateInpaintHistoryUI();
        },

        // --- Cartographer Co-Pilot Drawer ---

        openArtistChatDrawer() {
            const drawer = document.getElementById("bmb-artist-chat-drawer");
            if (!drawer) return;
            drawer.classList.add("active");

            const msgContainer = document.getElementById("bmb-chat-messages");
            if (msgContainer && msgContainer.children.length === 0) {
                const mapName = document.getElementById("bmb-map-name")?.value.trim() || "Untitled Map";
                const slotCount = Object.keys(this.palette || {}).length;
                const stampCount = (this.stamps || []).length;

                this.appendDrawerMessage(
                    "agent",
                    `Greetings GM! I am **The Artist**, your Pre-Render Cartographer Auditor for **"${mapName}"** (${this.gridWidth}x${this.gridHeight} • ${this.atmosphere.replace(/_/g, ' ')} • ${slotCount} swatches • ${stampCount} stamps).\n\n` +
                    `Click **🔍 Audit Prompt & Mask** above so I can inspect your scene description, palette, stamps, and painted mask and ask 2–3 probing questions before you render — or tell me what specific feature you'd like to adjust below!`
                );
            }

            const input = document.getElementById("bmb-chat-input");
            if (input) setTimeout(() => input.focus(), 200);
        },

        closeArtistChatDrawer() {
            const drawer = document.getElementById("bmb-artist-chat-drawer");
            if (drawer) drawer.classList.remove("active");
        },

        appendDrawerMessage(sender, text, proposalData = null) {
            const container = document.getElementById("bmb-chat-messages");
            if (!container) return;

            const bubble = document.createElement("div");
            bubble.className = `bmb-drawer-bubble ${sender}`;

            const textDiv = document.createElement("div");
            textDiv.className = "bmb-drawer-bubble-text";

            let formatted = text
                .replace(/\*\*(.*?)\*\*/g, '<b>$1</b>')
                .replace(/\*(.*?)\*/g, '<i>$1</i>')
                .replace(/`([^`]+)`/g, '<code>$1</code>')
                .replace(/\n\n/g, '<br><br>')
                .replace(/\n/g, '<br>');

            textDiv.innerHTML = formatted;

            if (proposalData) {
                const card = document.createElement("div");
                card.className = "bmb-proposal-card";
                const currentPrompt = (document.getElementById("bmb-scene-prompt")?.value || "").trim();
                const nextPrompt = (proposalData.scene_prompt || "").trim();
                const promptChanged = Boolean(nextPrompt && nextPrompt !== currentPrompt);

                const diffLines = [];
                if (promptChanged) {
                    diffLines.push(`<div class="bmb-proposal-diff-item"><b>Scene (Updated):</b> ${this._escapeHtml(nextPrompt)}</div>`);
                } else {
                    diffLines.push(`<div class="bmb-proposal-diff-item muted"><b>Scene:</b> unchanged</div>`);
                }

                const paletteUpdates = (proposalData.palette_updates && typeof proposalData.palette_updates === "object")
                    ? Object.entries(proposalData.palette_updates)
                    : [];
                for (const [slotKey, val] of paletteUpdates) {
                    if (val && typeof val === "object") {
                        const slotLabel = val.name || slotKey;
                        const slotDesc = val.desc || "";
                        diffLines.push(`<div class="bmb-proposal-diff-item"><b>${this._escapeHtml(slotLabel)}:</b> ${this._escapeHtml(slotDesc)}</div>`);
                    }
                }

                const stampUpdates = (proposalData.stamp_directives && typeof proposalData.stamp_directives === "object")
                    ? Object.entries(proposalData.stamp_directives)
                    : [];
                for (const [stKey, stDir] of stampUpdates) {
                    diffLines.push(`<div class="bmb-proposal-diff-item"><b>${this._escapeHtml(stKey)}:</b> ${this._escapeHtml(stDir)}</div>`);
                }

                card.innerHTML = `
                    <div class="bmb-proposal-header">✨ Cartographer Patch Ready (${paletteUpdates.length} slot${paletteUpdates.length === 1 ? "" : "s"}, ${stampUpdates.length} stamp${stampUpdates.length === 1 ? "" : "s"}${promptChanged ? ", Scene" : ""})</div>
                    <div class="bmb-proposal-diff-list">
                        ${diffLines.join("")}
                    </div>
                    <div style="display: flex; gap: 8px;">
                        <button type="button" class="bmb-proposal-apply-btn" title="Updates your Scene Description, active palette brush descriptions, and placed stamp directives on the map without starting image generation yet." style="flex: 1; background: #0284c7; color: #fff; border: none; border-radius: 4px; padding: 7px; font-size: 0.75rem; font-weight: bold; cursor: pointer;">✨ Apply to Map</button>
                        <button type="button" class="bmb-proposal-apply-gen-btn" title="Applies all proposed Scene, brush, and stamp descriptors to your map, closes this drawer, and immediately starts full-resolution master map generation." style="flex: 1; background: #ea580c; color: #fff; border: none; border-radius: 4px; padding: 7px; font-size: 0.75rem; font-weight: bold; cursor: pointer;">🚀 Apply &amp; Generate</button>
                    </div>
                `;
                const applyBtn = card.querySelector(".bmb-proposal-apply-btn");
                const applyGenBtn = card.querySelector(".bmb-proposal-apply-gen-btn");

                applyBtn.addEventListener("click", () => {
                    this.applyMapEnrichment(proposalData);
                    applyBtn.disabled = true;
                    applyBtn.textContent = "✓ Applied to Map!";
                    applyBtn.style.background = "#15803d";
                });

                applyGenBtn.addEventListener("click", () => {
                    this.applyMapEnrichment(proposalData);
                    this.closeArtistChatDrawer();
                    this.renderLiveCandidates();
                });

                textDiv.appendChild(card);
            }

            bubble.appendChild(textDiv);
            container.appendChild(bubble);
            container.scrollTop = container.scrollHeight;
        },

        async runCopilotAudit({ focusAction = "audit_ambiguities", userMessage = "", displayUserText = "" } = {}) {
            const scenePrompt = document.getElementById("bmb-scene-prompt")?.value.trim() || "";
            if (!Array.isArray(this.copilotHistory)) this.copilotHistory = [];

            if (displayUserText) {
                this.appendDrawerMessage("user", displayUserText);
                this.copilotHistory.push({ role: "user", content: displayUserText });
            } else if (userMessage) {
                this.appendDrawerMessage("user", userMessage);
                this.copilotHistory.push({ role: "user", content: userMessage });
            }

            const thinkingId = "bmb-drawer-thinking";
            const container = document.getElementById("bmb-chat-messages");
            if (container) {
                document.getElementById(thinkingId)?.remove();
                const thinking = document.createElement("div");
                thinking.id = thinkingId;
                thinking.className = "bmb-drawer-bubble agent";
                thinking.innerHTML = `<div class="bmb-drawer-bubble-text"><i>The Artist is auditing your prompt, palette, stamps, and painted mask...</i></div>`;
                container.appendChild(thinking);
                container.scrollTop = container.scrollHeight;
            }

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/copilot-audit`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        scene_prompt: scenePrompt,
                        palette_tags: this.palette,
                        stamps_data: this.stamps,
                        scene_stamps: this.sceneStamps || [],
                        custom_stamps: this.customStamps || [],
                        sketch_data_url: (this.drawingCanvas && this.drawingCanvas.width > 0) ? this.exportCleanBlueprintBase64() : null,
                        grid_width: this.gridWidth || 32,
                        grid_height: this.gridHeight || 32,
                        environment_type: this.environmentType || "outdoor",
                        atmosphere: this.atmosphere || "daylight",
                        art_style: this.artStyle || "inked_watercolor",
                        focus_action: focusAction,
                        user_message: userMessage,
                        chat_history: this.copilotHistory.slice(-8)
                    })
                });

                document.getElementById(thinkingId)?.remove();
                if (!res.ok) throw new Error("Failed to audit battle map");
                const data = await res.json();
                const reply = data.reply || "Here are my diagnostic observations:";
                this.copilotHistory.push({ role: "assistant", content: reply });
                if (this.copilotHistory.length > 20) this.copilotHistory = this.copilotHistory.slice(-20);

                this.appendDrawerMessage("agent", reply, data.proposal || null);
                this.updateWorkflowStepper({ copilotUsed: true });
            } catch (err) {
                document.getElementById(thinkingId)?.remove();
                console.error("Co-pilot audit error:", err);
                this.appendDrawerMessage("agent", `Apologies GM, I encountered an issue: ${err.message}`);
            }
        },

        async handleDrawerChatSubmit() {
            const input = document.getElementById("bmb-chat-input");
            if (!input) return;
            const text = input.value.trim();
            if (!text) return;

            input.value = "";
            input.style.height = "auto";
            await this.runCopilotAudit({ focusAction: "chat", userMessage: text });
        },

        async handleDrawerChipClick(action) {
            if (!action) return;
            const chipLabels = {
                audit_ambiguities: "Please audit my scene prompt, palette, stamps, and painted mask and ask 2–3 probing questions about potential generation pitfalls.",
                probe_stamps: "Please check my placed stamp scale, density, and entrance/secret directives for crowding or trail conflicts.",
                probe_terrain: "Please check my terrain slot clarity, elevation chokepoints, and painted boundaries.",
                propose_patch: "Please build a surgical Apply-to-Map patch from our conversation notes."
            };
            await this.runCopilotAudit({
                focusAction: action || "audit_ambiguities",
                userMessage: chipLabels[action] || "",
                displayUserText: chipLabels[action] || "Audit my battle map."
            });
        },

        applyMapEnrichment(data) {
            if (!data) return;
            if (this.drawCtx && this.drawingCanvas && this.drawingCanvas.width > 0) {
                this.pushHistory();
            }

            // 1. Scene prompt
            if (data.scene_prompt) {
                const promptInput = document.getElementById("bmb-scene-prompt");
                if (promptInput) promptInput.value = data.scene_prompt;
            }

            // 2. Palette slots
            if (data.palette_updates && typeof data.palette_updates === "object") {
                for (const [k, v] of Object.entries(data.palette_updates)) {
                    if (typeof v !== "object" || !v) continue;
                    if (this.palette[k]) {
                        if (v.desc) this.palette[k].desc = v.desc;
                        if (v.name) this.palette[k].name = v.name;
                    } else if (/^#[0-9A-F]{6}$/i.test(v.hex || "")) {
                        this.palette[k] = {
                            hex: v.hex.toUpperCase(),
                            name: v.name || "Custom Terrain",
                            desc: v.desc || "Custom terrain surface texture",
                            is_impassable: Boolean(v.is_impassable),
                            elevation_tier: v.elevation_tier || "flat"
                        };
                    }
                }
                this.renderPaletteSwatches();
                const swatches = document.getElementById("bmb-palette-swatches");
                if (swatches) {
                    swatches.classList.add("bmb-palette-pulsing");
                    setTimeout(() => swatches.classList.remove("bmb-palette-pulsing"), 1200);
                }
            }

            // 3. Stamps (placed stamps + per-map scene stamps)
            if (data.stamp_directives && typeof data.stamp_directives === "object") {
                for (const [stType, directive] of Object.entries(data.stamp_directives)) {
                    const normType = stType.toLowerCase();
                    for (const s of this.stamps) {
                        if (String(s.type).toLowerCase() === normType) {
                            s.directive = directive;
                        }
                    }
                    if (Array.isArray(this.sceneStamps)) {
                        for (const ss of this.sceneStamps) {
                            if (String(ss.type).toLowerCase() === normType) {
                                ss.directive = directive;
                            }
                        }
                    }
                    if (Array.isArray(this.customStamps)) {
                        for (const cs of this.customStamps) {
                            if (String(cs.type).toLowerCase() === normType) {
                                cs.directive = directive;
                            }
                        }
                    }
                }
                this.renderStampButtons();
                this.redrawStamps();
                this.updateStampSelectionUI();
            }

            this.updateWorkflowStepper({ copilotUsed: true, polished: true });

            // Autosave draft
            this.saveActiveDraft();
        },

        onWheel(e) {
            if (!this.viewport) return;
            e.preventDefault();
            const factor = e.deltaY < 0 ? 1.15 : 0.87;
            this.setZoom(this.zoomLevel * factor, e.clientX, e.clientY);
        },

        onPanMove(e) {
            if (!this.isPanning) return;
            const dx = e.clientX - this.panStartX;
            const dy = e.clientY - this.panStartY;
            this.panX += dx;
            this.panY += dy;
            this.panStartX = e.clientX;
            this.panStartY = e.clientY;
            this.applyCanvasTransform();
        },

        endPan() {
            this.isPanning = false;
            if (this.viewport) this.viewport.classList.remove("is-panning");
        },

        setZoom(newZoom, mouseScreenX = null, mouseScreenY = null) {
            const clamped = Math.max(0.4, Math.min(4.0, newZoom));
            const oldZoom = this.zoomLevel;

            if (mouseScreenX !== null && mouseScreenY !== null && this.viewport) {
                const vpRect = this.viewport.getBoundingClientRect();
                const centerOffsetX = mouseScreenX - (vpRect.left + vpRect.width / 2);
                const centerOffsetY = mouseScreenY - (vpRect.top + vpRect.height / 2);
                this.panX = centerOffsetX - (centerOffsetX - this.panX) * (clamped / oldZoom);
                this.panY = centerOffsetY - (centerOffsetY - this.panY) * (clamped / oldZoom);
            }

            this.zoomLevel = clamped;
            this.applyCanvasTransform();
            this.updateZoomBadge();
        },

        applyCanvasTransform() {
            if (!this.canvasWrapper) return;
            this.canvasWrapper.style.transform = `translate(${Math.round(this.panX)}px, ${Math.round(this.panY)}px) scale(${this.zoomLevel.toFixed(3)})`;
        },

        updateZoomBadge() {
            const badge = document.getElementById("bmb-zoom-reset-btn");
            if (badge) {
                badge.textContent = `${Math.round(this.zoomLevel * 100)}%`;
            }
        },

        resetView() {
            this.zoomLevel = 1.0;
            this.panX = 0;
            this.panY = 0;
            this.applyCanvasTransform();
            this.updateZoomBadge();
        },

        resetPan() {
            this.panX = 0;
            this.panY = 0;
            this.applyCanvasTransform();
        },

        toggleBlueprintMode() {
            if (this.isBlueprintMode) {
                this.showRenderedPlate();
            } else {
                this.backToSketch();
            }
        },

        updateStepperNav() {
            const sideBtn = document.getElementById("bmb-sidebar-back-to-sketch-btn");
            const floatBtn = document.getElementById("bmb-floating-back-to-sketch-btn");
            const hasGeneratedPlate = Boolean(this.renderedImageUrl);
            const hasCandidates = Boolean(this.candidateImages && this.candidateImages.length > 0);

            if (!hasGeneratedPlate && !hasCandidates) {
                if (sideBtn) sideBtn.style.display = "none";
                if (floatBtn) floatBtn.style.display = "none";
                return;
            }

            if (sideBtn) sideBtn.style.display = "block";
            if (floatBtn) floatBtn.style.display = "inline-block";

            if (this.isBlueprintMode) {
                if (sideBtn) sideBtn.innerHTML = "👁️ View Rendered Plate";
                if (floatBtn) floatBtn.innerHTML = "👁️ View Plate";
            } else {
                if (sideBtn) sideBtn.innerHTML = "↩ Back to Blueprint Sketch";
                if (floatBtn) floatBtn.innerHTML = "↩ Edit Blueprint";
            }
        },

        showBackToSketchControls() {
            this.updateStepperNav();
            this.updateInpaintHistoryUI();
        },

        debounceDraftSave() {
            if (this._draftSaveTimer) clearTimeout(this._draftSaveTimer);
            this._draftSaveTimer = setTimeout(() => {
                this.saveActiveDraft();
            }, 300);
        },

        saveActiveDraft() {
            if (!this.campaignId) return;
            try {
                const nameInput = document.getElementById("bmb-map-name");
                const promptInput = document.getElementById("bmb-scene-prompt");

                const draft = {
                    mapName: nameInput ? nameInput.value : "New Battle Map",
                    scenePrompt: promptInput ? promptInput.value : "",
                    gridWidth: this.gridWidth || 32,
                    gridHeight: this.gridHeight || 32,
                    gridCellSize: this.gridCellSize || 70,
                    environmentType: this.environmentType || "outdoor",
                    artStyle: this.artStyle || "inked_watercolor",
                    palette: this.palette || {},
                    stamps: this.stamps || [],
                    sceneStamps: this.sceneStamps || [],
                    customStamps: this.customStamps || [],
                    elevationData: this.elevationData || [],
                    renderedImageUrl: this.renderedImageUrl || null,
                    candidateImages: this.candidateImages || [],
                    plateHistory: this.plateHistory || [],
                    resolutionTier: this.resolutionTier || "auto",
                    deliveryMode: this.deliveryMode || "live",
                    sketchDataUrl: (this.drawingCanvas && this.drawingCanvas.width > 0) ? this.exportCleanBlueprintBase64() : null,
                    timestamp: Date.now()
                };

                localStorage.setItem(`bmb_active_draft_${this.campaignId}`, JSON.stringify(draft));
            } catch (err) {
                console.warn("Draft autosave warning:", err);
            }
        },

        restoreActiveDraft() {
            if (!this.campaignId) return false;
            try {
                const stored = localStorage.getItem(`bmb_active_draft_${this.campaignId}`);
                if (!stored) return false;
                const draft = JSON.parse(stored);
                if (!draft) return false;

                // Restore map title and scene prompt
                const nameInput = document.getElementById("bmb-map-name");
                if (nameInput && draft.mapName) nameInput.value = draft.mapName;
                const promptInput = document.getElementById("bmb-scene-prompt");
                if (promptInput && draft.scenePrompt !== undefined) promptInput.value = draft.scenePrompt;

                // Restore grid dimensions
                this.gridWidth = draft.gridWidth || 32;
                this.gridHeight = draft.gridHeight || 32;
                this.gridCellSize = draft.gridCellSize || 70;
                this.updateDimensionInputs();
                this.syncPresetActiveState();

                // Restore art style
                this.artStyle = draft.artStyle || "inked_watercolor";
                document.querySelectorAll(".bmb-style-card").forEach(c => {
                    c.classList.toggle("active", c.dataset.style === this.artStyle);
                });

                // Restore environment type
                this.environmentType = draft.environmentType || "outdoor";
                const outdoorBtn = document.getElementById("bmb-env-outdoor-btn");
                const indoorBtn = document.getElementById("bmb-env-indoor-btn");
                if (outdoorBtn) outdoorBtn.classList.toggle("active", this.environmentType === "outdoor");
                if (indoorBtn) indoorBtn.classList.toggle("active", this.environmentType === "indoor");

                // Restore palette
                if (draft.palette && Object.keys(draft.palette).length > 0) {
                    this.palette = draft.palette;
                    this._hasBuiltPalette = true;
                    this.renderPaletteSwatches();
                }
                this._hasEditedPaletteOrStamps = false;
                this._hasUsedCopilot = false;
                this.copilotHistory = [];
                const chatBox = document.getElementById("bmb-chat-messages");
                if (chatBox) chatBox.innerHTML = "";

                // Restore placed stamps & elevation
                this.stamps = draft.stamps || [];
                this.sceneStamps = Array.isArray(draft.sceneStamps) ? draft.sceneStamps : [];
                this.customStamps = Array.isArray(draft.customStamps)
                    ? draft.customStamps
                    : this._reconstructLegacyCustomStamps(this.stamps);
                this.elevationData = draft.elevationData || [];
                this.renderStampButtons();

                // Restore suggestion chips
                const biomeSelect = document.getElementById("bmb-biome-preset-select");
                const activePreset = (biomeSelect && biomeSelect.value) ? biomeSelect.value : (this.environmentType === "indoor" ? "indoor" : "outdoor");
                this.renderSuggestionChips(activePreset);

                // Fit resolution and redraw
                this.fitCanvasResolution(true);

                // Redraw sketch if present
                if (draft.sketchDataUrl && this.drawCtx) {
                    const img = new Image();
                    img.onload = () => {
                        this.drawCtx.clearRect(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
                        this.drawCtx.drawImage(img, 0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
                    };
                    img.src = draft.sketchDataUrl;
                }

                // Restore candidates if present
                if (draft.candidateImages && draft.candidateImages.length > 0) {
                    this.candidateImages = draft.candidateImages;
                }

                this.inpaintHistoryCount = 0;
                this.inpaintRedoCount = 0;
                this.plateHistory = Array.isArray(draft.plateHistory) ? draft.plateHistory : [];

                // Restore rendered master image if present
                const displayUrl = draft.renderedImageUrl || (draft.candidateImages && draft.candidateImages[0]) || null;
                if (displayUrl) {
                    this.renderedImageUrl = displayUrl;
                    if (this.underlayImg) {
                        this.underlayImg.src = displayUrl;
                        this.underlayImg.style.display = "block";
                    }
                    this.setViewMode("art");
                }

                if (draft.resolutionTier) this.resolutionTier = draft.resolutionTier;
                if (draft.deliveryMode) this.deliveryMode = draft.deliveryMode;

                this.updateStepperNav();
                this.updateWorkflowStepper();
                this.updateInpaintHistoryUI();
                this.renderPlateHistoryUI();
                this.updateRenderOptionsUI();
                this.updateBatchStatusUI();
                return true;
            } catch (err) {
                console.error("Error restoring active draft:", err);
                return false;
            }
        },

        async deleteCurrentMap() {
            const mapName = document.getElementById("bmb-map-name").value.trim() || "Untitled Battle Map";
            if (!confirm(`Are you sure you want to delete '${mapName}'? This will remove the map from your campaign and clear your current layout.`)) {
                return;
            }

            if (this.currentMapId) {
                try {
                    const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${this.currentMapId}`, {
                        method: "DELETE"
                    });
                    if (!res.ok) throw new Error("Failed to delete battle map");
                } catch (err) {
                    console.error("Error deleting battle map:", err);
                    alert(`Failed to delete battle map: ${err.message}`);
                    return;
                }
            }

            if (this.campaignId) {
                localStorage.removeItem(`bmb_last_map_${this.campaignId}`);
            }

            this.createNewMap();
            this.updateSavedMapsCount();
            if (typeof window.refreshPrepCardsBattleMaps === "function") {
                window.refreshPrepCardsBattleMaps();
            }
        },

        async loadPrepCardOptions() {
            const select = document.getElementById("bmb-link-prep-card-select");
            if (!select) return;

            select.innerHTML = '<option value="">-- Do Not Link --</option>';

            try {
                const res = await fetch(`/api/story/brainstorm/${this.campaignId}`);
                if (res.ok) {
                    const board = await res.json();
                    if (board && board.cards) {
                        board.cards.forEach(card => {
                            const opt = document.createElement("option");
                            const cType = card.step_type || card.card_type || 'card';
                            opt.value = card.id || card.title;
                            opt.textContent = `[${cType.toUpperCase()}] ${card.title || 'Untitled Card'}`;
                            select.appendChild(opt);
                        });
                    }
                }
                if (this.currentPrepCardId) {
                    select.value = this.currentPrepCardId;
                }
            } catch (err) {
                // Optional integration
            }
        },

        async updateSavedMapsCount() {
            const badge = document.getElementById("bmb-saved-maps-count");
            if (!badge || !this.campaignId) return;

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps`);
                if (res.ok) {
                    const maps = await res.json();
                    badge.textContent = maps.length.toString();
                }
            } catch (err) {
                // Ignore
            }
        },

        async openSavedMapsModal() {
            const modal = document.getElementById("bmb-saved-maps-modal");
            const list = document.getElementById("bmb-saved-maps-list");
            if (!modal || !list) return;

            modal.classList.add("active");
            modal.style.display = "flex";
            list.innerHTML = '<div style="color: var(--color-text-muted); padding: 10px;">Loading saved maps...</div>';

            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps`);
                if (!res.ok) throw new Error("Failed to load battle maps");
                const maps = await res.json();

                if (maps.length === 0) {
                    list.innerHTML = '<div style="color: var(--color-text-muted); padding: 10px;">No battle maps saved yet.</div>';
                    return;
                }

                list.innerHTML = "";
                maps.forEach(m => {
                    const card = document.createElement("div");
                    card.style.cssText = "display: flex; gap: 12px; align-items: center; background: var(--bg-darker); border: 1px solid var(--border-color); border-radius: 6px; padding: 10px;";

                    const thumb = m.thumbnail_url || m.image_url || "/static/monkToken_Lvl8.png";
                    const prepInfo = m.prep_card_id ? `<span style="font-size: 0.7rem; color: #60a5fa;">Linked Card: ${m.prep_card_id}</span>` : "";
                    const bStatus = (m.batch_status || "none").toLowerCase();
                    let batchPill = "";
                    if (bStatus === "queued" || bStatus === "running") {
                        batchPill = `<span class="bmb-map-batch-pill">⏳ Batch ${bStatus === "running" ? "Rendering" : "Queued"}</span>`;
                    } else if (bStatus === "failed") {
                        batchPill = `<span class="bmb-map-batch-pill failed">⚠️ Batch Failed</span>`;
                    }

                    card.innerHTML = `
                        <img src="${thumb}" style="width: 60px; height: 60px; object-fit: cover; border-radius: 4px; border: 1px solid var(--border-color);" alt="${m.name}">
                        <div style="flex: 1;">
                            <div style="font-weight: 600; color: var(--accent-gold); font-size: 0.9rem;">${m.name}${batchPill}</div>
                            <div style="font-size: 0.75rem; color: var(--color-text-muted);">${m.grid_width}x${m.grid_height} 5ft cells • ${m.art_style}</div>
                            ${prepInfo}
                        </div>
                        <div style="display: flex; gap: 6px;">
                            <button type="button" class="primary load-map-btn" style="padding: 4px 10px; font-size: 0.75rem;">Load Map</button>
                            <button type="button" class="delete-map-btn" style="padding: 4px 8px; font-size: 0.75rem; background: rgba(239, 68, 68, 0.15); border: 1px solid #ef4444; color: #f87171; border-radius: 4px; cursor: pointer;">Delete</button>
                        </div>
                    `;

                    card.querySelector(".load-map-btn").addEventListener("click", () => {
                        this.closeSavedMapsModal();
                        this.loadMapById(m.id);
                    });

                    card.querySelector(".delete-map-btn").addEventListener("click", async () => {
                        if (confirm(`Are you sure you want to delete battle map '${m.name}'?`)) {
                            await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${m.id}`, { method: "DELETE" });
                            this.openSavedMapsModal();
                            this.updateSavedMapsCount();
                        }
                    });

                    list.appendChild(card);
                });

            } catch (err) {
                list.innerHTML = `<div style="color: #ef4444; padding: 10px;">Error: ${err.message}</div>`;
            }
        },

        closeSavedMapsModal() {
            const modal = document.getElementById("bmb-saved-maps-modal");
            if (modal) {
                modal.classList.remove("active");
                modal.style.display = "none";
            }
        },

        async loadMapById(mapId) {
            this.stopBatchPolling();
            try {
                const res = await fetch(`/api/campaigns/${this.campaignId}/battle-maps/${mapId}`);
                if (!res.ok) {
                    localStorage.removeItem(`bmb_last_map_${this.campaignId}`);
                    this.createNewMap();
                    return;
                }
                const m = await res.json();

                this.currentMapId = m.id;
                this.batchJobId = m.batch_job_id || null;
                this.batchStatus = m.batch_status || "none";
                this.batchError = m.batch_error || null;
                this.pendingBatchMeta = m.pending_batch_meta || null;
                localStorage.setItem(`bmb_last_map_${this.campaignId}`, m.id);
                document.getElementById("bmb-map-name").value = m.name;
                document.getElementById("bmb-scene-prompt").value = m.scene_prompt || "";
                this.gridWidth = Math.max(10, Math.min(70, m.grid_width || 32));
                this.gridHeight = Math.max(10, Math.min(70, m.grid_height || 32));
                this.gridCellSize = m.grid_cell_size || 70;
                this.updateDimensionInputs();
                this.syncPresetActiveState();
                this.artStyle = m.art_style || "inked_watercolor";
                const layers = m.layers_json || {};
                this.environmentType = m.environment_type || layers.environment_type || "outdoor";
                const outdoorBtn = document.getElementById("bmb-env-outdoor-btn");
                const indoorBtn = document.getElementById("bmb-env-indoor-btn");
                if (outdoorBtn) outdoorBtn.classList.toggle("active", this.environmentType === "outdoor");
                if (indoorBtn) indoorBtn.classList.toggle("active", this.environmentType === "indoor");
                this.palette = m.palette_tags || {};
                this._hasBuiltPalette = Boolean(m.palette_tags && Object.keys(m.palette_tags).length > 0);
                this._hasEditedPaletteOrStamps = false;
                this._hasUsedCopilot = false;
                this.copilotHistory = [];
                const chatBox = document.getElementById("bmb-chat-messages");
                if (chatBox) chatBox.innerHTML = "";
                this.stamps = m.stamps_data || [];
                this.sceneStamps = Array.isArray(m.scene_stamps)
                    ? m.scene_stamps
                    : (Array.isArray(layers.scene_stamps) ? layers.scene_stamps : []);
                const savedCustom = Array.isArray(m.custom_stamps)
                    ? m.custom_stamps
                    : (Array.isArray(layers.custom_stamps) ? layers.custom_stamps : null);
                this.customStamps = (savedCustom && savedCustom.length > 0)
                    ? savedCustom
                    : this._reconstructLegacyCustomStamps(this.stamps);
                this.renderedImageUrl = m.image_url;
                this.candidateImages = m.candidate_images || [];
                this.plateHistory = Array.isArray(m.plate_history)
                    ? m.plate_history
                    : (Array.isArray(layers.plate_history) ? layers.plate_history : []);
                this.inpaintHistoryCount = Array.isArray(layers.inpaint_history) ? layers.inpaint_history.length : 0;
                this.inpaintRedoCount = Array.isArray(layers.inpaint_redo) ? layers.inpaint_redo.length : 0;
                this.cloudImageUrl = m.cloud_image_url || layers.cloud_image_url || null;
                this.currentPrepCardId = m.prep_card_id || null;
                const prepSelect = document.getElementById("bmb-link-prep-card-select");
                if (prepSelect) prepSelect.value = this.currentPrepCardId || "";

                // Update size buttons
                document.querySelectorAll(".bmb-size-btn").forEach(btn => {
                    const w = parseInt(btn.dataset.w, 10);
                    const h = parseInt(btn.dataset.h, 10);
                    btn.classList.toggle("active", w === m.grid_width && h === m.grid_height);
                });

                // Update style cards
                document.querySelectorAll(".bmb-style-card").forEach(card => {
                    card.classList.toggle("active", card.dataset.style === m.art_style);
                });

                this.renderPaletteSwatches();
                this.renderStampButtons();
                this.fitCanvasResolution();

                // Draw existing sketch if saved
                if (m.sketch_data_url) {
                    const img = new Image();
                    img.onload = () => {
                        this.drawCtx.clearRect(0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
                        this.drawCtx.drawImage(img, 0, 0, this.drawingCanvas.width, this.drawingCanvas.height);
                    };
                    img.src = m.sketch_data_url;
                }

                // If final image exists (or fallback legacy candidate), show underlay
                const displayUrl = m.image_url || (m.candidate_images && m.candidate_images[0]) || null;
                if (displayUrl) {
                    this.renderedImageUrl = displayUrl;
                    this.underlayImg.src = displayUrl;
                    this.underlayImg.style.display = "block";
                    const opWrapper = document.getElementById("bmb-opacity-control-wrapper");
                    if (opWrapper) opWrapper.style.display = "flex";

                    const finalPanel = document.getElementById("bmb-final-panel");
                    if (finalPanel) finalPanel.style.display = "flex";

                    const readAloudInput = document.getElementById("bmb-read-aloud-input");
                    if (readAloudInput) readAloudInput.value = m.read_aloud_text || "";

                    const dimsLabel = document.getElementById("bmb-final-dims-label");
                    if (dimsLabel) {
                        dimsLabel.textContent = `${m.grid_width}x${m.grid_height} (${m.grid_width * this.gridCellSize}x${m.grid_height * this.gridCellSize}px)`;
                    }
                    const exportBytes = m.export_webp_bytes || layers.export_webp_bytes;
                    if (exportBytes) {
                        this.updateFinalSizeBadge(exportBytes);
                    } else {
                        const sizeLabel = document.getElementById("bmb-final-size-label");
                        if (sizeLabel) sizeLabel.textContent = "WebP";
                    }
                    this.setViewMode("art");
                } else {
                    const finalPanel = document.getElementById("bmb-final-panel");
                    if (finalPanel) finalPanel.style.display = "none";
                    if (this.underlayImg) {
                        this.underlayImg.src = "";
                        this.underlayImg.style.display = "none";
                    }
                    this.isBlueprintMode = true;
                    this.updateStepperNav();
                }
                this.updateWorkflowStepper();
                this.updateInpaintHistoryUI();
                this.renderPlateHistoryUI();
                this.updateCloudSyncUI();
                this.updateRenderOptionsUI();
                this.updateBatchStatusUI();
                if (this.batchStatus === "queued" || this.batchStatus === "running") {
                    this.pollBatchStatus(true);
                    this.startBatchPolling();
                }

            } catch (err) {
                console.error("Error loading map:", err);
                alert(`Failed to load battle map: ${err.message}`);
            }
        }
    };

    // Expose to window and auto-init on DOMContentLoaded
    window.BattleMapBuilder = BMB;
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => BMB.init());
    } else {
        BMB.init();
    }
})();
