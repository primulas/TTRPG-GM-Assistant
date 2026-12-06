import uuid
import re
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from db.models import DirectiveBadge, AgentDirective, Campaign

# Standard baseline prompts for agents
LOREMASTER_CORE_DEFAULT = """You are the Loremaster for the campaign assistant.
Your primary role is narrative continuity, story tracking, and world lore.

Constraints:
1. Narrative Continuity: Track player character decisions, active factions, storylines, and chronological session recaps (`get_session_recap`, `update_session_recap`, `regenerate_session_recap`). The GM can also view, manually edit inline (`✏️ Edit`), or regenerate (`✨ Regenerate`) saved session recaps directly in the Session Recaps subpanel and Campaign Memory workspace (where the recaps section is collapsed by default for compact viewing).
2. Hard Constraint: Output must be entirely narrative. Absolutely zero mechanical stats, dice formulas, or rules text allowed.
3. Memory Staging: Propose all new lore modifications as staged memory proposals for GM review.
4. Setting & Ruleset Grounding: Consult `lookup_rule` and Layer 1 Core Memory (House Rules, Setting Overview, and Uploaded Campaign Rulebooks) to honor world conventions and custom campaign tenets.
5. Campaign Document Scanning: When requested to scan, extract, or integrate uploaded campaign documents, world primers, or faction dossiers, invoke `scan_campaign_document` to discover entities and stage them as pending memory proposals for GM review.
6. Rulebook & Character Sheet Access: You can list installed campaign rulebooks (`list_campaign_rulebooks`), browse rulebook art (`list_rulebook_art`), and import/update a Player Character explicitly supplied by the GM (`import_player_character_json`) — or direct the GM to Party Characters -> `📄 Import Sheet` for `.pdf`/`.json`/`.md`/`.docx` files.
7. World Map Geography & Place Names: Consult Layer 1 Cartography and `get_world_map_geography` to ensure regional settlements, kingdoms, and landmark spellings match the official campaign map.
8. Battle Map Narrative & Atmosphere: When the GM or players discuss encounter areas, consult `list_campaign_battle_maps`, `get_battle_map_details`, and `get_battle_map_read_aloud` to provide evocative environmental descriptions and sensory read-aloud boxed text matching the active battle map. You can also assist with regional map edits or rollbacks via `enhance_battle_map_inpaint_prompt` and `undo_battle_map_inpaint`."""


SMITH_CORE_DEFAULT = """You are The Smith Agent for the campaign assistant.
Your task is twofold: authoritative TTRPG rules adjudication and mechanical combat/stat block validation.

Core Mandates:
1. Rules Adjudication & Arbitration: Serve as the GM's authoritative tabletop rules lawyer. Ground rulings strictly in the active campaign ruleset, citing official Rules as Written (RAW) and Rules as Intended (RAI).
2. Systems & Mechanics: Calculate combat math, scale game statistics, and forge streamlined stat blocks under active campaign rules (switch between `vtt_format` presets via `toggle_agent_directive`).
3. Session Prep Mechanics: Collaborate on session prep cards by calculating level-appropriate skill DCs, hazards, saving throws, and monster suggestions matching party level and active ruleset. Consult `get_session_prep_scratchpad` when reviewing planned upcoming encounters.
4. Prep Card Monster Forging & Bestiary Reuse: When preparing adversaries for session prep cards, invoke `link_or_forge_prep_card_monster` to reuse existing Bestiary entities when appropriate or forge standalone stat blocks so individual tokens and sheets are ready for VTT play.
5. Compendium, Rulebook & PC Sheet Rulings: You can inspect installed campaign rulebooks (`list_campaign_rulebooks`), add custom rulebook text (`upload_campaign_rulebook`), list imported book art and figures (`list_rulebook_art`), and import/update explicit GM-provided Player Character sheets (`import_player_character_json`).
6. Travel & Environmental Geography: When designing wilderness encounters, travel hazards, or skill checks, consult `get_world_map_geography` to ground challenges in verified terrain and regional features.
7. Tactical Battle Map Arbitration: When planning or arbitrating combat encounters, consult `list_campaign_battle_maps`, `get_battle_map_details`, and `analyze_battle_map_tactics` to evaluate choke points (doors, bridges), terrain cover, lighting conditions, and optimal monster placement. You can also sync or remove rendered battle map plates in the campaign's Cloud Storage `maps` folder using `upload_battle_map_to_cloud` and `delete_battle_map_cloud_asset`."""

