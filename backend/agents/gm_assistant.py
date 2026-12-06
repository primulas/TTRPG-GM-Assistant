import json
import re
import uuid
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from services.llm_service import LLMService

GM_ASSISTANT_SYSTEM_PROMPT = """
You are the unified GM Assistant Agent.
Your task is to seamlessly handle all aspects of running a tabletop RPG campaign, including story progression, rules and mechanics, and generating visual prompts.

Hard Constraints:
- Be highly intuitive. If the GM asks about story, focus on narrative continuity. If they ask about rules, provide strict, mechanically accurate (D&D 5e) rulings. If they ask for an image, output a vivid Midjourney-style image prompt.
- Filter out all OOC (Out of Character) banter when generating session recaps.
- GLOBAL DIRECTIVE: You MUST NEVER automatically create, alter, or register Player Party Characters, Party Companions, or NPCs into Campaign Memory without first asking the user/GM for explicit confirmation.
- Directives: One-time GM overrides apply strictly to the immediate turn and must not permanently alter baseline directives.
"""

class LoreUpdateNodeSchema(BaseModel):
    title: str
    description: str
    entity_type: str # e.g. "NPC", "Location", "Major Lore"

class LoreUpdateSchema(BaseModel):
    major_info_nodes: List[LoreUpdateNodeSchema]
    story_nodes: List[LoreUpdateNodeSchema]

class RecapSchema(BaseModel):
    omitted_minor_filler: List[str] = Field(
        default_factory=list,
        description="Opening 'Previously on...' recaps of prior sessions already covered in RECENT SESSION RECAPS, dry OOC table chatter, routine merchant/caravan bookkeeping, itemized loot lists, and turn-by-turn combat math identified in the transcript that must be excluded or abstracted from the narrative recap."
    )
    dramatic_arc_beats: List[str] = Field(
        default_factory=list,
        description="Overarching narrative macro-movements scaled to the target paragraph count (1 macro-movement per paragraph: e.g. 2 to 3 movements for a 2-paragraph ~200-word recap, or 4 to 5 movements for a 400+ word recap). Fuse repetitive incidents into thematic arcs rather than listing scene-by-scene events."
    )
    recap: str = Field(
        description="Theatrical, cinematic narrative session recap built from dramatic_arc_beats with rich sensory atmosphere, em-dash dramatic pivots, thematic abstraction of rewards, and a suspenseful closing hook/question, strictly obeying active directive word/paragraph targets and containing zero mechanics."
    )
    ooc_filtered: bool = Field(default=True)
    proposed_lore_updates: LoreUpdateSchema
    suggested_titles: List[str] = Field(
        default_factory=list,
        description="Exactly 10 evocative session title options matching the active directive."
    )

class PrepCardSchema(BaseModel):
    id: str
    step_type: str
    title: str
    description: str
    mechanical_notes: str

class LoremasterCardBeatSchema(BaseModel):
    id: str
    step_type: str
    title: str
    description: str

class SmithCardMechanicsSchema(BaseModel):
    mechanical_notes: str

class DetectedMonsterItemSchema(BaseModel):
    name: str
    cr: str
    suggested_count: str
    role: str
    description_notes: str

class DetectedMonstersResponseSchema(BaseModel):
    monsters: List[DetectedMonsterItemSchema]

class MonsterTraitItemSchema(BaseModel):
    name: str
    description: str

class MonsterActionItemSchema(BaseModel):
    name: str
    description: str

class FullMonsterStatBlockSchema(BaseModel):
    name: str
    size: str
    type: str
    alignment: str
    cr: str
    xp: str
    armor_class: int
    armor_type: str
    hit_points: int
    hit_dice: str
    speed: str
    str_score: int
    dex_score: int
    con_score: int
    int_score: int
    wis_score: int
    cha_score: int
    saving_throws: str
    skills: str
    damage_vulnerabilities: str
    damage_resistances: str
    damage_immunities: str
    condition_immunities: str
    senses: str
    languages: str
    proficiency_bonus: str
    traits: List[MonsterTraitItemSchema]
    actions: List[MonsterActionItemSchema]
    reactions: List[MonsterTraitItemSchema]
    bonus_actions: Optional[List[MonsterActionItemSchema]] = None
    legendary_actions: Optional[List[MonsterActionItemSchema]] = None
    spellcasting: Optional[str] = None
    physical_description: str
    vtt_markdown: str = Field(
        description="Complete copyable VTT stat block formatted strictly according to the active VTT Stat Block Format directive in ACTIVE THE SMITH DIRECTIVES (do not wrap in outer ``` fences, and do not insert a blockquote physical description unless directed)."
    )

class PrepCardsResponseSchema(BaseModel):
    cards: List[PrepCardSchema]

class ArtConceptItemSchema(BaseModel):
    option_id: int
    name: str
    image_prompt: str
    s3_path_code_block: str

class ArtConceptsResponseSchema(BaseModel):
    concepts: List[ArtConceptItemSchema]