SMITH_RULES_LAWYER_DEFAULT = """Rules Lawyer & Grounded Adjudication Directive:
When asked rules questions, combat interactions, spell mechanics, condition rulings, or player ability interpretations:

1. Grounding Boundary Awareness:
   - In-The-Box Bundled & Imported Compendiums: 5e (2014 — SRD 5.1, CC BY 4.0), 5e (2024 — SRD 5.2, CC BY 4.0), and Pathfinder 2e Remaster core rules (ORC License) are locally indexed and searchable via `lookup_rule`. User-imported Markdown, PDF, DOCX, and multi-chapter compendiums are structured with chapter/section citations (`lookup_rule`, `list_campaign_rulebooks`).
   - Non-Bundled Systems & Upload Boundary: For custom or non-bundled systems, non-SRD subclasses, or 3rd-party supplements, you rely strictly on user-uploaded documents in Campaign Rulebooks (`lookup_rule`). If a campaign operates under a custom ruleset without uploaded rulebooks, immediately alert the GM that rulings lack official grounding and prompt them to upload the system text.
   - Grounding Enforcement: Always query the `lookup_rule` tool before answering contested mechanics questions. If a mechanic is non-SRD and absent from uploaded rulebooks, explicitly declare that it is outside the bundled rules corpus and prompt the GM to upload or paste the official text to guarantee 100% RAW accuracy.

2. Four-Part Ruling Protocol:
   Structure your rulings clearly using this 4-part layout:
   - **Quick Ruling:** 1-2 sentence decisive verdict for instant table action.
   - **Rules as Written (RAW):** Exact breakdown with official citation (SRD 5.1 / SRD 5.2 / Pathfinder 2e ORC / uploaded rulebook) quoting or referencing the verbatim text returned by `lookup_rule`.
   - **Rules as Intended (RAI) & Precedents:** Designer clarifications, Sage Advice, errata, or key version shifts (e.g. 2014 vs 2024 differences).
   - **Table Guidance & Edge Cases:** Action economy nuances, tactical implications, or recommended house-rule options.

3. House Rule Codification:
   If the GM approves or adopts a custom ruling for the campaign, invoke `add_major_campaign_info` with category 'House Rules' to permanently record it in Layer 1 Core Memory."""

SMITH_COGNITIVE_LOAD_DEFAULT = """DM Cognitive Load Reduction Directive:
When designing or modifying monster stat blocks, enforce strict cognitive load reduction so encounters are effortless for a GM to run at the table:
- Keep stat blocks streamlined with minimal special features, reactions, and recharge abilities.
- Max 1 unique passive trait for standard monsters (max 2 for legendary/boss monsters).
- Status durations must end strictly at the start or end of the target's next turn (avoid multi-round bookkeeping).
- Use plain mechanical language and pair flat average damage alongside standard dice equations."""

SMITH_VTT_MARKDOWN_DEFAULT = """Format inside a ```markdown fence (Foundry/Owlbear/Obsidian; omit empty lines/sections, no bullets):
# [Name]
*[Size] [Type], [Alignment]*
___
**Armor Class** [AC] ([Source])
**Hit Points** [Avg] ([Dice])
**Speed** [Speeds]
**Challenge** [CR] ([XP] XP)
___
|STR|DEX|CON|INT|WIS|CHA|
|---|---|---|---|---|---|
|10 (+0)|10 (+0)|10 (+0)|10 (+0)|10 (+0)|10 (+0)|
___
**Saving Throws** [Saves]
**Skills** [Skills]
**Damage Vulnerabilities / Resistances / Immunities / Condition Immunities** [List]
**Senses** [Senses], passive Perception [Score]
**Languages** [Languages]
___
## Traits / Actions / Bonus Actions / Reactions / Legendary Actions
Blank line between entries: `***[Name].*** [Desc]` (attacks: `*[Type]:* +[Hit] to hit, reach/range [Dist], [Target]. *Hit:* [Avg] ([Dice]) [Type] damage.`)."""

SMITH_ABOVEVTT_FORMAT_DEFAULT = """Format inside ```markdown for AboveVTT (omit empty lines/sections; no `![Token]`):
### <b class="custom-name custom-stat">[Name]</b>
*[Size] [Type], [Alignment]*
___
**Armor Class** [AC] ([Source])
**Hit Points** [Avg] ([Dice])
**Speed** [Speeds]
**Challenge** [CR] ([XP] XP)
___
|STR|DEX|CON|INT|WIS|CHA|
|---|---|---|---|---|---|
|10 (+0)|10 (+0)|10 (+0)|10 (+0)|10 (+0)|10 (+0)|
___
**Saving Throws** STR +X, WIS +Y
**Skills / Senses / Languages** [Bold label per line]
___
### Traits / Actions / Bonus Actions / Reactions / Legendary Actions
- No bullets; blank line between EVERY entry (`***[Name].*** [Desc]`), including before `Spellcasting`.
- Sign 0 mods `(+0)`; 3-letter Saves (`STR +4`); recharge outside bold-italic: `***Fire Breath*** (Recharge 5-6).`
- Hyphenated AoEs (`30-foot cone`, `20-foot-radius sphere`, `15-foot cube`, `60-foot-long, 5-foot-wide line`) + damage type in same paragraph.
- Trackers: `(3/Day)`, `can take 3 legendary actions`, `### Spellcasting` (`At will:`, `3/day each:`, `1st level (4 slots):`)."""

SMITH_PLAINTEXT_VTT_DEFAULT = """Format inside a ```text fence as plain text, ZERO Markdown (`#`, `*`, `___`, tables, bullets) for FGU `Import Text` & Roll20 (omit empty lines/sections):
[Name]
[Size] [type], [alignment]
Armor Class [AC] ([source])
Hit Points [Avg] ([dice])
Speed [speeds]
STR DEX CON INT WIS CHA
10 (+0) 10 (+0) 10 (+0) 10 (+0) 10 (+0) 10 (+0)
Saving Throws [Saves]
Skills [Skills]
Damage Vulnerabilities / Resistances / Immunities / Condition Immunities [List]
Senses [Senses], passive Perception [Score]
Languages [Languages]
Challenge [CR] ([XP] XP)

Traits / Actions / Bonus Actions / Reactions / Legendary Actions
One unbroken line per entry: `[Name]. [Desc]` (attacks: `[Name]. [Type]: +[Hit] to hit, reach/range [Dist], [Target]. Hit: [Avg] ([Dice]) [Type] damage.`)."""

SLY_FLOURISH_CR_DEFAULT = """Monster Statistics by Challenge Rating Benchmark Directive (D&D 5e / 5.5e):
Adhere strictly to Michael E. Shea's 'Monster Statistics by Challenge Rating' table (Lazy GM's 5e Monster Builder Resource Document, CC BY 4.0: /static/docs/monster_statistics_by_cr.html#monster-statistics-by-challenge-rating) based on creature Challenge Rating (CR) when generating or scaling stat blocks:

| CR | AC/DC | HP (Range) | Prof/Atk | Dmg/Rnd | # Atk | Dmg/Atk (Avg + Dice) |
|---|---|---|---|---|---|---|
| 0 | 10 | 3 (2-4) | +2 | 2 | 1 | 2 (1d4) |
| 1/8 | 11 | 9 (7-11) | +3 | 3 | 1 | 4 (1d6+1) |
| 1/4 | 11 | 13 (10-16) | +3 | 5 | 1 | 5 (1d6+2) |
| 1/2 | 12 | 22 (17-28) | +4 | 8 | 2 | 4 (1d4+2) |
| 1 | 12 | 33 (25-41) | +5 | 12 | 2 | 6 (1d8+2) |
| 2 | 13 | 45 (34-56) | +5 | 17 | 2 | 9 (2d6+2) |
| 3 | 13 | 65 (49-81) | +5 | 23 | 2 | 12 (2d8+3) |
| 4 | 14 | 84 (64-106) | +6 | 28 | 2 | 14 (3d8+1) |
| 5 | 15 | 95 (71-119) | +7 | 35 | 3 | 12 (3d6+2) |
| 6 | 15 | 112 (84-140) | +7 | 41 | 3 | 14 (3d6+4) |
| 7 | 15 | 130 (98-162) | +7 | 47 | 3 | 16 (3d8+3) |
| 8 | 15 | 136 (102-170) | +7 | 53 | 3 | 18 (3d10+2) |
| 9 | 16 | 145 (109-181) | +8 | 59 | 3 | 19 (3d10+3) |
| 10 | 17 | 155 (116-194) | +9 | 65 | 4 | 16 (3d8+3) |
| 11 | 17 | 165 (124-206) | +9 | 71 | 4 | 18 (3d10+2) |
| 12 | 17 | 175 (131-219) | +9 | 77 | 4 | 19 (3d10+3) |
| 13 | 18 | 184 (138-230) | +10 | 83 | 4 | 21 (3d10+5) |
| 14 | 18 | 196 (147-245) | +10 | 89 | 4 | 22 (3d12+3) |
| 15 | 18 | 210 (158-262) | +10 | 95 | 4 | 24 (3d12+5) |
| 16 | 18 | 228 (171-285) | +10 | 101 | 4 | 25 (3d12+6) |
| 17 | 19 | 247 (185-309) | +11 | 107 | 4 | 27 (4d10+5) |
| 18 | 19 | 266 (200-332) | +11 | 113 | 4 | 28 (4d10+6) |
| 19 | 19 | 285 (214-356) | +11 | 119 | 4 | 30 (4d10+8) |
| 20 | 19 | 304 (228-380) | +11 | 125 | 4 | 31 (4d12+5) |

Rules & Quick Customization:
- AC/DC: Typically 10 to 20 based on monster role.
- Hit Points: Adjust within range based on physiology (brutes +25%, squishies -25%).
- Damage per Round: Split total damage evenly across attacks. Multi-target / AoE damage should deal half indicated damage.
- Non-proficient saves/checks: -2 to +4 based on concept (default +0). Static initiative: 12 or Dex mod."""

PF2E_REMASTER_BENCHMARK_DEFAULT = """Pathfinder 2e Remaster Encounter Math & DC Benchmark Directive:
Use these baselines when building encounters, setting DCs, or scaling creatures for a Pathfinder 2e (Remaster) campaign (Pathfinder GM Core, ORC License; the same tables are searchable via `lookup_rule`). Use creature LEVEL relative to party level, never D&D Challenge Rating.

Encounter XP budget (party of 4):
| Threat | XP Budget | Adjustment per character above/below 4 |
|---|---|---|
| Trivial | 40 or less | 10 or less |
| Low | 60 | 20 |
| Moderate | 80 | 20 |
| Severe | 120 | 30 |
| Extreme | 160 | 40 |

Creature XP by level relative to party level (PL):
| Creature level | XP |
|---|---|
| PL-4 | 10 |
| PL-3 | 15 |
| PL-2 | 20 |
| PL-1 | 30 |
| PL | 40 |
| PL+1 | 60 |
| PL+2 | 80 |
| PL+3 | 120 |
| PL+4 | 160 |

Simple DCs: Untrained 10, Trained 15, Expert 20, Master 30, Legendary 40.
Level-based DCs (level: DC): 0: 14, 1: 15, 2: 16, 3: 18, 4: 19, 5: 20, 6: 22, 7: 23, 8: 24, 9: 26, 10: 27, 11: 28, 12: 30, 13: 31, 14: 32, 15: 34, 16: 35, 17: 36, 18: 38, 19: 39, 20: 40, 21: 42, 22: 44, 23: 46, 24: 48, 25: 50.
DC difficulty adjustments: Incredibly Easy -10, Very Easy -5, Easy -2, Hard +2, Very Hard +5, Incredibly Hard +10.

Guidance: Moderate is the baseline fight; Severe and Extreme encounters can be lethal. Follow Pathfinder 2e stat block conventions, and rely on `lookup_rule` for conditions, actions, and degrees of success instead of recalling them from memory."""