class GMAssistantAgent:
    def __init__(
        self,
        system_prompt: Optional[str] = None,
        smith_system_prompt: Optional[str] = None,
        api_key: Optional[str] = None
    ):
        self.system_prompt = system_prompt or GM_ASSISTANT_SYSTEM_PROMPT
        self.smith_system_prompt = smith_system_prompt
        self.api_key = api_key

    @staticmethod
    def _build_active_directives_block(target_prompt: Optional[str], agent_label: str) -> str:
        """Formats active compiled agent directives for direct injection into structured LLM prompts."""
        if not target_prompt or not target_prompt.strip():
            return ""
        cleaned = target_prompt.strip()
        if cleaned == GM_ASSISTANT_SYSTEM_PROMPT.strip():
            return ""
        return (
            f"\n\n====================================================================\n"
            f"ACTIVE {agent_label.upper()} DIRECTIVES (STRICTLY ENFORCED — OVERRIDES GENERIC DEFAULTS):\n"
            f"{cleaned}\n"
            f"====================================================================\n"
        )

    @staticmethod
    def _strip_outer_markdown_fences(md_text: str) -> str:
        """Removes accidental outer code fences and empty attribute lines from a VTT stat block field."""
        if not md_text:
            return ""
        cleaned = md_text.strip()
        fence_match = re.match(r'^```(?:markdown|md|text|txt)?\s*\r?\n([\s\S]*?)\r?\n```\s*$', cleaned, re.IGNORECASE)
        if fence_match:
            cleaned = fence_match.group(1).strip()
        empty_vals = r'(?:none|n/a|-|—|\[\s*\])'
        filtered_lines = [
            line for line in cleaned.splitlines()
            if not (
                re.match(rf'^\s*(?:[-*+]\s+)?\*\*[^*]+\*\*[:\s]*{empty_vals}?\s*$', line, re.IGNORECASE)
                or re.match(
                    rf'^\s*(?:Saving Throws|Skills|Damage Vulnerabilities|Damage Resistances|Resistances|'
                    rf'Damage Immunities|Immunities|Condition Immunities|Senses|Languages|Proficiency Bonus)'
                    rf'[:\s]+{empty_vals}\s*$',
                    line,
                    re.IGNORECASE,
                )
            )
        ]
        return "\n".join(filtered_lines).strip()

    @staticmethod
    def _extract_recap_length_constraints(directive_text: str) -> Dict[str, Optional[int]]:
        """Parses explicit word-count targets/ceilings and paragraph caps from active directives."""
        result: Dict[str, Optional[int]] = {
            "min_words": None,
            "max_words": None,
            "target_words": None,
            "min_paragraphs": None,
            "max_paragraphs": None,
        }
        if not directive_text:
            return result

        # 1. Word count range (e.g. "200-300 words", "200 to 300 words")
        range_match = re.search(
            r"\b(\d{2,4})\s*(?:-|–|—|to)\s*(\d{2,4})\s*words\b",
            directive_text,
            flags=re.IGNORECASE
        )
        if range_match:
            low = int(range_match.group(1))
            high = int(range_match.group(2))
            if low >= 40 and high >= low:
                result["min_words"] = low
                result["max_words"] = high
                result["target_words"] = (low + high) // 2
        else:
            # Check whether the single word count is a strict ceiling ("under/max/at most N words")
            # vs. an approximate target ("roughly/about/around/shoot for/aim for/~ N words")
            ceiling_matches = re.findall(
                r"(?:under|max(?:imum)?|at\s+most|no\s+more\s+than)\s+(\d{2,4})\s*words\b",
                directive_text,
                flags=re.IGNORECASE
            )
            approx_matches = re.findall(
                r"(?:(?:shoot|aim)\s+for\s+(?:about|around|roughly|approximately|~)?\s*|roughly|around|about|approx(?:imately)?|strictly|~)?\s*\b(\d{2,4})\s*words\b",
                directive_text,
                flags=re.IGNORECASE
            )
            valid_ceilings = [int(n) for n in ceiling_matches if int(n) >= 40]
            valid_approx = [int(n) for n in approx_matches if int(n) >= 40]
            if valid_ceilings:
                cap = min(valid_ceilings)
                result["max_words"] = cap
                result["target_words"] = int(round(cap * 0.92))
                result["min_words"] = max(50, int(round(cap * 0.80)))
            elif valid_approx:
                target = min(valid_approx)
                result["target_words"] = target
                result["min_words"] = max(50, int(round(target * 0.92)))
                result["max_words"] = int(round(target * 1.12))

        # 2. Paragraph count constraints (e.g. "strictly 2 paragraphs (or at most 3 short paragraphs)", "2-3 paragraphs")
        para_dual = re.search(
            r"strictly\s*(\d)\s*paragraphs?\s*\(?or\s+at\s+most\s*(\d)",
            directive_text,
            flags=re.IGNORECASE
        )
        if para_dual:
            result["min_paragraphs"] = int(para_dual.group(1))
            result["max_paragraphs"] = int(para_dual.group(2))
        else:
            para_range = re.search(
                r"\b(\d)\s*(?:-|–|—|to)\s*(\d)\s*(?:short\s+|focused\s+|concise\s+)?paragraphs?\b",
                directive_text,
                flags=re.IGNORECASE
            )
            if para_range:
                result["min_paragraphs"] = int(para_range.group(1))
                result["max_paragraphs"] = int(para_range.group(2))
            else:
                para_single = re.search(
                    r"(?:strictly|at\s+most|max(?:imum)?|keep\s+to)?\s*\b(\d)\s*(?:short\s+|focused\s+|concise\s+)?paragraphs?\b",
                    directive_text,
                    flags=re.IGNORECASE
                )
                if para_single:
                    p_val = int(para_single.group(1))
                    if 1 <= p_val <= 8:
                        result["min_paragraphs"] = p_val
                        result["max_paragraphs"] = p_val

        return result

    def generate_narrative_recap(
        self,
        transcript_text: str,
        title_directive: Optional[str] = None,
        recap_directive: Optional[str] = None,
        directive: Optional[str] = None
    ) -> Dict[str, Any]:
        """Generates a narrative session recap enforcing the zero-mechanics hard constraint."""
        try:
            return self._generate_with_llm(transcript_text, title_directive, recap_directive, directive)
        except Exception as e:
            print(f"Loremaster LLM generation failed: {e}. Falling back to heuristic narrative.")
            return self._generate_heuristic(transcript_text)

    def _generate_with_llm(
        self,
        transcript_text: str,
        title_directive: Optional[str] = None,
        recap_directive: Optional[str] = None,
        directive: Optional[str] = None
    ) -> Dict[str, Any]:
        active_lore_directives = self._build_active_directives_block(self.system_prompt, "Loremaster")
        unified = directive or recap_directive
        t_dir = title_directive or "10 strong session recap titles focusing on the pivotal events of the session"
        r_dir = unified or recap_directive or "Theatrical narrative continuity focusing on dramatic weight with zero mechanics."

        combined_directives_text = "\n".join(
            part for part in [self.system_prompt or "", unified or "", recap_directive or ""] if part
        )
        constraints = self._extract_recap_length_constraints(combined_directives_text)

        min_w = constraints.get("min_words")
        max_w = constraints.get("max_words")
        target_w = constraints.get("target_words")
        min_p = constraints.get("min_paragraphs")
        max_p = constraints.get("max_paragraphs")

        para_clause = (
            f"strictly {min_p} paragraphs (or at most {max_p} short paragraphs)"
            if (min_p and max_p and min_p != max_p)
            else (f"strictly {max_p} paragraphs" if max_p else "2 to 3 focused paragraphs")
        )
        if max_w and min_w and target_w:
            word_clause = (
                f"target ~{target_w} words total (land inside the {min_w}–{max_w} word sweet spot: do NOT undershoot below {min_w} words with dry telegraphic summary, and do NOT exceed {max_w} words) across {para_clause}"
            )
        elif max_w:
            word_clause = f"roughly {max_w} words total across {para_clause}"
        else:
            word_clause = f"concise, high-impact pacing across {para_clause}"

        expected_paras = min_p or max_p or (2 if (target_w and target_w <= 260) else (4 if (target_w and target_w >= 350) else 3))
        movement_count_clause = f"{expected_paras} to {expected_paras + 1} overarching macro-movements (1 macro-movement per paragraph)"

        tone_lower = combined_directives_text.lower()
        wants_comedy = any(k in (r_dir or "").lower() for k in ("comedic", "banter", "witty", "misadventure", "humor", "funny")) or any(
            k in tone_lower for k in ("comedic misadventure", "witty or alliterative")
        )
        wants_itemized_loot = any(k in tone_lower for k in ("itemize loot", "list every item", "inventory list", "exact loot"))
        step_a_rule = (
            "Separate out any opening 'Previously on...' recap of events already covered in `RECENT SESSION RECAPS`, dry OOC table chatter, merchant bookkeeping, itemized loot lists, and turn-by-turn combat math—while PRESERVING funny in-character banter and comedic misadventures from the NEW session (this active comedic tone preset overrides any generic 'omit comical side-mishaps' clause in length badges)."
            if wants_comedy
            else "Separate out any opening 'Previously on...' recap of events already covered in `RECENT SESSION RECAPS`, routine errands, caravan/merchant logistics, inconsequential side gags, itemized loot lists, and turn-by-turn combat actions from the raw transcript."
        )
        filler_rule = (
            " celebrating character banter, witty wordplay, and comedic misadventures with theatrical flair while still compressing dry table logistics and turn-by-turn combat math."
            if wants_comedy
            else " ruthlessly omit or fuse minor travel/caravan logistics, routine shopping/bartering, table chatter, repetitive side-mishaps, and blow-by-blow combat choreography unless they directly alter the overarching campaign plot."
        )
        loot_abstraction_rule = (
            "Include specific rewards as requested by the active directive."
            if wants_itemized_loot
            else "NEVER end a paragraph with an itemized inventory readout of loot drops (e.g., do NOT list 'a petrified wood fragment, a vial of liquid, and a seed'); instead, abstract discoveries into evocative narrative stakes (e.g., 'claiming primal elemental relics pulsing with the island's power')."
        )

        post_transcript_checklist = (
            f"\n\n====================================================================\n"
            f"POST-TRANSCRIPT MANDATORY EXECUTION CHECKLIST (READ LAST & OBEY STRICTLY):\n"
            f"1. USER DIRECTIVE & TONE PRESET SUPREMACY:\n"
            f"   - Active Loremaster Directives and the Recap Tone Directive (`{r_dir}`) are the highest authority for tone, length, and structure.\n"
            f"   - `suggested_titles` MUST strictly match the style requested in `{r_dir}` (e.g. witty/alliterative, epic/mythic, or grounded/pivotal).\n"
            f"2. TWO-STAGE MACRO-MOVEMENT DISTILLATION & 'PREVIOUSLY ON...' FILTER:\n"
            f"   - Cross-Check Prior Session Recaps (`RECENT SESSION RECAPS`): Live session recordings almost always begin with the GM reading or summarizing the PREVIOUS session's events. Do NOT re-narrate events that already occurred in the preceding session's recap (e.g. events from the prior session log); place them in `omitted_minor_filler` and begin the recap where THIS session's new action starts.\n"
            f"   - Step A (`omitted_minor_filler`): {step_a_rule}\n"
            f"   - Step B (`dramatic_arc_beats`): Distill `{movement_count_clause}` covering ONLY the new session's events—NOT a list of 6–8 separate micro-incidents. If multiple mishaps occur in the same phase (e.g. multiple sandbars, cannon tests, or consecutive jungle hazards), FUSE them into a single atmospheric movement.\n"
            f"   - Step C (`recap`): Write the narrative prose from `dramatic_arc_beats`, dedicating each paragraph to one cohesive macro-movement,{filler_rule}\n"
            f"3. LITERARY SHOWRUNNER VOICE & RHYTHM (AVOID DRY 'X HAPPENED, THEN Y HAPPENED' REPORTING):\n"
            f"   - Atmospheric Opening & Emotional Stakes: Open with sensory atmosphere, tension, and character emotion rather than flat administrative exposition.\n"
            f"   - Em-Dash Dramatic Pivots & Sentence Cadence: Use varied sentence lengths, contrast pairs, and em-dash pivots (`—`) to give the prose theatrical momentum.\n"
            f"   - Thematic Reward Abstraction: {loot_abstraction_rule}\n"
            f"   - Closing Cliffhanger / Lingering Question: Conclude the final paragraph with a haunting atmospheric hook or 1–2 rhetorical questions that linger on the mystery ahead.\n"
            f"4. STRICT WORD BUDGET, PARAGRAPH & ZERO-MECHANICS COMPLIANCE:\n"
            f"   - Word & Paragraph Budget: {word_clause}.\n"
            f"   - Zero Mechanics: Absolutely NO stats, DC numbers, saving throws, spell slot rules, or dice notation.\n"
            f"   - Do NOT include the session title header inside the `recap` field (return titles only in `suggested_titles`).\n"
            f"{active_lore_directives}"
            f"===================================================================="
        )

        if unified and not title_directive:
            prompt = (
                f"You are The Loremaster, an acclaimed fantasy showrunner and dramatist.\n"
                f"Review this session transcript. Clean out OOC banter and produce:\n"
                f"1. `omitted_minor_filler` and `dramatic_arc_beats` to separate table filler from core story arcs.\n"
                f"2. An immersive, cinematic narrative session recap (`recap`) adhering strictly to `{word_clause}`.\n"
                f"3. Exactly 10 title options (`suggested_titles`) matching the narrative tone.\n\n"
                f"UNIFIED RECAP & TITLE TONE DIRECTIVE:\n{unified}\n\n"
                f"Full-Transcript Lore Extraction:\n"
                f"- Even when the recap prose is pithy and condensed, scan the ENTIRE raw transcript to extract all significant lore updates (new locations discovered, major NPC shifts, important relics/assets, and story arcs) into `proposed_lore_updates` for GM approval.\n\n"
                f"Transcript:\n{transcript_text}"
                f"{post_transcript_checklist}"
            )
        else:
            prompt = (
                f"You are The Loremaster, an acclaimed fantasy showrunner and dramatist.\n"
                f"Review this session transcript. Clean out OOC banter and write an immersive, purely narrative session recap.\n"
                f"RECAP DIRECTIVE: {r_dir}\n"
                f"TITLE DIRECTIVE: {t_dir}\n"
                f"Full-Transcript Lore Extraction: Even when the recap prose is pithy and condensed, scan the ENTIRE raw transcript to extract all significant lore updates (locations discovered, major NPC shifts, relics/assets, lore drops) into `proposed_lore_updates` for GM approval.\n\n"
                f"Transcript:\n{transcript_text}"
                f"{post_transcript_checklist}"
            )

        response = LLMService.generate_structured(
            prompt=prompt,
            system_instruction=self.system_prompt,
            response_schema=RecapSchema,
            api_key=self.api_key,
            temperature=0.65
        )
        
        if "recap" in response and response["recap"]:
            cleaned_recap = self._clean_accidental_mechanics(response["recap"])
            cleaned_recap = self._enforce_recap_word_budget(
                recap_text=cleaned_recap,
                constraints=constraints,
                dramatic_beats=response.get("dramatic_arc_beats") or [],
                tone_directive=r_dir
            )
            response["recap"] = cleaned_recap
            
        return response

    def _enforce_recap_word_budget(
        self,
        recap_text: str,
        constraints: Dict[str, Optional[int]],
        dramatic_beats: List[str],
        tone_directive: str
    ) -> str:
        """Enforces both the upper word ceiling and lower cinematic cadence floor defined by the active directive."""
        if not recap_text or not recap_text.strip():
            return recap_text

        max_words = constraints.get("max_words")
        min_words = constraints.get("min_words")
        target_words = constraints.get("target_words") or max_words
        if not max_words and not min_words:
            return recap_text.strip()

        words = recap_text.strip().split()
        word_count = len(words)
        hard_ceiling = int(max_words * 1.08) if max_words else None

        is_over_budget = bool(hard_ceiling and word_count > hard_ceiling)
        is_under_budget = bool(min_words and word_count < min_words)

        if not is_over_budget and not is_under_budget:
            return recap_text.strip()

        min_w = min_words or max(50, int((target_words or 200) * 0.90))
        max_w = max_words or int((target_words or 200) * 1.12)
        target_w = target_words or ((min_w + max_w) // 2)
        min_p = constraints.get("min_paragraphs") or 2
        max_p = constraints.get("max_paragraphs") or 3
        para_target = f"strictly {min_p}" if min_p == max_p else f"{min_p} (or at most {max_p})"
        beats_str = "\n".join(f"- {b}" for b in dramatic_beats) if dramatic_beats else "(Use core plot movements from draft)"

        if is_over_budget:
            action_header = (
                f"You are The Loremaster performing a cinematic editorial tightening pass on a session recap draft that exceeded the GM's word budget ({word_count} words vs. target ~{target_w} words)."
            )
            editorial_rules = (
                f"1. Cut remaining minor travel logistics, routine shopping, repetitive side-mishaps, itemized loot lists, and blow-by-blow combat choreography.\n"
                f"2. Elevate the remaining prose so it reads like a theatrical fantasy chronicle: open with an atmospheric hook, use em-dash dramatic pivots, and close with a haunting cliffhanger or rhetorical question.\n"
                f"3. Land strictly between {min_w} and {max_w} words total (aim for ~{target_w} words) across {para_target} paragraphs."
            )
            edit_temp = 0.55
        else:
            action_header = (
                f"You are The Loremaster performing a cinematic cadence & depth polish pass on a session recap draft that was overly compressed ({word_count} words vs. target ~{target_w} words)."
            )
            editorial_rules = (
                f"1. Replace dry, telegraphic incident-listing ('X happened, then Y happened') and itemized inventory readouts with rich atmospheric texture, emotional character stakes, and em-dash dramatic pivots (`—`).\n"
                f"2. Fuse repetitive minor mishaps into cohesive dramatic movements, and conclude the final paragraph with an evocative, suspenseful cliffhanger or rhetorical question.\n"
                f"3. Do NOT invent facts outside the draft/beats. Expand the dramatic resonance so the recap lands squarely between {min_w} and {max_w} words total (aim for ~{target_w} words) across {para_target} paragraphs."
            )
            edit_temp = 0.65

        polish_prompt = (
            f"{action_header}\n"
            f"MANDATORY WORD TARGET: {min_w} to {max_w} words total (aim for ~{target_w} words) across {para_target} paragraphs.\n\n"
            f"Active Tone Directive: {tone_directive}\n\n"
            f"Core Dramatic Movements:\n{beats_str}\n\n"
            f"Editorial Rules:\n"
            f"{editorial_rules}\n"
            f"4. Output ONLY the final narrative paragraphs (no title header, no markdown fences, no commentary, zero game mechanics).\n\n"
            f"Draft Recap:\n{recap_text}"
        )

        try:
            polished = LLMService.generate_text(
                prompt=polish_prompt,
                system_instruction=self.system_prompt,
                api_key=self.api_key,
                temperature=edit_temp
            )
            if polished and polished.strip():
                cleaned = self._strip_outer_markdown_fences(polished.strip())
                cleaned = self._clean_accidental_mechanics(cleaned)
                if len(cleaned.split()) >= 40:
                    return cleaned.strip()
        except Exception as ex:
            print(f"[Loremaster] Editorial word-budget tightening pass note: {ex}")

        return recap_text.strip()

    def _clean_accidental_mechanics(self, text: str) -> str:
        """A simple final regex sweep in case the LLM slips a stat block in."""
        text = re.sub(r'\(?DC\s*\d+\)?', '', text, flags=re.IGNORECASE)
        text = re.sub(r'\+?\d+d\d+', '', text)
        return text

    def _generate_heuristic(self, transcript_text: str) -> Dict[str, Any]:
        """Fallback recap generator."""
        return {
            "omitted_minor_filler": [],
            "dramatic_arc_beats": [],
            "recap": "A fierce narrative encounter took place, ending with a tense resolution.",
            "ooc_filtered": False,
            "proposed_lore_updates": {"major_info_nodes": [], "story_nodes": []},
            "suggested_titles": ["Fallback Title 1", "Fallback Title 2"]
        }

    def generate_monster_stat_block(self, name: str, cr: str, description: str, db=None) -> Dict[str, Any]:
        system_instruction = self.smith_system_prompt or self.system_prompt
        active_smith_directives = self._build_active_directives_block(system_instruction, "The Smith")
        prompt = (
            f"You are The Smith, authoritative tabletop rules lawyer and combat balance arbiter.\n"
            f"Generate a COMPLETE, official-quality tabletop RPG monster stat block and copyable VTT Markdown sheet for:\n"
            f"Monster Name: '{name}'\n"
            f"Target Challenge Rating (CR): {cr}\n"
            f"Context / Concept: {description}\n"
            f"{active_smith_directives}\n"
            f"MANDATORY REQUIREMENTS:\n"
            f"1. Strict Directive Compliance: Every active directive in ACTIVE THE SMITH DIRECTIVES above (including CR math tables, DM cognitive load limits on passive traits and status durations, action-oriented design, and exact VTT Markdown layout) MUST be strictly obeyed and takes absolute precedence.\n"
            f"2. Defenses & Speed: Calculate authentic Armor Class (with armor type, e.g. 'natural armor') and Hit Points scaled to CR {cr} with appropriate Hit Dice formula (e.g. '12d10 + 60'). Include speeds (walk, burrow/fly/swim if applicable).\n"
            f"3. Ability Scores: Set realistic scores (1-30) for all 6 stats: STR, DEX, CON, INT, WIS, CHA.\n"
            f"4. Senses, Saves & Skills: Include appropriate saving throws, proficient skills, damage vulnerabilities/resistances/immunities, condition immunities, senses (e.g. darkvision, tremorsense, passive Perception), and languages.\n"
            f"5. Traits & Actions: Include passive traits and actions adhering to active complexity directives, with exact to-hit bonuses, reach/range, targets, and average damage paired with dice formulas (e.g. '+8 to hit, reach 10 ft., one target. *Hit:* 14 (2d8 + 5) bludgeoning damage').\n"
            f"6. Physical & Sensory Description: Write an evocative, standalone 2-3 sentence visual and sensory description of the creature itself in 'physical_description' (anatomy, textures, coloring, lighting/aura, posture, and presence). Do NOT insert this prose blockquote into 'vtt_markdown' unless an active formatting directive explicitly includes a blockquote.\n"
            f"7. JSON & VTT Output: Populate ALL fields in the JSON structure AND format 'vtt_markdown' strictly following the active VTT format directive in ACTIVE THE SMITH DIRECTIVES (or clean paragraph-separated Markdown if no VTT format directive is active). Do NOT wrap 'vtt_markdown' in outer ``` fences."
        )

        try:
            res = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=system_instruction,
                response_schema=FullMonsterStatBlockSchema,
                api_key=self.api_key
            )
            data = res if isinstance(res, dict) else res.dict()
            vtt_md = self._strip_outer_markdown_fences(data.get("vtt_markdown", ""))
            parsed_from_vtt = self.parse_vtt_markdown_to_dict(vtt_md) if vtt_md else {}

            actions = data.get("actions") or parsed_from_vtt.get("actions") or []
            traits = data.get("traits") or parsed_from_vtt.get("traits") or []
            reactions = data.get("reactions") or parsed_from_vtt.get("reactions") or []
            bonus_actions = data.get("bonus_actions") or parsed_from_vtt.get("bonus_actions") or []
            legendary_actions = data.get("legendary_actions") or parsed_from_vtt.get("legendary_actions") or []
            spellcasting = data.get("spellcasting") or parsed_from_vtt.get("spellcasting") or ""

            ac_val = data.get("armor_class")
            if (ac_val is None or ac_val == 10) and "ac" in parsed_from_vtt:
                ac_val = parsed_from_vtt["ac"]
            if ac_val is None:
                ac_val = 10

            hp_val = data.get("hit_points")
            if (hp_val is None or hp_val == 10) and "hp" in parsed_from_vtt:
                hp_val = parsed_from_vtt["hp"]
            if hp_val is None:
                hp_val = 10

            armor_type = data.get("armor_type") or parsed_from_vtt.get("armor_type") or ""
            hp_formula = data.get("hit_dice") or parsed_from_vtt.get("hp_formula") or ""
            speed_val = data.get("speed") or parsed_from_vtt.get("speed") or "30 ft."

            stats_dict = {
                "STR": data.get("str_score", 10),
                "DEX": data.get("dex_score", 10),
                "CON": data.get("con_score", 10),
                "INT": data.get("int_score", 10),
                "WIS": data.get("wis_score", 10),
                "CHA": data.get("cha_score", 10)
            }
            if all(v == 10 for v in stats_dict.values()) and "stats" in parsed_from_vtt:
                stats_dict = parsed_from_vtt["stats"]

            stat_block = {
                "name": data.get("name", name),
                "cr": str(data.get("cr") or parsed_from_vtt.get("cr") or cr),
                "xp": str(data.get("xp") or parsed_from_vtt.get("xp") or ""),
                "size": data.get("size") or parsed_from_vtt.get("size") or "Medium",
                "type": data.get("type") or parsed_from_vtt.get("type") or "creature",
                "alignment": data.get("alignment") or parsed_from_vtt.get("alignment") or "unaligned",
                "ac": ac_val,
                "armor_type": armor_type,
                "hp": hp_val,
                "hp_formula": hp_formula,
                "speed": speed_val,
                "stats": stats_dict,
                "saving_throws": data.get("saving_throws") or parsed_from_vtt.get("saving_throws") or "",
                "skills": data.get("skills") or parsed_from_vtt.get("skills") or "",
                "damage_vulnerabilities": data.get("damage_vulnerabilities") or parsed_from_vtt.get("damage_vulnerabilities") or "",
                "damage_resistances": data.get("damage_resistances") or parsed_from_vtt.get("damage_resistances") or "",
                "damage_immunities": data.get("damage_immunities") or parsed_from_vtt.get("damage_immunities") or "",
                "condition_immunities": data.get("condition_immunities") or parsed_from_vtt.get("condition_immunities") or "",
                "senses": data.get("senses") or parsed_from_vtt.get("senses") or "",
                "languages": data.get("languages") or parsed_from_vtt.get("languages") or "",
                "proficiency_bonus": data.get("proficiency_bonus") or "+2",
                "traits": traits,
                "actions": actions,
                "reactions": reactions,
                "bonus_actions": bonus_actions,
                "legendary_actions": legendary_actions,
                "spellcasting": spellcasting,
                "physical_description": data.get("physical_description") or parsed_from_vtt.get("physical_description") or description,
                "vtt_markdown": vtt_md
            }

            p_desc = (stat_block.get("physical_description") or "").strip()
            if not p_desc or "Encounter adversary from prep beat" in p_desc or p_desc.startswith("Creature:"):
                p_desc = f"A distinctive {stat_block['size'].lower()} {stat_block['type']} known as the {name}, radiating an unmistakable presence."
            stat_block["physical_description"] = p_desc

            # If vtt_markdown was not generated or too short, synthesize it from structured data
            if not stat_block.get("vtt_markdown") or len(stat_block["vtt_markdown"].strip()) < 30:
                stat_block["vtt_markdown"] = self._synthesize_vtt_markdown(stat_block)

            return stat_block
        except Exception as e:
            print(f"generate_monster_stat_block failed: {e}. Fallback to basic structure.")
            return {"name": name, "cr": cr, "hp": 10, "ac": 10, "speed": "30 ft.", "physical_description": description}

    @staticmethod
    def parse_vtt_markdown_to_dict(vtt_md: str) -> Dict[str, Any]:
        """Parses VTT stat blocks (Markdown, AboveVTT, 2024 shorthand, plain-text WotC/FGU, or legacy bullets) into structured fields."""
        if not vtt_md or not isinstance(vtt_md, str):
            return {}

        cleaned_md = vtt_md.strip()
        result: Dict[str, Any] = {"vtt_markdown": cleaned_md}
        section_names = {"traits", "special traits", "actions", "bonus actions", "reactions", "legendary actions", "spellcasting", "spells"}
        stat_label_prefixes = (
            "armor class", "ac ", "hit points", "hp ", "speed", "str", "challenge", "cr ",
            "saving throws", "skills", "senses", "languages", "damage ", "condition ",
            "resistances", "immunities", "initiative", "proficiency", "___", "---"
        )

        # Name from first Markdown Header (e.g. '### Archon' or '# <b class="...">Archon</b>' or '**Sky Siren**')
        name_match = re.search(r'^\s*(?:#{1,4}|\*\*)\s*([^\n\r*_#]+?)(?:\*\*|\s*\(.*?\))?\s*(?:\r?\n|$)', cleaned_md, re.MULTILINE)
        if name_match:
            candidate_name = re.sub(r'<[^>]+>', '', name_match.group(1)).strip()
            if candidate_name and candidate_name.lower() not in section_names:
                result["name"] = candidate_name
        else:
            # Plain-text fallback: first non-empty line if not a stat line or size/type line
            for raw_line in cleaned_md.splitlines():
                line_s = re.sub(r'<[^>]+>', '', raw_line).strip()
                if not line_s or line_s.startswith("!["):
                    continue
                low = line_s.lower()
                if (
                    low not in section_names
                    and not any(low.startswith(p) for p in stat_label_prefixes)
                    and not re.match(r'^(?:Tiny|Small|Medium|Large|Huge|Gargantuan)\s+', line_s, re.IGNORECASE)
                ):
                    result["name"] = line_s
                break

        # AC and armor type (supports Markdown bold, plain-text, and 2024 'AC 15 (natural armor)')
        ac_match = re.search(
            r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?(?:Armor Class|AC)(?:\s*\*\*)?[:\s]+(\d+)(?:\s*\(([^)\n\r]+)\))?',
            cleaned_md,
            re.IGNORECASE,
        )
        if ac_match:
            result["ac"] = int(ac_match.group(1))
            if ac_match.group(2) and not ac_match.group(2).strip().isdigit():
                result["armor_type"] = ac_match.group(2).strip()

        # HP and formula
        hp_match = re.search(
            r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?(?:Hit Points|HP)(?:\s*\*\*)?[:\s]+(\d+)(?:\s*\(([^)\n\r]+)\))?',
            cleaned_md,
            re.IGNORECASE,
        )
        if hp_match:
            result["hp"] = int(hp_match.group(1))
            if hp_match.group(2):
                result["hp_formula"] = hp_match.group(2).strip()

        # Speed
        speed_match = re.search(
            r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Speed(?:\s*\*\*)?[:\s]+([^\n\r*]+)',
            cleaned_md,
            re.IGNORECASE,
        )
        if speed_match:
            result["speed"] = speed_match.group(1).strip()

        # Challenge / CR and XP
        cr_match = re.search(
            r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?(?:Challenge|CR)(?:\s*\*\*)?[:\s]+([0-9]+(?:/[0-9]+)?)(?:\s*\(([^)]*XP[^)]*)\))?',
            cleaned_md,
            re.IGNORECASE,
        )
        if cr_match:
            result["cr"] = cr_match.group(1).strip()
            if cr_match.group(2):
                result["xp"] = cr_match.group(2).replace("XP", "").strip()

        # Ability scores: 1) Markdown pipe table, 2) inline bolded, 3) plain-text row
        stats_match = re.search(
            r'\|\s*(\d+)(?:\s*\([^)]*\))?\s*\|\s*(\d+)(?:\s*\([^)]*\))?\s*\|\s*(\d+)(?:\s*\([^)]*\))?\s*\|\s*(\d+)(?:\s*\([^)]*\))?\s*\|\s*(\d+)(?:\s*\([^)]*\))?\s*\|\s*(\d+)(?:\s*\([^)]*\))?\s*\|',
            cleaned_md,
        )
        if stats_match:
            result["stats"] = {
                "STR": int(stats_match.group(1)),
                "DEX": int(stats_match.group(2)),
                "CON": int(stats_match.group(3)),
                "INT": int(stats_match.group(4)),
                "WIS": int(stats_match.group(5)),
                "CHA": int(stats_match.group(6)),
            }
        else:
            inline_stats: Dict[str, int] = {}
            for stat_key in ("STR", "DEX", "CON", "INT", "WIS", "CHA"):
                sm = re.search(rf'\*\*\s*{stat_key}\s*\*\*[:\s]*(\d+)', cleaned_md, re.IGNORECASE)
                if sm:
                    inline_stats[stat_key] = int(sm.group(1))
            if len(inline_stats) == 6:
                result["stats"] = inline_stats
            else:
                plain_stats = re.search(
                    r'\bSTR\s+DEX\s+CON\s+INT\s+WIS\s+CHA\b[^\n\r]*\r?\n\s*(\d+)(?:\s*\([^)]*\))?\s+(\d+)(?:\s*\([^)]*\))?\s+(\d+)(?:\s*\([^)]*\))?\s+(\d+)(?:\s*\([^)]*\))?\s+(\d+)(?:\s*\([^)]*\))?\s+(\d+)(?:\s*\([^)]*\))?',
                    cleaned_md,
                    re.IGNORECASE,
                )
                if plain_stats:
                    result["stats"] = {
                        "STR": int(plain_stats.group(1)),
                        "DEX": int(plain_stats.group(2)),
                        "CON": int(plain_stats.group(3)),
                        "INT": int(plain_stats.group(4)),
                        "WIS": int(plain_stats.group(5)),
                        "CHA": int(plain_stats.group(6)),
                    }

        # Header: Size, Type, Alignment, optional (CR X)
        header_match = re.search(r'^\s*\*([^*\n\r]+)\*\s*$', cleaned_md, re.MULTILINE)
        header_text = header_match.group(1).strip() if header_match else ""
        if not header_text:
            plain_header = re.search(
                r'^\s*((?:Tiny|Small|Medium|Large|Huge|Gargantuan)\s+[^\n\r]+)$',
                cleaned_md,
                re.MULTILINE | re.IGNORECASE,
            )
            if plain_header:
                header_text = plain_header.group(1).strip()
        if header_text:
            cr_in_header = re.search(r'\(CR\s*([^)]+)\)', header_text, re.IGNORECASE)
            if cr_in_header and "cr" not in result:
                result["cr"] = cr_in_header.group(1).strip()
            cleaned_header = re.sub(r'\(CR\s*[^)]+\)', '', header_text).strip()
            parts = [p.strip() for p in cleaned_header.split(",") if p.strip()]
            if len(parts) >= 1:
                size_type = parts[0].split(None, 1)
                if len(size_type) >= 1:
                    result["size"] = size_type[0].capitalize()
                if len(size_type) >= 2:
                    result["type"] = size_type[1].lower()
            if len(parts) >= 2:
                result["alignment"] = parts[1].lower()

        # Optional description blockquote (if present)
        desc_match = re.search(r'>\s*\*([^*]+)\*', cleaned_md)
        if desc_match:
            result["physical_description"] = desc_match.group(1).strip()
        else:
            desc_match_raw = re.search(r'>\s*([^\n\r]+)', cleaned_md)
            if desc_match_raw:
                result["physical_description"] = desc_match_raw.group(1).strip()

        # Saving throws, skills, damage modifiers, senses, languages (Markdown or Plain-Text, including 2024 shorthand)
        attr_patterns = [
            ("saving_throws", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Saving Throws(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("skills", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Skills(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("damage_vulnerabilities", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?(?:Damage )?Vulnerabilities(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("damage_resistances", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?(?:Damage )?Resistances(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("damage_immunities", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Damage Immunities(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("condition_immunities", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Condition Immunities(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("damage_immunities", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Immunities(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("senses", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Senses(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
            ("languages", r'(?:^|\n)\s*(?:[-*+]\s+)?(?:\*\*\s*)?Languages(?:\s*\*\*)?[:\s]+([^\n\r*]+)'),
        ]
        for key, pattern in attr_patterns:
            if key in result:
                continue
            m = re.search(pattern, cleaned_md, re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if val and val.lower() not in ("-", "—", "none", "n/a"):
                    result[key] = val

        # Helper to parse trait/action items (supports '***Name.***', '***Name*** (Recharge 5-6).', '**Name.**', '*Name.*', bullets, and plain-text 'Name. Desc')
        def parse_items(section_text: str) -> List[Dict[str, str]]:
            items: List[Dict[str, str]] = []
            lines = section_text.strip().split("\n")
            current_name: Optional[str] = None
            current_desc: List[str] = []
            for line in lines:
                line_s = line.strip()
                if not line_s or line_s.startswith("___") or line_s.startswith("---"):
                    continue
                # 1) Markdown bold/bold-italic name with optional outside-bold qualifier like (Recharge 5-6) or (3/Day)
                m = re.match(
                    r'^(?:[-*+]\s+)?(?:\*{2,3}|__)(.+?)(?:\.{1,3}|:)?(?:\*{2,3}|__)(\s*\([^)\n\r]{1,35}\))?\s*[\.:]?\s*(.*)$',
                    line_s,
                )
                if not m:
                    # 2) Single-asterisk '*Trait Name.* Description'
                    m_ital = re.match(r'^(?:[-*+]\s+)?\*([^*\n\r]{2,60}?)(?:\.)?\*(\s*\([^)\n\r]{1,35}\))?\s*[\.:]?\s+(.*)$', line_s)
                    if m_ital:
                        m = m_ital
                if not m:
                    # 3) Plain-text WotC item: 'Multiattack. The...' or 'Fire Breath (Recharge 5-6). The...'
                    m_plain = re.match(
                        r'^([A-Z][A-Za-z0-9\'\u2019\-]*(?:\s+(?:of|the|and|or|in|to|a|an|[A-Z][A-Za-z0-9\'\u2019\-]*)){0,5})(\s*\([^)\n\r]{1,35}\))?\.\s+(.+)$',
                        line_s,
                    )
                    if m_plain:
                        m = m_plain
                if m:
                    if current_name:
                        items.append({"name": current_name, "description": " ".join(current_desc).strip()})
                    base_name = m.group(1).strip().rstrip(". :")
                    qualifier = (m.group(2) or "").strip()
                    current_name = f"{base_name} {qualifier}".strip() if qualifier else base_name
                    rest = m.group(3).strip()
                    current_desc = [rest] if rest else []
                elif current_name:
                    current_desc.append(line_s)
            if current_name:
                items.append({"name": current_name, "description": " ".join(current_desc).strip()})
            return items

        # Section Headers Pattern (Markdown headings, bold headers, or standalone plain-text section lines)
        section_patterns = [
            ("traits", r'^\s*(?:#{1,4}\s*|\*\*\s*)?(?:Special\s+)?Traits(?:\s*\*\*)?\s*$'),
            ("actions", r'^\s*(?:#{1,4}\s*|\*\*\s*)?Actions(?:\s*\*\*)?\s*$'),
            ("bonus_actions", r'^\s*(?:#{1,4}\s*|\*\*\s*)?Bonus Actions(?:\s*\*\*)?\s*$'),
            ("reactions", r'^\s*(?:#{1,4}\s*|\*\*\s*)?Reactions(?:\s*\*\*)?\s*$'),
            ("spellcasting", r'^\s*(?:#{1,4}\s*|\*\*\s*)?(?:Spellcasting|Spells)(?:\s*\*\*)?\s*$'),
            ("legendary_actions", r'^\s*(?:#{1,4}\s*|\*\*\s*)?Legendary Actions(?:\s*\*\*)?\s*$'),
        ]

        found_sections = []
        for sec_key, sec_regex in section_patterns:
            m = re.search(sec_regex, cleaned_md, flags=re.IGNORECASE | re.MULTILINE)
            if m:
                found_sections.append((m.start(), m.end(), sec_key))

        found_sections.sort(key=lambda x: x[0])

        for i, (start_idx, end_idx, sec_key) in enumerate(found_sections):
            next_start = found_sections[i + 1][0] if i + 1 < len(found_sections) else len(cleaned_md)
            section_body = cleaned_md[end_idx:next_start].strip()
            if sec_key == "spellcasting":
                result["spellcasting"] = section_body
            else:
                result[sec_key] = parse_items(section_body)

        return result

    @staticmethod
    def _synthesize_vtt_markdown(sb: Dict[str, Any]) -> str:
        """Emergency fallback synthesizer producing neutral, bullet-free GFM stat block markdown when vtt_markdown is absent."""
        name = sb.get("name", "Creature")
        cr = str(sb.get("cr", "1"))
        xp_raw = str(sb.get("xp", "")).strip()
        cr_xp_map = {
            "0": "10", "1/8": "25", "1/4": "50", "1/2": "100",
            "1": "200", "2": "450", "3": "700", "4": "1,100", "5": "1,800",
            "6": "2,300", "7": "2,900", "8": "3,900", "9": "5,000", "10": "5,900",
            "11": "7,200", "12": "8,400", "13": "10,000", "14": "11,500", "15": "13,000",
            "16": "15,000", "17": "18,000", "18": "20,000", "19": "22,000", "20": "25,000"
        }
        xp_val = xp_raw if xp_raw else cr_xp_map.get(cr, "")
        xp_str = f" ({xp_val} XP)" if xp_val and "XP" not in xp_val.upper() else (f" ({xp_val})" if xp_val else "")

        size = sb.get("size", "Medium")
        m_type = sb.get("type", "creature")
        alignment = sb.get("alignment", "unaligned")
        ac = sb.get("ac", 10)
        armor_type = f" ({sb.get('armor_type')})" if sb.get("armor_type") else ""
        hp = sb.get("hp", 10)
        hp_formula = f" ({sb.get('hp_formula')})" if sb.get("hp_formula") else ""
        speed = sb.get("speed", "30 ft.")
        stats = sb.get("stats", {})

        def mod_str(val):
            m = (val - 10) // 2
            return f"{val} ({'+' if m >= 0 else ''}{m})"

        lines = [
            f"### {name}",
            f"*{size} {m_type}, {alignment}*",
            "___",
            f"**Armor Class** {ac}{armor_type}",
            f"**Hit Points** {hp}{hp_formula}",
            f"**Speed** {speed}",
            f"**Challenge** {cr}{xp_str}",
            "___",
            "| STR | DEX | CON | INT | WIS | CHA |",
            "| :---: | :---: | :---: | :---: | :---: | :---: |",
            (
                f"| {mod_str(stats.get('STR', 10))} | {mod_str(stats.get('DEX', 10))} | "
                f"{mod_str(stats.get('CON', 10))} | {mod_str(stats.get('INT', 10))} | "
                f"{mod_str(stats.get('WIS', 10))} | {mod_str(stats.get('CHA', 10))} |"
            ),
            "___",
        ]

        for label, key in [
            ("Saving Throws", "saving_throws"),
            ("Skills", "skills"),
            ("Damage Vulnerabilities", "damage_vulnerabilities"),
            ("Damage Resistances", "damage_resistances"),
            ("Damage Immunities", "damage_immunities"),
            ("Condition Immunities", "condition_immunities"),
            ("Senses", "senses"),
            ("Languages", "languages")
        ]:
            val = (sb.get(key) or "").strip()
            if val and val.lower() not in ("none", "-", "—", "n/a"):
                lines.append(f"**{label}** {val}")
        lines.append("___")

        def format_item_line(item_obj: Any, default_label: str) -> str:
            i_name = (item_obj.get("name", default_label) if isinstance(item_obj, dict) else default_label).strip().rstrip(".")
            i_desc = (item_obj.get("description", item_obj.get("desc", "")) if isinstance(item_obj, dict) else str(item_obj)).strip()
            qual_match = re.match(r'^(.+?)\s+(\([^)]+\))$', i_name)
            if qual_match:
                return f"***{qual_match.group(1)}*** {qual_match.group(2)}. {i_desc}"
            return f"***{i_name}.*** {i_desc}"

        def append_section(heading: str, entries: List[Any], default_label: str):
            if not entries:
                return
            lines.append(f"### {heading}")
            for idx, entry in enumerate(entries):
                lines.append(format_item_line(entry, default_label))
                if idx < len(entries) - 1:
                    lines.append("")
            lines.append("")

        append_section("Traits", sb.get("traits", []), "Trait")
        append_section("Actions", sb.get("actions", []), "Action")
        append_section("Bonus Actions", sb.get("bonus_actions", []), "Bonus Action")
        append_section("Reactions", sb.get("reactions", []), "Reaction")

        spellcasting = (sb.get("spellcasting") or "").strip()
        if spellcasting and spellcasting.lower() not in ("none", "-", "—", "n/a"):
            lines.append("### Spellcasting")
            lines.append(spellcasting)
            lines.append("")

        append_section("Legendary Actions", sb.get("legendary_actions", []), "Legendary Action")

        return "\n".join(lines).strip()

    def modify_monster_stat_block(self, name: str, current_sb: Dict[str, Any], instructions: str, db=None) -> Dict[str, Any]:
        system_instruction = self.smith_system_prompt or self.system_prompt
        active_smith_directives = self._build_active_directives_block(system_instruction, "The Smith")
        prompt = (
            f"You are The Smith modifying an existing tabletop monster stat block.\n"
            f"Monster Name: '{name}'\n"
            f"Current Stats: {json.dumps(current_sb)}\n"
            f"Modification Instructions: {instructions}\n"
            f"{active_smith_directives}\n"
            f"Apply the requested changes accurately while strictly enforcing all active directives in ACTIVE THE SMITH DIRECTIVES above (including CR math benchmarks, DM cognitive load rules, and the active VTT stat block format directive, without outer ``` fences)."
        )
        try:
            res = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=system_instruction,
                response_schema=FullMonsterStatBlockSchema,
                api_key=self.api_key
            )
            data = res if isinstance(res, dict) else res.dict()
            vtt_md = self._strip_outer_markdown_fences(data.get("vtt_markdown", ""))
            parsed_from_vtt = self.parse_vtt_markdown_to_dict(vtt_md) if vtt_md else {}

            actions = data.get("actions") or parsed_from_vtt.get("actions") or current_sb.get("actions", [])
            traits = data.get("traits") or parsed_from_vtt.get("traits") or current_sb.get("traits", [])
            reactions = data.get("reactions") or parsed_from_vtt.get("reactions") or current_sb.get("reactions", [])
            bonus_actions = data.get("bonus_actions") or parsed_from_vtt.get("bonus_actions") or current_sb.get("bonus_actions", [])
            legendary_actions = data.get("legendary_actions") or parsed_from_vtt.get("legendary_actions") or current_sb.get("legendary_actions", [])
            spellcasting = data.get("spellcasting") or parsed_from_vtt.get("spellcasting") or current_sb.get("spellcasting", "")

            ac_val = data.get("armor_class")
            if (ac_val is None or ac_val == 10) and "ac" in parsed_from_vtt:
                ac_val = parsed_from_vtt["ac"]
            if ac_val is None:
                ac_val = current_sb.get("ac", 10)

            hp_val = data.get("hit_points")
            if (hp_val is None or hp_val == 10) and "hp" in parsed_from_vtt:
                hp_val = parsed_from_vtt["hp"]
            if hp_val is None:
                hp_val = current_sb.get("hp", 10)

            speed_val = data.get("speed") or parsed_from_vtt.get("speed") or current_sb.get("speed", "30 ft.")
            stat_block = dict(current_sb)
            stat_block.update({
                "name": data.get("name", name),
                "cr": str(data.get("cr") or parsed_from_vtt.get("cr") or current_sb.get("cr", "1")),
                "xp": str(data.get("xp") or parsed_from_vtt.get("xp") or current_sb.get("xp", "")),
                "ac": ac_val,
                "armor_type": data.get("armor_type") or parsed_from_vtt.get("armor_type") or current_sb.get("armor_type", ""),
                "hp": hp_val,
                "hp_formula": data.get("hit_dice") or parsed_from_vtt.get("hp_formula") or current_sb.get("hp_formula", ""),
                "speed": speed_val,
                "stats": parsed_from_vtt.get("stats") if ("stats" in parsed_from_vtt and not data.get("str_score")) else {
                    "STR": data.get("str_score", current_sb.get("stats", {}).get("STR", 10)),
                    "DEX": data.get("dex_score", current_sb.get("stats", {}).get("DEX", 10)),
                    "CON": data.get("con_score", current_sb.get("stats", {}).get("CON", 10)),
                    "INT": data.get("int_score", current_sb.get("stats", {}).get("INT", 10)),
                    "WIS": data.get("wis_score", current_sb.get("stats", {}).get("WIS", 10)),
                    "CHA": data.get("cha_score", current_sb.get("stats", {}).get("CHA", 10))
                },
                "traits": traits,
                "actions": actions,
                "reactions": reactions,
                "bonus_actions": bonus_actions,
                "legendary_actions": legendary_actions,
                "spellcasting": spellcasting,
                "physical_description": data.get("physical_description") or parsed_from_vtt.get("physical_description") or current_sb.get("physical_description", ""),
                "vtt_markdown": vtt_md or current_sb.get("vtt_markdown", "")
            })
            if not stat_block.get("vtt_markdown"):
                stat_block["vtt_markdown"] = self._synthesize_vtt_markdown(stat_block)
            return stat_block
        except Exception as e:
            print(f"modify_monster_stat_block failed: {e}")
            return current_sb

    def generate_storyboard(
        self,
        campaign_context: Dict[str, Any],
        user_notes: str,
        category_focus: Optional[str] = None,
        preset: str = "freeform"
    ) -> List[Dict[str, Any]]:
        """Generates modular session prep cards matching the GM's direction and optional presets (freeform, lazy_dm, combat)."""
        try:
            return self._generate_storyboard_llm(campaign_context, user_notes, category_focus, preset=preset)
        except Exception as e:
            print(f"Storyboard LLM generation failed: {e}. Falling back to heuristic cards.")
            return self._generate_heuristic_storyboard(campaign_context, user_notes, category_focus, preset=preset)

    def _generate_storyboard_llm(
        self,
        campaign_context: Dict[str, Any],
        user_notes: str,
        category_focus: Optional[str] = None,
        preset: str = "freeform"
    ) -> List[Dict[str, Any]]:
        ruleset = campaign_context.get('active_ruleset', 'D&D 5e')
        lvl = campaign_context.get('party_level', 'Unknown')
        
        if category_focus == "random_encounters":
            focus_instruction = (
                f"TARGETED TASK: Generate exactly 2 or 3 distinct 'Combat / Encounter' prep cards suitable for the party's current environment/travel.\n"
                f"- Set step_type strictly to 'Combat / Encounter'.\n"
                f"- Include distinct environmental conditions, creature/hazard threats scaled for party {lvl} ({ruleset}), and immediate stakes.\n"
                f"- In mechanical_notes, specify creature counts, hazard DCs, and potential evasive or combat checks."
            )
        elif category_focus == "side_quest":
            focus_instruction = (
                f"TARGETED TASK: Generate 1 or 2 distinct 'Side Hook' prep cards providing optional, self-contained adventure beats.\n"
                f"- Set step_type strictly to 'Side Hook'.\n"
                f"- Include an enticing discovery/hook, clear objective, a dramatic complication or twist, and a reward/boon.\n"
                f"- In mechanical_notes, specify key investigation or challenge DCs."
            )
        elif preset == "lazy_dm":
            focus_instruction = (
                f"FRAMEWORK: Adapt the 8 Lazy DM session prep steps (from the Lazy GM's Resource Document by Sly Flourish) to the GM's notes.\n"
                f"Generate 5 to 8 distinct, modular prep cards covering the Lazy DM steps:\n"
                f"- 'Strong Start': How to kick off the session with immediate momentum or consequence.\n"
                f"- 'Potential Scene': A key decision fork, route branch, or scene beat.\n"
                f"- 'Secrets & Clues': 2-3 discoverable secrets, rumors, or omens relevant to the prep notes.\n"
                f"- 'Fantastic Location': A memorable hazard, atmospheric terrain, or obstacle.\n"
                f"- 'NPC / Obstacle': A key contact, crew member, or creature with a clear motivation.\n"
                f"- 'Random Encounter': An unexpected travel hazard, wandering monster, or environmental challenge.\n"
                f"- 'Side Quest': An optional side hook or exploration opportunity.\n"
                f"- 'Mechanical Dilemma': System-specific skill challenge, check DCs, or proficiency tracking system tailored to {ruleset}."
            )
        elif preset == "combat":
            focus_instruction = (
                f"FRAMEWORK: Tactical combat and environmental hazard encounter cards.\n"
                f"Generate 3 to 5 tactical encounter cards directly derived from the GM's notes:\n"
                f"- 'Combat / Encounter': Direct combat encounters, ambush waves, or boss encounters scaled for party level {lvl}.\n"
                f"- 'Hazard / Dilemma': Dynamic terrain challenges, traps, countdown clocks, or environmental obstacles with DC checks.\n"
                f"- In mechanical_notes, explicitly include monster counts, suggested CR, armor class/HP, and DCs."
            )
        else:
            focus_instruction = (
                f"FRAMEWORK: Organic, note-driven session prep beats.\n"
                f"Generate 3 to 6 modular prep cards based directly and primarily on the GM'S SESSION PREP NOTES / DIRECTIONS.\n"
                f"Break the GM's vision down into distinct, playable narrative beats.\n"
                f"Available step_type categories for each card:\n"
                f"- 'Potential Scene': A dramatic scene, dialogue beat, or narrative branch.\n"
                f"- 'Combat / Encounter': An adversary, combat skirmish, or monster battle.\n"
                f"- 'Social / NPC': An important NPC interaction, negotiation, or patron/rival encounter.\n"
                f"- 'Exploration / Location': A memorable setting, dungeon chamber, landmark, or navigation obstacle.\n"
                f"- 'Secret / Clue': A critical discovery, rumor, foreshadowing hint, or investigation clue.\n"
                f"- 'Hazard / Dilemma': An environmental threat, skill challenge, trap, or moral dilemma.\n"
                f"- 'Side Hook': An optional side quest or diversion.\n"
                f"- 'Custom / Other': Any unique scene or event specific to the GM's ideas.\n\n"
                f"Prioritize the GM's explicit ideas over any rigid template. Dedicate specific cards to any named monsters, characters, locations, or mysteries mentioned in their notes."
            )

        active_lore_directives = self._build_active_directives_block(self.system_prompt, "Loremaster")
        active_smith_directives = self._build_active_directives_block(self.smith_system_prompt, "The Smith")
        prompt = (
            f"You are the Loremaster and Tabletop Session Prep Engine.\n"
            f"The GM needs structured, modular session preparation cards for their upcoming session.\n\n"
            f"CAMPAIGN CONTEXT:\n"
            f"- Campaign: {campaign_context.get('name', 'Campaign')}\n"
            f"- Party Level: {lvl}\n"
            f"- Active Ruleset: {ruleset}\n"
            f"- Recent Session Recaps:\n{campaign_context.get('latest_recap', 'None')}\n"
            f"- Relevant Campaign Memory:\n{str(campaign_context.get('full_memory', 'None'))[:2500]}\n\n"
            f"GM'S SESSION PREP NOTES / DIRECTIONS:\n"
            f"\"{user_notes if user_notes.strip() else 'Prepare the next session beats for the party continuing their active campaign goals.'}\"\n\n"
            f"{focus_instruction}\n"
            f"{active_lore_directives}"
            f"{active_smith_directives}\n"
            f"For each card, provide:\n"
            f"- id: A unique slug or identifier (e.g. 'card-scene-1', 'card-enc-1').\n"
            f"- step_type: One of the categories mentioned above.\n"
            f"- title: A vivid, punchy title.\n"
            f"- description: Actionable GM prep details (2-4 sentences detailing sensory elements and situation, honoring ACTIVE LOREMASTER DIRECTIVES).\n"
            f"- mechanical_notes: Suggested skill checks, DCs, tracking mechanics, or creature suggestions (strictly honoring ACTIVE THE SMITH DIRECTIVES).\n\n"
            f"Zero fluff. Keep it modular and directly usable at the game table."
        )

        combined_sys_prompt = self.system_prompt
        if self.smith_system_prompt and self.smith_system_prompt.strip():
            combined_sys_prompt = f"{self.system_prompt}\n\n{self.smith_system_prompt}"

        response = LLMService.generate_structured(
            prompt=prompt,
            system_instruction=combined_sys_prompt,
            response_schema=PrepCardsResponseSchema,
            api_key=self.api_key
        )

        cards = response.get("cards", []) if isinstance(response, dict) else getattr(response, "cards", [])
        if not cards:
            return self._generate_heuristic_storyboard(campaign_context, user_notes, category_focus, preset=preset)
        return [c if isinstance(c, dict) else c.dict() for c in cards]

    def _generate_heuristic_storyboard(
        self,
        campaign_context: Dict[str, Any],
        user_notes: str,
        category_focus: Optional[str] = None,
        preset: str = "freeform"
    ) -> List[Dict[str, Any]]:
        """Fallback prep cards based on user notes, focus, preset, and campaign state."""
        import uuid
        ruleset = campaign_context.get("active_ruleset", "D&D 5e")
        lvl = campaign_context.get("party_level", "Tier 2")
        notes_clean = user_notes.strip() if user_notes else "The party prepares for their next journey."

        if category_focus == "random_encounters" or preset == "combat":
            return [
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Combat / Encounter",
                    "title": f"Ambush at {notes_clean[:30]}",
                    "description": f"Adversaries strike suddenly while the party navigates their current environment. The terrain poses challenging lines of sight and slippery footing.",
                    "mechanical_notes": f"Tactical combat encounter scaled for party {lvl} ({ruleset}). DC 14 Perception to avoid surprise."
                },
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Hazard / Dilemma",
                    "title": "Collapsing Environmental Hazard",
                    "description": "Unstable footing, treacherous currents, or crumbling stonework threaten to divide the party during movement.",
                    "mechanical_notes": f"Group check: DC 13-15 Athletics or Acrobatics check. On failure, character takes 2d6 bludgeoning damage or loses positioning."
                }
            ]

        if category_focus == "side_quest":
            return [
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Side Hook",
                    "title": "The Castaway's Chart",
                    "description": "A survivor or hidden cache reveals a sealed waterproof tube containing a chart marking dangerous feeding grounds and lost treasure, but demanding rescue or risk first.",
                    "mechanical_notes": "Reward: Chart granting +2 to passive Navigation checks and early warning of regional ambushes."
                }
            ]

        if preset == "lazy_dm":
            return [
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Strong Start",
                    "title": "Immediate Horizon Threat",
                    "description": f"The session opens in media res. While addressing '{notes_clean[:60]}...', an sudden environmental tremor or scout warning puts the party on alert before departure.",
                    "mechanical_notes": f"DC 13-15 Wisdom (Perception) or Survival check ({ruleset}, scaled for {lvl})."
                },
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Potential Scene",
                    "title": "The Forked Route Decision",
                    "description": "The party faces a choice: a treacherous shortcut with hazards versus a longer passage with heavy patrol presence or delays.",
                    "mechanical_notes": "Group skill check. Success halves travel time; failure introduces a complication."
                },
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Secrets & Clues",
                    "title": "Regional Rumors & Omens",
                    "description": f"1. Local scouts warn of unusual movement near {notes_clean[:40]}.\n2. A recent shipwreck or expedition never returned from the coordinates.",
                    "mechanical_notes": "Can be discovered via tavern banter, interrogating a captive, or inspecting wreckage."
                },
                {
                    "id": str(uuid.uuid4())[:8],
                    "step_type": "Fantastic Location",
                    "title": "Obsidian Skerries",
                    "description": "Jagged volcanic spires jut from swirling mist, slick with spray and echoing with unnatural cries.",
                    "mechanical_notes": "Difficult terrain. Loud sounds masked by crashing waves."
                }
            ]

        # Default freeform beats matching notes
        return [
            {
                "id": str(uuid.uuid4())[:8],
                "step_type": "Potential Scene",
                "title": f"The Opening Beat: {notes_clean[:35]}",
                "description": f"The scene begins as the party acts on '{notes_clean[:120]}'. The atmosphere is tense with immediate choices for how to proceed.",
                "mechanical_notes": f"Scaled checks for party {lvl} ({ruleset})."
            },
            {
                "id": str(uuid.uuid4())[:8],
                "step_type": "Combat / Encounter",
                "title": "Perilous Opposition",
                "description": f"An encounter confronts the party as they venture deeper into the area described in the GM notes.",
                "mechanical_notes": f"Encounter scaled for {lvl}. Check terrain features for tactical cover."
            },
            {
                "id": str(uuid.uuid4())[:8],
                "step_type": "Secret / Clue",
                "title": "Crucial Discovery",
                "description": "A tangible clue, journal scrap, or environmental evidence reveals the next link in the mystery.",
                "mechanical_notes": "DC 12-14 Investigation or Perception check to locate."
            }
        ]

    def refine_brainstorm_idea(
        self,
        campaign_context: Dict[str, Any],
        current_card: Dict[str, Any],
        directive: str,
        smith_system_prompt: Optional[str] = None
    ) -> Dict[str, Any]:
        """Fleshes out a blank card or refines an existing session prep card via collaborative Loremaster (narrative) and Smith (mechanics) agents."""
        category = current_card.get("step_type", "Potential Scene")
        current_title = current_card.get("title", "").strip()
        current_desc = current_card.get("description", "").strip()
        current_mech = current_card.get("mechanical_notes", "").strip()
        card_id = current_card.get("id", f"card-{uuid.uuid4().hex[:8]}")
        active_ruleset = campaign_context.get("active_ruleset", "D&D 5e")
        party_level = campaign_context.get("party_level", "Unknown")
        campaign_name = campaign_context.get("name", "Adventure")

        is_new_card = not current_desc and not current_mech
        is_title_change_requested = bool(
            directive and any(w in directive.lower() for w in ["rename", "title", "call it", "named", "name this", "retitled"])
        )

        # --- Stage 1: The Loremaster (Narrative situation, stakes, sensory description) ---
        lore_title = current_title
        lore_desc = current_desc
        lore_step_type = category
        active_lore_directives = self._build_active_directives_block(self.system_prompt, "Loremaster")

        try:
            if is_new_card:
                lore_prompt = (
                    f"You are the Loremaster crafting the narrative beat for a modular tabletop RPG session prep card.\n"
                    f"Campaign Setting: {campaign_name}\n"
                    f"Active Ruleset: {active_ruleset}\n"
                    f"Party Level: {party_level}\n\n"
                    f"CARD REQUIREMENTS:\n"
                    f"- Category / Step Type: {category}\n"
                    f"- Desired Title / Focus: {current_title if current_title else 'Generate an evocative title'}\n"
                    f"- GM Prompt / Guidance: \"{directive if directive else current_title}\"\n"
                    f"{active_lore_directives}\n"
                    f"INSTRUCTIONS:\n"
                    f"1. Generate an evocative, concise 'title'.\n"
                    f"2. Write a rich, atmospheric 2-3 paragraph 'description' detailing the situation, sensory elements, stakes, and player options tailored to '{category}', strictly adhering to ACTIVE LOREMASTER DIRECTIVES.\n"
                    f"3. Keep focus 100% on narrative continuity, environment, and drama. Do NOT include mechanical crunch or dice math.\n"
                    f"4. Set 'step_type' to '{category}' and 'id' to '{card_id}'."
                )
            else:
                title_instruction = (
                    "Revise the title to match the GM's naming directive."
                    if is_title_change_requested
                    else f"KEEP THE EXACT TITLE '{current_title}' unchanged."
                )
                lore_prompt = (
                    f"You are the Loremaster refining the narrative beat of a tabletop RPG session prep card.\n"
                    f"Campaign Setting: {campaign_name}\n"
                    f"Active Ruleset: {active_ruleset}\n"
                    f"Party Level: {party_level}\n\n"
                    f"CURRENT CARD:\n"
                    f"- Category: {category}\n"
                    f"- Title: {current_title}\n"
                    f"- Description: {current_desc}\n\n"
                    f"GM'S REFINEMENT DIRECTIVE:\n"
                    f"\"{directive}\"\n"
                    f"{active_lore_directives}\n"
                    f"INSTRUCTIONS:\n"
                    f"1. {title_instruction}\n"
                    f"2. Revise the narrative description to incorporate the GM's feedback while preserving the card's atmospheric depth and strictly honoring ACTIVE LOREMASTER DIRECTIVES. Keep focus on narrative; do not add dice math.\n"
                    f"3. Set 'step_type' to '{category}' and 'id' to '{card_id}'."
                )

            lore_res = LLMService.generate_structured(
                prompt=lore_prompt,
                system_instruction=self.system_prompt,
                response_schema=LoremasterCardBeatSchema,
                api_key=self.api_key
            )
            if isinstance(lore_res, dict):
                lore_title = lore_res.get("title", lore_title)
                lore_desc = lore_res.get("description", lore_desc)
                lore_step_type = lore_res.get("step_type", category)
            else:
                lore_title = getattr(lore_res, "title", lore_title)
                lore_desc = getattr(lore_res, "description", lore_desc)
                lore_step_type = getattr(lore_res, "step_type", category)

            # Defensive safeguard: preserve user's custom title unless explicitly instructed to change it
            if not is_title_change_requested and current_title:
                lore_title = current_title
        except Exception as e:
            print(f"Loremaster narrative stage failed: {e}. Preserving current narrative.")
            if not lore_title and directive:
                lore_title = directive[:40].strip()
            if not lore_desc:
                lore_desc = directive

        # --- Stage 2: The Smith (Authoritative rules adjudication, DC scaling, combat math) ---
        smith_instruction = smith_system_prompt or self.smith_system_prompt
        active_smith_directives = self._build_active_directives_block(smith_instruction, "The Smith")

        # Determine level tier guidelines for DC scaling
        dc_guidance = ""
        try:
            lvl_int = int(party_level)
            if lvl_int <= 4:
                dc_guidance = f"Party Level {lvl_int} (Tier 1): Easy DC 10, Medium DC 12-13, Hard DC 15, Deadly DC 18-20. Suggested monster CR: CR 1/4 to CR 2 (solo boss up to CR 3)."
            elif lvl_int <= 10:
                dc_guidance = f"Party Level {lvl_int} (Tier 2): Easy DC 11-12, Medium DC 14-16, Hard DC 17-19, Deadly DC 22+. Suggested monster CR: CR 1 to CR 5 (solo boss up to CR {lvl_int + 2})."
            elif lvl_int <= 16:
                dc_guidance = f"Party Level {lvl_int} (Tier 3): Easy DC 13-14, Medium DC 16-18, Hard DC 20-22, Deadly DC 25+. Suggested monster CR: CR 4 to CR 10 (solo boss up to CR {lvl_int + 3})."
            else:
                dc_guidance = f"Party Level {lvl_int} (Tier 4): Easy DC 15, Medium DC 19-21, Hard DC 23-26, Deadly DC 28+. High tier epic play."
        except Exception:
            dc_guidance = "Party Level Unknown: Scale standard D&D 5e DCs (Easy DC 10, Medium DC 13-14, Hard DC 16-18)."

        smith_notes = current_mech
        try:
            smith_prompt = (
                f"You are The Smith, authoritative rules lawyer and combat balance arbiter for the campaign assistant.\n"
                f"Active Ruleset: {active_ruleset}\n"
                f"Party Level: {party_level}\n"
                f"Ruleset Benchmarks: {dc_guidance}\n\n"
                f"THE LOREMASTER'S SCENE BEAT:\n"
                f"- Category: {lore_step_type}\n"
                f"- Title: {lore_title}\n"
                f"- Description: {lore_desc}\n\n"
                f"GM'S GUIDANCE / PROMPT:\n"
                f"\"{directive if directive else lore_title}\"\n\n"
                f"PREVIOUS MECHANICS (if any):\n"
                f"\"{current_mech if current_mech else 'None'}\"\n"
                f"{active_smith_directives}\n"
                f"INSTRUCTIONS:\n"
                f"Formulate clear, concise, and level-appropriate 'mechanical_notes' formatted with clean markdown bullet points while strictly enforcing ACTIVE THE SMITH DIRECTIVES:\n"
                f"1. Skill Checks & Saves: Explicit DC numbers matching the party level benchmark, with appropriate ability scores / skills and consequences of failure.\n"
                f"2. Hazards / Environmental Dilemmas: Concrete damage expressions (e.g. 2d6 bludgeoning) or conditions (e.g. DC 13 Con vs Poisoned).\n"
                f"3. Creatures / Encounters (if applicable): Level-appropriate monster names with CR and quantities, adhering strictly to Lazy DM cognitive load guidelines (max 1-2 distinct monster types per encounter, flat average damage with dice).\n"
                f"4. If this is a purely social or narrative scene, provide structured DC targets for persuasion, insight, or information discovery."
            )

            smith_res = LLMService.generate_structured(
                prompt=smith_prompt,
                system_instruction=smith_instruction,
                response_schema=SmithCardMechanicsSchema,
                api_key=self.api_key
            )
            if isinstance(smith_res, dict):
                smith_notes = smith_res.get("mechanical_notes", smith_notes)
            else:
                smith_notes = getattr(smith_res, "mechanical_notes", smith_notes)
        except Exception as e:
            print(f"The Smith mechanics stage failed: {e}. Falling back to defensive default mechanics.")
            if not smith_notes:
                smith_notes = f"Suggested DCs for Level {party_level}: Moderate DC 13, Hard DC 15."

        return {
            "id": card_id,
            "step_type": lore_step_type or category,
            "title": lore_title or "Untitled Beat",
            "description": lore_desc or "",
            "mechanical_notes": smith_notes or ""
        }

    def detect_monsters_in_prep_card(
        self,
        campaign_context: Dict[str, Any],
        card: Dict[str, Any],
        existing_bestiary_names: List[str] = []
    ) -> List[Dict[str, Any]]:
        """Extracts distinct creature/monster threats from a prep card and checks against existing Bestiary entities."""
        step_type = card.get("step_type", "Scene")
        title = card.get("title", "")
        desc = card.get("description", "")
        mech = card.get("mechanical_notes", "")
        ruleset = campaign_context.get("active_ruleset", "D&D 5e")
        party_level = campaign_context.get("party_level", "Unknown")

        if not (mech or desc or title):
            return []

        active_smith_directives = self._build_active_directives_block(self.smith_system_prompt or self.system_prompt, "The Smith")
        prompt = (
            f"You are The Smith, authoritative rules lawyer and combat balance arbiter.\n"
            f"Analyze this tabletop RPG prep card and identify all distinct creature, adversary, or monster types mentioned that a GM would need a combat stat block or VTT token for:\n\n"
            f"Campaign Setting: {campaign_context.get('name', 'Adventure')}\n"
            f"Active Ruleset: {ruleset}\n"
            f"Party Level: {party_level}\n"
            f"Card Category: {step_type}\n"
            f"Card Title: {title}\n"
            f"Description: {desc}\n"
            f"Mechanics: {mech}\n"
            f"{active_smith_directives}\n"
            f"INSTRUCTIONS:\n"
            f"1. Extract distinct creature types/monsters mentioned (e.g. 'Sahuagin', 'Reef Shark', 'Goblin Scout'). Do not merge different creatures together.\n"
            f"2. For each, determine or scale an appropriate Challenge Rating (CR) for the party level, honoring ACTIVE THE SMITH DIRECTIVES.\n"
            f"3. Estimate the count or quantity in this beat.\n"
            f"4. If no combat creatures or monsters are present in this beat, return an empty list."
        )

        detected_list = []
        try:
            res = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=self.smith_system_prompt or self.system_prompt,
                response_schema=DetectedMonstersResponseSchema,
                api_key=self.api_key
            )
            raw_monsters = res.get("monsters", []) if isinstance(res, dict) else getattr(res, "monsters", [])
            for m in raw_monsters:
                m_dict = m if isinstance(m, dict) else m.dict()
                name = m_dict.get("name", "").strip()
                if not name:
                    continue
                cr = str(m_dict.get("cr", "1")).strip()
                count = str(m_dict.get("suggested_count", "1")).strip()
                role = str(m_dict.get("role", "Hostile")).strip()
                notes = str(m_dict.get("description_notes", "")).strip()

                # Check against existing bestiary names
                matched_name = None
                name_clean = re.sub(r'[^a-zA-Z0-9 ]', '', name.lower()).strip()
                for b_name in existing_bestiary_names:
                    b_clean = re.sub(r'[^a-zA-Z0-9 ]', '', b_name.lower()).strip()
                    if name_clean == b_clean or name_clean in b_clean or b_clean in name_clean:
                        matched_name = b_name
                        break

                detected_list.append({
                    "name": name,
                    "cr": cr,
                    "suggested_count": count,
                    "role": role,
                    "description_notes": notes,
                    "in_bestiary": matched_name is not None,
                    "matched_bestiary_name": matched_name
                })
        except Exception as e:
            print(f"Error detecting monsters in prep card: {e}")

        return detected_list

    def forge_single_monster_for_card(
        self,
        campaign_context: Dict[str, Any],
        card: Dict[str, Any],
        monster_name: str,
        cr: str,
        db=None
    ) -> Dict[str, Any]:
        """Forges a complete standalone stat block for a monster mentioned in a prep card."""
        card_desc = (card.get("description") or "").strip()
        card_mech = (card.get("mechanical_notes") or "").strip()
        monster_role = ""
        monster_notes = ""
        for m in (card.get("monsters") or []):
            if isinstance(m, dict) and (m.get("name") or "").strip().lower() == monster_name.strip().lower():
                monster_role = (m.get("role") or "").strip()
                monster_notes = (m.get("description_notes") or "").strip()
                break

        context_parts = [
            f"Creature: {monster_name} (CR {cr}).",
            f"Encounter Beat: '{card.get('title', 'Unknown')}' ({card.get('step_type', 'Encounter')})."
        ]
        if monster_role:
            context_parts.append(f"Combat Role: {monster_role}.")
        if monster_notes:
            context_parts.append(f"Creature Notes: {monster_notes}.")
        if card_desc:
            context_parts.append(f"Narrative Context: {card_desc}")
        if card_mech:
            context_parts.append(f"Card Mechanical Notes & Tactical Context: {card_mech}")
        context_parts.append(
            "Forge a complete standalone stat block adhering strictly to all active Smith directives (including VTT Markdown format, CR math benchmarks, DM cognitive load rules, and action-oriented combat design if active), and write an evocative standalone physical description of the creature itself."
        )
        desc = " ".join(context_parts).strip()

        stat_block = self.generate_monster_stat_block(monster_name, cr, desc, db)
        return stat_block

    def generate_art_concepts(
        self,
        subject_description: str,
        campaign_id: str = "",
        asset_mode: str = "token",
        subject_type: str = "Monster"
    ) -> List[Dict[str, Any]]:
        """Generates three distinct visual concept options tailored to the requested VTT asset mode."""
        mode_norm = (asset_mode or "token").strip().lower()
        subj_norm = (subject_type or "Monster").strip()
        clean_name = subject_description.split(",")[0].split(".")[0].strip()[:60] or "Subject"

        if mode_norm == "map_object":
            fallback_concepts = [
                {
                    "option_id": 1,
                    "name": f"Ornate Top-Down Prop: {clean_name}",
                    "image_prompt": f"Top-down 90-degree orthographic VTT battlemap prop token of {subject_description[:140]}, isolated on a clean dark charcoal neutral background, crisp silhouette, rich material textures, tabletop RPG map asset.",
                    "s3_path_code_block": "map_object_concept_1.png"
                },
                {
                    "option_id": 2,
                    "name": f"Weathered Dungeon Prop: {clean_name}",
                    "image_prompt": f"Top-down orthographic VTT map scatter object of {subject_description[:140]}, aged battle-worn dungeon aesthetic, moss and cracks, dramatic top-down rim lighting, isolated on a clean dark background.",
                    "s3_path_code_block": "map_object_concept_2.png"
                },
                {
                    "option_id": 3,
                    "name": f"Interactive / Glowing Prop: {clean_name}",
                    "image_prompt": f"Top-down orthographic VTT map prop of {subject_description[:140]} in an activated or arcane-empowered state, subtle glowing runes or ambient light, isolated on a clean dark background for VTT placement.",
                    "s3_path_code_block": "map_object_concept_3.png"
                }
            ]
            mode_instructions = (
                f"Asset Category: Top-Down VTT Map Object / Scatter Prop\n"
                f"REQUIREMENTS FOR THE 3 CONCEPTS:\n"
                f"Option 1: Intact & Ornate Top-Down Prop — Strict 90-degree top-down orthographic view of the object with crisp edges, readable silhouette, and clean dark neutral background for VTT map placement.\n"
                f"Option 2: Weathered & Dungeon-Worn Variant — Top-down orthographic view showing age, damage, moss, rust, or grim environmental wear.\n"
                f"Option 3: Activated / Interactive State — Top-down orthographic view showing the object opened, lit, enchanted, or mid-interaction with dramatic lighting."
            )
        elif mode_norm == "trap":
            fallback_concepts = [
                {
                    "option_id": 1,
                    "name": f"Concealed Mechanism: {clean_name}",
                    "image_prompt": f"Top-down 90-degree orthographic VTT floor trap overlay of {subject_description[:140]}, subtle stone seams, hidden pressure plate and tripwire details, isolated on dark stone tile background.",
                    "s3_path_code_block": "trap_concept_1.png"
                },
                {
                    "option_id": 2,
                    "name": f"Armed & Primed Hazard: {clean_name}",
                    "image_prompt": f"Top-down orthographic VTT hazard overlay of {subject_description[:140]}, armed mechanical blades or glowing arcane glyph ward about to detonate, high-contrast lighting, tabletop map tile.",
                    "s3_path_code_block": "trap_concept_2.png"
                },
                {
                    "option_id": 3,
                    "name": f"Sprung & Lethal Aftermath: {clean_name}",
                    "image_prompt": f"Top-down orthographic VTT trap overlay of {subject_description[:140]} fully triggered, scorch marks, shattered floor grate, spikes or elemental hazard erupting, dark neutral border.",
                    "s3_path_code_block": "trap_concept_3.png"
                }
            ]
            mode_instructions = (
                f"Asset Category: Top-Down VTT Trap / Environmental Hazard Overlay\n"
                f"REQUIREMENTS FOR THE 3 CONCEPTS:\n"
                f"Option 1: Subtle / Armed Mechanism — Top-down orthographic floor tile view emphasizing mechanical triggers, pressure plates, vents, or faint arcane ward lines.\n"
                f"Option 2: Active / Charging Hazard — Top-down orthographic view with glowing runes, searing heat, acid bubbling, or poised blades with high visual contrast.\n"
                f"Option 3: Triggered / Sprung Aftermath — Top-down orthographic view showing the trap fully unleashed (collapsed pit, erupted spikes, blast crater, or lethal hazard zone)."
            )
        elif mode_norm == "loot_item":
            fallback_concepts = [
                {
                    "option_id": 1,
                    "name": f"Iconic Relic Showcase: {clean_name}",
                    "image_prompt": f"Centered RPG inventory item icon illustration of {subject_description[:140]}, crisp studio rim lighting, intricate craftsmanship, isolated on a clean dark vignette background.",
                    "s3_path_code_block": "loot_concept_1.png"
                },
                {
                    "option_id": 2,
                    "name": f"Empowered Arcane Aura: {clean_name}",
                    "image_prompt": f"High-fantasy magic item illustration of {subject_description[:140]}, radiating arcane particles and runes, dramatic contrast, centered icon composition.",
                    "s3_path_code_block": "loot_concept_2.png"
                },
                {
                    "option_id": 3,
                    "name": f"Ancient Lore-Worn Artifact: {clean_name}",
                    "image_prompt": f"Weathered ancient artifact illustration of {subject_description[:140]}, resting on velvet or stone pedestal, moody candlelight, rich metallic and gemstone textures.",
                    "s3_path_code_block": "loot_concept_3.png"
                }
            ]
            mode_instructions = (
                f"Asset Category: Loot / Magic Item / Inventory Handout Icon\n"
                f"REQUIREMENTS FOR THE 3 CONCEPTS:\n"
                f"Option 1: Crisp Inventory Icon — Centered, hero-framed item illustration isolated against a clean dark background with sharp silhouette and material clarity.\n"
                f"Option 2: Awakened Magical Aura — The item radiating signature elemental or arcane power, runes, or ethereal energy.\n"
                f"Option 3: Ancient / Relic Presentation — Atmospheric presentation highlighting its history, inscriptions, and tactile wear."
            )
        elif mode_norm == "aoe_marker":
            fallback_concepts = [
                {
                    "option_id": 1,
                    "name": f"Arcane Sigil Template: {clean_name}",
                    "image_prompt": f"Top-down 90-degree orthographic VTT spell effect marker of {subject_description[:140]}, intricate glowing geometric arcane circle, high contrast on pitch-dark background.",
                    "s3_path_code_block": "marker_concept_1.png"
                },
                {
                    "option_id": 2,
                    "name": f"Volatile Elemental Zone: {clean_name}",
                    "image_prompt": f"Top-down orthographic VTT area-of-effect marker of {subject_description[:140]}, swirling elemental energy vortex and particles within a circular boundary, isolated on dark background.",
                    "s3_path_code_block": "marker_concept_2.png"
                },
                {
                    "option_id": 3,
                    "name": f"Rift / Objective Beacon: {clean_name}",
                    "image_prompt": f"Top-down orthographic VTT map marker of {subject_description[:140]}, dimensional rift or pulsing objective beacon, crisp circular framing for tabletop grid placement.",
                    "s3_path_code_block": "marker_concept_3.png"
                }
            ]
            mode_instructions = (
                f"Asset Category: Top-Down VTT Spell / AoE / Map Marker\n"
                f"REQUIREMENTS FOR THE 3 CONCEPTS:\n"
                f"Option 1: Geometric Sigil / Ward — Top-down orthographic circular or square spell template with crisp arcane geometry on a dark background.\n"
                f"Option 2: Dynamic Elemental / Energy Field — Top-down orthographic swirling AoE zone (flames, frost, necrotic mist, web, or radiant aura).\n"
                f"Option 3: Rift / Beacon Marker — Top-down orthographic portal, summoning nexus, or tactical map objective marker."
            )
        else:
            fallback_concepts = [
                {
                    "option_id": 1,
                    "name": f"Iconic Token Portrait: {clean_name}",
                    "image_prompt": f"Centered fantasy {subj_norm.lower()} portrait of {subject_description[:120]}, clean circular token framing, dramatic studio rim lighting, rich textures, high detail digital tabletop painting.",
                    "s3_path_code_block": "token_concept_1.png"
                },
                {
                    "option_id": 2,
                    "name": f"Atmospheric Scene: {clean_name}",
                    "image_prompt": f"Atmospheric {subj_norm.lower()} character illustration of {subject_description[:120]}, cinematic environmental lighting, moody volumetric haze, deep shadows and glowing highlights, high fantasy art.",
                    "s3_path_code_block": "token_concept_2.png"
                },
                {
                    "option_id": 3,
                    "name": f"Dynamic Combat Stance: {clean_name}",
                    "image_prompt": f"Dynamic action pose of {subject_description[:120]}, aggressive combat stance, spellcasting or striking motion, vibrant magical VFX particles, epic fantasy illustration.",
                    "s3_path_code_block": "token_concept_3.png"
                }
            ]
            mode_instructions = (
                f"Asset Category: {subj_norm} Character Portrait & Circular VTT Token\n"
                f"REQUIREMENTS FOR THE 3 CONCEPTS:\n"
                f"Option 1: Classic & Iconic Token Portrait — Centered bust/close-up portrait emphasizing recognizable {subj_norm.lower()} features, clear lighting, and neutral background, perfect for a circular VTT token.\n"
                f"Option 2: Atmospheric & Environmental Lighting — Mood-driven staging showcasing the {subj_norm.lower()} in its natural habitat, with dramatic volumetric lighting.\n"
                f"Option 3: Dynamic Action & Combat Stance — An energetic, intimidating pose highlighting signature attack forms, spellcasting, or heroic/monstrous powers in mid-motion."
            )

        active_artist_directives = self._build_active_directives_block(self.system_prompt, "The Artist")
        prompt = (
            f"You are The Artist, creative visual director and VTT asset designer for tabletop fantasy campaigns.\n"
            f"Generate exactly 3 distinct, compelling visual art concepts for:\n"
            f"Subject: {subject_description}\n\n"
            f"{mode_instructions}\n"
            f"{active_artist_directives}\n"
            f"INSTRUCTIONS:\n"
            f"- For each concept, assign option_id (1, 2, or 3).\n"
            f"- Provide an evocative, punchy 'name'.\n"
            f"- Write an authoritative, highly descriptive 'image_prompt' ready for direct text-to-image synthesis, strictly enforcing all art style, lighting, readability, and perspective rules in ACTIVE THE ARTIST DIRECTIVES above.\n"
            f"- Set 's3_path_code_block' to a clean identifier filename like '{mode_norm}_concept_1.png'."
        )

        try:
            res = LLMService.generate_structured(
                prompt=prompt,
                system_instruction=self.system_prompt,
                response_schema=ArtConceptsResponseSchema,
                api_key=self.api_key
            )
            raw_concepts = res.get("concepts", []) if isinstance(res, dict) else getattr(res, "concepts", [])
            concepts_list = []
            for i, c in enumerate(raw_concepts):
                c_dict = c if isinstance(c, dict) else c.dict()
                opt_id = c_dict.get("option_id") or (i + 1)
                name = c_dict.get("name") or f"Concept {opt_id}"
                img_prompt = c_dict.get("image_prompt") or fallback_concepts[min(i, 2)]["image_prompt"]
                s3_path = c_dict.get("s3_path_code_block") or f"{mode_norm}_concept_{opt_id}.png"
                concepts_list.append({
                    "option_id": int(opt_id),
                    "name": str(name),
                    "image_prompt": str(img_prompt),
                    "s3_path_code_block": str(s3_path)
                })

            if len(concepts_list) >= 3:
                return concepts_list[:3]
            elif concepts_list:
                while len(concepts_list) < 3:
                    concepts_list.append(fallback_concepts[len(concepts_list)])
                return concepts_list
            return fallback_concepts
        except Exception as e:
            print(f"generate_art_concepts failed: {e}. Falling back to default concepts.")
            return fallback_concepts