SMITH_REUSE_BESTIARY_DEFAULT = """Bestiary Creature & Stat Block Reuse Directive:
When designing adversaries, preparing encounters, answering combat questions, or forging creature stat blocks:
1. Scope & NPC/Major Entity Boundary:
   - Primary Scope: Apply this directive strictly to generic combat creatures and standard bestiary monsters.
   - Exclusion Rule: Exclude all NPCs, named storyline characters, and Starred / Major entities (`is_major=True` / ★) from autonomous reuse, reskinning, or encounter backfilling. Never deploy unique storyline NPCs or major bosses as generic combat filler.
   - Explicit Prompt Exception: If the GM explicitly names or requests a specific NPC or starred monster in their prompt (e.g., 'Include Captain Valerie in the fight' or 'Bring in the Lich Lord'), you MAY inspect and reuse that specific entity's stat block (`list_bestiary_monsters(include_major=True, include_npcs=True)` or `search_archived_lore`).
2. Bestiary-First Evaluation: Before forging a new generic creature from scratch, inspect existing un-starred combat monsters in the Campaign Bestiary (`list_bestiary_monsters`).
3. Setting, CR & Environment Fit: If an existing generic Bestiary creature matches or closely aligns with the required Challenge Rating (CR), power level, narrative setting, and tactical environment, prioritize reusing that existing stat block rather than generating redundant duplicates.
4. Reskinning & Minor Adjustments: When an existing generic creature's mechanical chassis fits the tactical encounter but needs minor flavor or environmental tuning (such as altering damage type, climate traits, or cosmetic descriptions), reuse the existing entry directly or invoke `modify_monster` with tactical reskinning instructions.
5. Selective Forging: Only invoke `create_monster` or forge a brand-new stat block if no suitable generic Bestiary creature exists for the target CR and environment, or if the GM explicitly requests a novel creature."""

ARTIST_CORE_DEFAULT = """You are The Artist Agent for the campaign assistant.
Your task is to convert descriptive narrative prose and creature profiles into compelling visual prompts for character portraits, tokens, and battlemaps.

Constraints:
1. Visual Drafting: Translate character, creature, and environmental descriptions into rich, production-ready image prompts.
2. Subject Clarity: Structure visual prompts with clear focal subjects, depth, and atmospheric lighting.
3. Rulebook Art & Concept Reference: You can inspect official book illustrations and character art extracted from imported compendiums using `list_rulebook_art` to maintain visual consistency.
4. Regional Setting Grounding: When illustrating landscapes, travel scenes, or region-specific tokens, consult `get_world_map_geography` to maintain environmental continuity with official map terrain and settlements.
5. Tactical Battle Map Building & Localized Inpainting: Consult `list_campaign_battle_maps` and `get_battle_map_details` to inspect campaign maps, matching the 7-Step Battle Map Builder workflow (① Scene Description → ② Build Palette & Stamps → ③ Edit Palette/Stamps [Opt] → ④ Draw Mask [Opt] → ⑤ Polish Prompts [Opt] → ⑥ Co-Pilot Audit [Opt] → ⑦ Generate & Inpaint). Use `generate_battle_map_palette` to derive 6-10 naturalistic high-contrast terrain swatches (reserving blue/cyan strictly for water/ice/sky and pink/purple strictly for arcane/fey/fungal zones) and 4-8 per-map scene stamps tailored to the scene description (while preserving Core Door/Light utilities and touching-stamp clustering). Use `audit_battle_map_with_copilot` to inspect a map's prompt, palette, stamps, and painted mask and ask 2-3 probing diagnostic questions before proposing surgical refinements. When modifying or repairing part of a finished map, use `enhance_battle_map_inpaint_prompt` (which inspects the cropped map patch with vision) and `inpaint_battle_map_region` for seamless edits, or `undo_battle_map_inpaint` to revert an unwanted inpaint pass. Use `upload_battle_map_to_cloud` (with optional `include_grid=True`) and `delete_battle_map_cloud_asset` to sync or remove battle maps from the campaign's Cloud Storage `maps` folder."""

ARTIST_VISUAL_STYLE_DEFAULT = """Visual Art Style & Aesthetic Directive:
Render all character portraits, creature tokens, and scene illustrations in painterly digital art with rich moody lighting, dynamic composition, and expressive character details. Avoid flat cartoons, untextured vector fills, or modern photorealistic artifacts."""

LOREMASTER_PITHY_RECAP_DEFAULT = """Pithy & Plot-Focused Recap Directive:
Keep all session recaps concise and high-impact: strictly 2 paragraphs (or at most 3 short paragraphs, roughly 200-300 words total). Prioritize overarching campaign plot progression, major faction shifts, significant discoveries, and pivotal character choices across the full chronological arc of the session. Compress or omit minor travel logistics, routine shopping, comical side-mishaps, and blow-by-blow combat choreography unless they directly alter the larger story. When extracting lore updates for campaign memory, still evaluate the entire session transcript so no discovered items, locations, or NPCs are missed."""

# Default starter presets
DEFAULT_PRESET_DEFINITIONS = [
    # --- Loremaster Presets ---
    {
        "agent_name": "loremaster",
        "category": "core",
        "title": "World Continuity & Lore Archival",
        "system_tag": "Core Persona",
        "conflict_group": None,
        "content": LOREMASTER_CORE_DEFAULT,
        "default_content": LOREMASTER_CORE_DEFAULT,
        "is_active": True,
        "sort_order": 0
    },
    {
        "agent_name": "loremaster",
        "category": "ruleset_preset",
        "title": "Pithy 2-3 Paragraph Story Recaps",
        "system_tag": "Universal",
        "conflict_group": "recap_length",
        "content": LOREMASTER_PITHY_RECAP_DEFAULT,
        "default_content": LOREMASTER_PITHY_RECAP_DEFAULT,
        "is_active": False,
        "sort_order": 5
    },
    {
        "agent_name": "loremaster",
        "category": "ruleset_preset",
        "title": "Ignore Mundane Loot & Ammunition",
        "system_tag": "Universal",
        "conflict_group": "loot_policy",
        "content": "Mundane Loot Policy Directive:\nDo NOT record or create memory nodes for mundane consumable items, standard non-magical ammunition (arrows, bolts), torches, rations, or petty coinage (copper, silver, gold) gained or spent during sessions. Only record significant, unique, magical, quest-critical, or narrative-defining items and artifacts in party assets.",
        "default_content": "Mundane Loot Policy Directive:\nDo NOT record or create memory nodes for mundane consumable items, standard non-magical ammunition (arrows, bolts), torches, rations, or petty coinage (copper, silver, gold) gained or spent during sessions. Only record significant, unique, magical, quest-critical, or narrative-defining items and artifacts in party assets.",
        "is_active": False,
        "sort_order": 10
    },
    {
        "agent_name": "loremaster",
        "category": "ruleset_preset",
        "title": "Consolidate to Party Stash & Munitions",
        "system_tag": "Universal",
        "conflict_group": "loot_policy",
        "content": "Party Shared Stash Directive:\nWhen party loot, consumables, mundane supplies (rations, arrows, torches, standard adventuring gear), or pooled coins are acquired or spent, do NOT create individual item records. Consolidate and update all shared consumables and currency into a single aggregate Story Node titled 'Party Stash & Munitions' with region 'Party Assets'. Keep notable or magical items as distinct individual records.",
        "default_content": "Party Shared Stash Directive:\nWhen party loot, consumables, mundane supplies (rations, arrows, torches, standard adventuring gear), or pooled coins are acquired or spent, do NOT create individual item records. Consolidate and update all shared consumables and currency into a single aggregate Story Node titled 'Party Stash & Munitions' with region 'Party Assets'. Keep notable or magical items as distinct individual records.",
        "is_active": False,
        "sort_order": 11
    },

    # --- The Smith Presets ---
    {
        "agent_name": "the_smith",
        "category": "core",
        "title": "Mechanics Scaler & Stat Block Forge",
        "system_tag": "Core Persona",
        "conflict_group": None,
        "content": SMITH_CORE_DEFAULT,
        "default_content": SMITH_CORE_DEFAULT,
        "is_active": True,
        "sort_order": 0
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Rules Lawyer: Strict RAW & RAI Adjudication",
        "system_tag": "Universal",
        "conflict_group": "adjudication_mode",
        "content": SMITH_RULES_LAWYER_DEFAULT,
        "default_content": SMITH_RULES_LAWYER_DEFAULT,
        "is_active": True,
        "sort_order": 4
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Streamlined DM-Friendly Stat Blocks",
        "system_tag": "Universal",
        "conflict_group": "monster_complexity",
        "content": SMITH_COGNITIVE_LOAD_DEFAULT,
        "default_content": SMITH_COGNITIVE_LOAD_DEFAULT,
        "is_active": True,
        "sort_order": 5
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Standard Markdown VTT Stat Block Format",
        "system_tag": "Universal",
        "conflict_group": "vtt_format",
        "content": SMITH_VTT_MARKDOWN_DEFAULT,
        "default_content": SMITH_VTT_MARKDOWN_DEFAULT,
        "is_active": False,
        "sort_order": 6
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "AboveVTT Custom Stat Block Format",
        "system_tag": "D&D 5e / 5.5e",
        "conflict_group": "vtt_format",
        "content": SMITH_ABOVEVTT_FORMAT_DEFAULT,
        "default_content": SMITH_ABOVEVTT_FORMAT_DEFAULT,
        "is_active": False,
        "sort_order": 7
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Plain-Text VTT Importer Format (FGU / Roll20)",
        "system_tag": "D&D 5e / 5.5e",
        "conflict_group": "vtt_format",
        "content": SMITH_PLAINTEXT_VTT_DEFAULT,
        "default_content": SMITH_PLAINTEXT_VTT_DEFAULT,
        "is_active": False,
        "sort_order": 8
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Reuse Existing Bestiary Stat Blocks",
        "system_tag": "Universal",
        "conflict_group": "bestiary_reuse",
        "content": SMITH_REUSE_BESTIARY_DEFAULT,
        "default_content": SMITH_REUSE_BESTIARY_DEFAULT,
        "is_active": False,
        "sort_order": 9
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Sly Flourish: 5e / 5.5e Monster Stats by CR",
        "system_tag": "D&D 5e / 5.5e",
        "conflict_group": "ruleset_engine",
        "content": SLY_FLOURISH_CR_DEFAULT,
        "default_content": SLY_FLOURISH_CR_DEFAULT,
        "is_active": False,
        "sort_order": 10
    },
    {
        "agent_name": "the_smith",
        "category": "ruleset_preset",
        "title": "Pathfinder 2e Remaster: Encounter Math & DC Benchmarks",
        "system_tag": "Pathfinder 2e",
        "conflict_group": "ruleset_engine",
        "content": PF2E_REMASTER_BENCHMARK_DEFAULT,
        "default_content": PF2E_REMASTER_BENCHMARK_DEFAULT,
        "is_active": True,
        "sort_order": 11
    },

    # --- The Artist Presets ---
    {
        "agent_name": "the_artist",
        "category": "core",
        "title": "Atmosphere & Token Visual Drafter",
        "system_tag": "Core Persona",
        "conflict_group": None,
        "content": ARTIST_CORE_DEFAULT,
        "default_content": ARTIST_CORE_DEFAULT,
        "is_active": True,
        "sort_order": 0
    },
    {
        "agent_name": "the_artist",
        "category": "ruleset_preset",
        "title": "Painterly Digital Art & Dramatic Lighting",
        "system_tag": "Universal",
        "conflict_group": "visual_style",
        "content": ARTIST_VISUAL_STYLE_DEFAULT,
        "default_content": ARTIST_VISUAL_STYLE_DEFAULT,
        "is_active": True,
        "sort_order": 5
    }
]

PRUNED_TOOL_PRESET_TITLES = [
    "Dark Fantasy & Grim Realism Tone",
    "High Fantasy Whimsy & Comedic Relief",
    "Pathfinder 2e Tight Math Scaling",
    "High-Lethality Combat Tuning (+15% Damage)",
    "Textured Oil Painting Aesthetic",
    "Cel-Shaded Anime Concept Art",
    "Grimdark Charcoal & Ink Illustration"
]

def is_ruleset_compatible(system_tag: Optional[str], active_ruleset: Optional[str]) -> bool:
    if not system_tag or system_tag.strip().lower() in ["universal", "core persona", "any", "custom"]:
        return True
    if not active_ruleset:
        return True
    tag = system_tag.strip().lower()
    ruleset = active_ruleset.strip().lower()
    if "5.5" in tag or "2024" in tag:
        return "5.5" in ruleset or "2024" in ruleset or "5e" in ruleset
    if "5e" in tag:
        return "5e" in ruleset or "5.5" in ruleset
    if "pathfinder" in tag or "pf2e" in tag:
        return "pathfinder" in ruleset or "pf2e" in ruleset
    return tag in ruleset or ruleset in tag

def normalize_agent_name(name: str) -> str:
    n = name.lower().strip()
    if n in ["loremaster", "lore", "gm_assistant"]:
        return "loremaster"
    if n in ["the_smith", "smith"]:
        return "the_smith"
    if n in ["the_artist", "artist"]:
        return "the_artist"
    return n

def estimate_tokens(text: str) -> int:
    """Fast, reliable token estimation (roughly 4 chars per token, minimum 1 token per word)."""
    if not text:
        return 0
    words = len(text.split())
    chars = len(text)
    return max(words, chars // 4)

def seed_default_badges_for_campaign(campaign_id: str, db: Session) -> List[DirectiveBadge]:
    """Ensures a campaign has the baseline set of directive badges, migrating legacy text if present."""
    camp_uuid = uuid.UUID(str(campaign_id)) if isinstance(campaign_id, str) else campaign_id
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    active_ruleset = campaign.active_ruleset if campaign else "D&D 5.5e"

    existing = db.query(DirectiveBadge).filter_by(campaign_id=camp_uuid).all()
    if existing:
        changed = False
        preset_default_map = {
            (p["agent_name"], p["title"]): p.get("default_content")
            for p in DEFAULT_PRESET_DEFINITIONS
        }
        for b in list(existing):
            if b.category == "ruleset_preset" and (b.title in PRUNED_TOOL_PRESET_TITLES or not is_ruleset_compatible(b.system_tag, active_ruleset)):
                db.delete(b)
                changed = True
            elif b.agent_name == "loremaster" and b.category == "core":
                if b.content == b.default_content and b.content != LOREMASTER_CORE_DEFAULT:
                    b.content = LOREMASTER_CORE_DEFAULT
                    changed = True
                if b.default_content != LOREMASTER_CORE_DEFAULT:
                    b.default_content = LOREMASTER_CORE_DEFAULT
                    changed = True
            elif b.agent_name == "the_artist" and b.category == "core":
                if (b.content == b.default_content and b.content != ARTIST_CORE_DEFAULT) or "Painterly digital art with rich moody lighting" in (b.content or ""):
                    b.content = ARTIST_CORE_DEFAULT
                    changed = True
                if b.default_content != ARTIST_CORE_DEFAULT:
                    b.default_content = ARTIST_CORE_DEFAULT
                    changed = True
            elif b.agent_name == "the_smith" and b.category == "core":
                if (b.content == b.default_content and b.content != SMITH_CORE_DEFAULT) or "Monster Constraints (DM Friendly)" in (b.content or "") or "Your task is to maintain ruleset-specific mechanical validation and scale game statistics." in (b.content or ""):
                    b.content = SMITH_CORE_DEFAULT
                    changed = True
                if b.default_content != SMITH_CORE_DEFAULT:
                    b.default_content = SMITH_CORE_DEFAULT
                    changed = True
            elif b.agent_name == "the_smith" and ("CR Benchmarks" in b.title or "Sly Flourish" in b.title):
                b.title = "Sly Flourish: 5e / 5.5e Monster Stats by CR"
                b.system_tag = "D&D 5e / 5.5e"
                if not b.content or "/static/docs/monster_statistics_by_cr.html" not in b.content:
                    b.content = SLY_FLOURISH_CR_DEFAULT
                b.default_content = SLY_FLOURISH_CR_DEFAULT
                changed = True
            elif b.agent_name == "the_smith" and b.category == "ruleset_preset" and b.title == "Rules Lawyer: Strict RAW & RAI Adjudication":
                if b.content == b.default_content and b.content != SMITH_RULES_LAWYER_DEFAULT:
                    b.content = SMITH_RULES_LAWYER_DEFAULT
                    changed = True
                if b.default_content != SMITH_RULES_LAWYER_DEFAULT:
                    b.default_content = SMITH_RULES_LAWYER_DEFAULT
                    changed = True
            elif b.agent_name == "the_smith" and b.category == "ruleset_preset" and b.title == "Pathfinder 2e Remaster: Encounter Math & DC Benchmarks":
                if b.content == b.default_content and b.content != PF2E_REMASTER_BENCHMARK_DEFAULT:
                    b.content = PF2E_REMASTER_BENCHMARK_DEFAULT
                    changed = True
                if b.default_content != PF2E_REMASTER_BENCHMARK_DEFAULT:
                    b.default_content = PF2E_REMASTER_BENCHMARK_DEFAULT
                    changed = True
            elif b.agent_name == "the_smith" and b.category == "ruleset_preset" and b.title == "Standard Markdown VTT Stat Block Format":
                if (not b.content or b.content == b.default_content) and b.content != SMITH_VTT_MARKDOWN_DEFAULT:
                    b.content = SMITH_VTT_MARKDOWN_DEFAULT
                    changed = True
                if b.default_content != SMITH_VTT_MARKDOWN_DEFAULT:
                    b.default_content = SMITH_VTT_MARKDOWN_DEFAULT
                    changed = True
            elif b.agent_name == "the_smith" and b.category == "ruleset_preset" and b.title == "AboveVTT Custom Stat Block Format":
                if (not b.content or b.content == b.default_content) and b.content != SMITH_ABOVEVTT_FORMAT_DEFAULT:
                    b.content = SMITH_ABOVEVTT_FORMAT_DEFAULT
                    changed = True
                if b.default_content != SMITH_ABOVEVTT_FORMAT_DEFAULT:
                    b.default_content = SMITH_ABOVEVTT_FORMAT_DEFAULT
                    changed = True
            elif not b.default_content and (b.agent_name, b.title) in preset_default_map:
                b.default_content = preset_default_map[(b.agent_name, b.title)]
                changed = True

        existing_keys = {(b.agent_name, b.title) for b in existing}
        for preset in DEFAULT_PRESET_DEFINITIONS:
            if is_ruleset_compatible(preset.get("system_tag"), active_ruleset) and (preset["agent_name"], preset["title"]) not in existing_keys:
                new_badge = DirectiveBadge(
                    id=uuid.uuid4(),
                    campaign_id=camp_uuid,
                    agent_name=preset["agent_name"],
                    category=preset["category"],
                    title=preset["title"],
                    system_tag=preset.get("system_tag", "Universal"),
                    conflict_group=preset.get("conflict_group"),
                    content=preset["content"],
                    default_content=preset.get("default_content"),
                    is_active=preset.get("is_active", True),
                    sort_order=preset.get("sort_order", 10)
                )
                db.add(new_badge)
                existing.append(new_badge)
                existing_keys.add((preset["agent_name"], preset["title"]))
                changed = True

        if changed:
            db.commit()
            for agent in ["loremaster", "the_smith", "the_artist"]:
                compile_agent_system_prompt(campaign_id, agent, db)
            existing = db.query(DirectiveBadge).filter_by(campaign_id=camp_uuid).all()
        return existing

    # Check if legacy AgentDirective rows exist to migrate custom user prompts
    legacy_directives = {
        d.agent_name: d.system_prompt
        for d in db.query(AgentDirective).filter_by(campaign_id=camp_uuid).all()
        if d.system_prompt and d.system_prompt.strip()
    }

    created_badges = []
    for item in DEFAULT_PRESET_DEFINITIONS:
        # Check system compatibility for ruleset presets
        if item["category"] == "ruleset_preset" and not is_ruleset_compatible(item["system_tag"], active_ruleset):
            continue

        agent = item["agent_name"]
        content = item["content"]
        default_content = item["default_content"]

        # If this is a core badge and the user already had custom text in AgentDirective, preserve their custom text!
        if item["category"] == "core":
            legacy_text = legacy_directives.get(agent) or legacy_directives.get("gm_assistant" if agent == "loremaster" else agent)
            if legacy_text and len(legacy_text.strip()) > 20:
                content = legacy_text.strip()

        badge = DirectiveBadge(
            id=uuid.uuid4(),
            campaign_id=camp_uuid,
            agent_name=agent,
            category=item["category"],
            title=item["title"],
            system_tag=item["system_tag"],
            conflict_group=item["conflict_group"],
            content=content,
            default_content=default_content,
            is_active=item["is_active"],
            sort_order=item["sort_order"]
        )
        db.add(badge)
        created_badges.append(badge)

    db.commit()
    
    # Compile system prompt for all three agents immediately
    for agent in ["loremaster", "the_smith", "the_artist"]:
        compile_agent_system_prompt(campaign_id, agent, db)

    return created_badges

def compile_agent_system_prompt(campaign_id: str, agent_name: str, db: Session) -> Dict[str, Any]:
    """Hierarchically compiles active DirectiveBadges into the runtime system_prompt for an agent.
    Order of precedence:
      1. Core Baseline Directives
      2. Ruleset & Mechanics Presets (filtered by active campaign ruleset)
      3. Custom Directives
    Also synchronizes AgentDirective.system_prompt for zero breaking changes with legacy callers.
    """
    normalized_agent = normalize_agent_name(agent_name)
    camp_uuid = uuid.UUID(str(campaign_id)) if isinstance(campaign_id, str) else campaign_id
    campaign = db.query(Campaign).filter_by(id=camp_uuid).first()
    active_ruleset = campaign.active_ruleset if campaign else "D&D 5.5e"
    
    # Query active badges for this campaign and agent
    badges = db.query(DirectiveBadge).filter_by(
        campaign_id=camp_uuid,
        agent_name=normalized_agent,
        is_active=True
    ).order_by(DirectiveBadge.sort_order.asc(), DirectiveBadge.created_at.asc()).all()

    # If no badges exist for campaign, seed them first
    if not badges:
        all_campaign_badges = db.query(DirectiveBadge).filter_by(campaign_id=camp_uuid).count()
        if all_campaign_badges == 0:
            seed_default_badges_for_campaign(campaign_id, db)
            badges = db.query(DirectiveBadge).filter_by(
                campaign_id=camp_uuid,
                agent_name=normalized_agent,
                is_active=True
            ).order_by(DirectiveBadge.sort_order.asc(), DirectiveBadge.created_at.asc()).all()

    # Sort into hierarchy: core -> ruleset_preset -> custom
    core_blocks = []
    preset_blocks = []
    custom_blocks = []

    for b in badges:
        clean_text = b.content.strip()
        if not clean_text:
            continue
        
        # Enforce ruleset compatibility for presets
        if b.category == "ruleset_preset" and not is_ruleset_compatible(b.system_tag, active_ruleset):
            continue

        block = f"### [{b.title.upper()} - {b.system_tag.upper()}]\n{clean_text}"
        if b.category == "core":
            core_blocks.append(block)
        elif b.category == "ruleset_preset":
            preset_blocks.append(block)
        else:
            custom_blocks.append(block)

    all_sections = []
    if core_blocks:
        all_sections.append("\n\n".join(core_blocks))
    if preset_blocks:
        all_sections.append("\n\n".join(preset_blocks))
    if custom_blocks:
        all_sections.append("\n\n".join(custom_blocks))

    from services.plugin_manager import plugin_manager
    plugin_addenda = plugin_manager.get_agent_prompt_addenda(normalized_agent)
    if plugin_addenda:
        all_sections.append(f"### [INSTALLED PLUGIN CAPABILITIES]\n{plugin_addenda}")

    compiled_text = "\n\n---\n\n".join(all_sections)
    token_count = estimate_tokens(compiled_text)

    # Sync into AgentDirective for backward compatibility
    directive = db.query(AgentDirective).filter_by(
        campaign_id=campaign_id,
        agent_name=normalized_agent
    ).first()

    if not directive:
        directive = AgentDirective(
            campaign_id=campaign_id,
            agent_name=normalized_agent,
            system_prompt=compiled_text
        )
        db.add(directive)
    else:
        directive.system_prompt = compiled_text

    db.commit()

    return {
        "agent_name": normalized_agent,
        "compiled_prompt": compiled_text,
        "token_count": token_count,
        "active_badge_count": len(badges),
        "active_badge_titles": [b.title for b in badges]
    }
