import math
from abc import ABC, abstractmethod
from collections import defaultdict
import re
import sqlite3
from pathlib import Path
from typing import Optional
from thefuzz import process

DB_PATH = Path(__file__).resolve().parent.parent / "db" / "magus.db"

def fetch_and_validate_commander(name: str) -> set:
    """Validates a commander and returns its color identity."""
    details = get_card_details_from_db([name])
    if not details: raise ValueError(f"Card '{name}' not found in collection.")
    
    card = details[name]
    is_valid = ("Legendary" in card["type_line"] and "Creature" in card["type_line"]) or \
               ("can be your commander" in card["oracle_text"])
    if not is_valid: raise ValueError(f"'{name}' is not a valid commander.")
    return card["color_identity"]

def fetch_and_validate_oathbreaker(ob_name: str, ss_name: Optional[str]) -> set:
    """Validates an Oathbreaker/Signature Spell pair and returns the OB's color identity."""
    names_to_fetch = [ob_name]
    if ss_name: names_to_fetch.append(ss_name)
    details = get_card_details_from_db(names_to_fetch)

    if ob_name not in details: raise ValueError(f"Oathbreaker '{ob_name}' not found in collection.")
    ob_details = details[ob_name]
    if "Planeswalker" not in ob_details["type_line"]: raise ValueError(f"'{ob_name}' is not a Planeswalker.")
    
    if ss_name:
        if ss_name not in details: raise ValueError(f"Signature Spell '{ss_name}' not found.")
        ss_details = details[ss_name]
        if "Instant" not in ss_details["type_line"] and "Sorcery" not in ss_details["type_line"]:
            raise ValueError(f"'{ss_name}' is not an Instant or Sorcery.")
        if not ss_details["color_identity"].issubset(ob_details["color_identity"]):
            raise ValueError("Signature Spell's color identity is outside the Oathbreaker's.")
            
    return ob_details["color_identity"]

def get_card_details_from_db(card_names: list) -> dict:
    if not card_names: return {}
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in card_names)
    query = f"SELECT name, type_line, keywords, color_identity, oracle_text FROM cards WHERE name IN ({placeholders})"
    cursor.execute(query, card_names)
    details = {
        row[0]: {
            "type_line": row[1], "keywords": row[2].split(','),
            "color_identity": set(c for c in row[3].split(',') if c),
            "oracle_text": row[4]
        } for row in cursor.fetchall()
    }
    conn.close()
    return details

class FormatStrategy(ABC):
    def __init__(self, name: str):
        self.name = name

    @abstractmethod
    def get_prompt_rules(self, generate_sideboard: bool) -> str: pass

    @abstractmethod
    def validate_deck(self, decklist_str: str, card_pool: dict) -> (bool, str): pass

    def _parse_decklist(self, decklist_str: str, card_pool: dict) -> (dict, dict, dict, dict):
        if '<think>' in decklist_str:
            decklist_str = decklist_str.split('</think>')[-1]

        deck, sideboard, commander, sig_spell = (defaultdict(int) for _ in range(4))
        
        # This regex makes the quantity group and the 'x' optional.
        # It correctly captures ("1", "Card Name"), ("1", "Card Name"), and (None, "Card Name")
        card_pattern = re.compile(r"^\s*(?:(\d+)\s*x?\s*)?([^(,]+(?:,\s*[^(,]+)*)", re.IGNORECASE)
        current_section = deck

        section_map = {
            "### creatures": deck, "### spells": deck, "### lands": deck,
            "### non-basic lands": deck, "### sideboard": sideboard,
            "### commander": commander, "### oathbreaker": commander,
            "### signature spell": sig_spell
        }

        for line in decklist_str.splitlines():
            clean_line = line.strip().lower()
            if clean_line in section_map:
                current_section = section_map[clean_line]
                continue
            
            match = card_pattern.match(line)
            if not match:
                continue
            
            # This logic correctly handles all variations of the model's output
            quantity_str, raw_name = match.groups()
            
            # Default to a quantity of 1 if the number is missing from the line
            quantity = int(quantity_str) if quantity_str else 1
            raw_name = raw_name.strip() if raw_name else ""

            # Skip empty lines or lines that only contain a quantity
            if not raw_name:
                continue

            # Fuzzy match the name against the pool of valid cards
            if raw_name.lower() in ["forest", "plains", "island", "swamp", "mountain"]:
                name = raw_name
            else:
                # Use a high confidence threshold to avoid incorrect matches
                best_match = process.extractOne(raw_name, card_pool.keys(), score_cutoff=85)
                if best_match:
                    name = best_match[0]
                else:
                    name = raw_name # If no good match, use the raw name (will likely fail validation)

            current_section[name] += quantity
        
        return deck, sideboard, commander, sig_spell

class NormalFormatStrategy(FormatStrategy):
    def __init__(self, name: str): # Add this constructor
        super().__init__(name)
        self.max_copies = 4

    def get_prompt_rules(self, generate_sideboard: bool) -> str:
        sideboard_rules = ""
        if generate_sideboard:
            sideboard_rules = (
                "5. After the main deck, create a `### Sideboard` section with up to 15 cards.\n"
                "6. **FOUNDATIONAL RULE: The 4-copy limit applies to the combined main deck and sideboard.**"
            )
        return f"""
[DECKBUILDING RULES]
1. The main deck must contain at least 60 cards.
2. The deck should contain between 18 and 28 lands.
3. Except for Basic Lands, you may not have more than 4 copies of any single card.
{sideboard_rules}
"""
    def validate_deck(self, decklist_str: str, card_pool: dict) -> (bool, str):
        main_deck, sideboard, _, _ = self._parse_decklist(decklist_str, card_pool)
        
        combined_deck = defaultdict(int)
        for name, quantity in list(main_deck.items()) + list(sideboard.items()):
            combined_deck[name] += quantity

        for name, quantity in combined_deck.items():
            if name.lower() not in ["forest", "plains", "island", "swamp", "mountain"]:
                if name not in card_pool:
                    return False, f"Hallucinated card '{name}'."
                if quantity > card_pool[name]["quantity"]:
                    return False, f"Used {quantity} of '{name}', but only {card_pool[name]['quantity']} available."
                if quantity > 4:
                    return False, f"Contains {quantity} copies of '{name}' (4 max)."
        
        main_deck_size = sum(main_deck.values())
        if main_deck_size < 60:
            return False, f"Main deck has {main_deck_size} cards (60 min)."
        if sum(sideboard.values()) > 15:
            return False, f"Sideboard has {sum(sideboard.values())} cards (15 max)."
        
        return True, "Deck is valid."

class CommanderFormatStrategy(FormatStrategy):
    def __init__(self, name: str): # Add this constructor
        super().__init__(name)
        self.max_copies = 1

    def get_prompt_rules(self, generate_sideboard: bool) -> str:
        return """
[DECKBUILDING RULES]
1. **FOUNDATIONAL RULE: The deck MUST contain between 30 and 42 lands.**
2. The deck MUST contain exactly 100 cards, including the commander(s).
3. Create a `### Commander` section with a valid commander.
4. **This is a singleton format. You may ONLY have ONE (1) copy of each card, except for basic lands.**
5. All cards must be within the color identity of the commander(s).
6. **STRATEGIC CONTEXT: The commander starts in a special zone and can be cast multiple times, but costs an additional {2} mana for each cast after the first (this is the "commander tax"). This makes reliable, lower-mana-cost commanders often more effective.**
"""

    def validate_deck(self, decklist_str: str, card_pool: dict) -> (bool, str):
        main_deck, _, commander_section, _ = self._parse_decklist(decklist_str, card_pool)

        if not commander_section: return False, "Validation failed: No commander found."
        
        commander_names = list(commander_section.keys())
        cmd_details = get_card_details_from_db(commander_names)

        if len(commander_names) != len(cmd_details): return False, f"Validation failed: Hallucinated commander '{', '.join(commander_names)}'."

        is_valid_commander = False
        if len(cmd_details) == 1:
            details = list(cmd_details.values())[0]
            if ("Legendary" in details["type_line"] and "Creature" in details["type_line"]) or \
               ("can be your commander" in details["oracle_text"]):
                is_valid_commander = True
        elif len(cmd_details) == 2:
            d1, d2 = list(cmd_details.values())
            if "Partner" in d1["keywords"] and "Partner" in d2["keywords"]:
                is_valid_commander = True
            elif ("Choose a Background" in d1["keywords"] and "Background" in d2["type_line"]) or \
                 ("Choose a Background" in d2["keywords"] and "Background" in d1["type_line"]):
                is_valid_commander = True
        
        if not is_valid_commander:
            return False, f"Validation failed: Invalid commander selection '{', '.join(commander_names)}'."
        
        commander_identity = set()
        for details in cmd_details.values():
            commander_identity.update(details["color_identity"])
            
        all_card_details = get_card_details_from_db(list(main_deck.keys()))
        for name, details in all_card_details.items():
            if not details["color_identity"].issubset(commander_identity):
                return False, f"Validation failed: Card '{name}' is outside the commander's color identity."

        # ** MODIFICATION: Implementing the robust, combined validation loop **
        all_cards_in_deck = {**main_deck, **commander_section}
        for name, quantity in all_cards_in_deck.items():
            if name.lower() in ["forest", "plains", "island", "swamp", "mountain"]:
                continue
            if name not in card_pool:
                return False, f"Hallucinated card '{name}'."
            if quantity > card_pool[name]["quantity"]:
                return False, f"Used {quantity} of '{name}', but only {card_pool[name]['quantity']} available."
            if quantity > 1:
                return False, f"Deck has multiple copies of '{name}' (singleton format)."

        total_cards = sum(all_cards_in_deck.values())
        if total_cards != 100:
            return False, f"Deck has {total_cards} cards, but must have exactly 100."
        
        return True, "Deck is valid."

class OathbreakerFormatStrategy(FormatStrategy):
    def __init__(self, name: str): # Add this constructor
        super().__init__(name)
        self.max_copies = 1
        
    def get_prompt_rules(self, generate_sideboard: bool) -> str:
        return """
[DECKBUILDING RULES]
1. **FOUNDATIONAL RULE: The deck MUST contain between 22 and 26 lands.**
2. The deck MUST contain exactly 60 cards total (1 Oathbreaker, 1 Signature Spell, 58 other cards).
3. Create a `### Oathbreaker` section with one Planeswalker card.
4. Create a `### Signature Spell` section with one Instant or Sorcery card.
5. All other cards must be within the color identity of the Oathbreaker.
6. This is a singleton format. You may ONLY have ONE (1) copy of each card, except for basic lands.
7. **STRATEGIC CONTEXT: The Oathbreaker and Signature Spell can be cast multiple times, but each costs an additional {2} mana for each cast after the first. This makes choosing a low-mana-cost Signature Spell critically important.**
"""
    def validate_deck(self, decklist_str: str, card_pool: dict) -> (bool, str):
        main_deck, _, oathbreaker_section, sig_spell_section = self._parse_decklist(decklist_str, card_pool)

        if not oathbreaker_section or len(oathbreaker_section) != 1:
            return False, "Deck must have exactly one Oathbreaker."
        if not sig_spell_section or len(sig_spell_section) != 1:
            return False, "Deck must have exactly one Signature Spell."

        ob_name, ss_name = list(oathbreaker_section.keys())[0], list(sig_spell_section.keys())[0]
        details = get_card_details_from_db([ob_name, ss_name])
        
        if len(details) != 2:
            return False, f"Hallucinated Oathbreaker ('{ob_name}') or Signature Spell ('{ss_name}')."
        
        ob_details, ss_details = details[ob_name], details[ss_name]

        if "Planeswalker" not in ob_details["type_line"]:
            return False, f"Oathbreaker '{ob_name}' is not a Planeswalker."
        if "Instant" not in ss_details["type_line"] and "Sorcery" not in ss_details["type_line"]:
            return False, f"Signature Spell '{ss_name}' is not an Instant or Sorcery."
        if not ss_details["color_identity"].issubset(ob_details["color_identity"]):
            return False, "Signature Spell's color identity is outside the Oathbreaker's."

        deck_identity_cards = get_card_details_from_db(list(main_deck.keys()))
        for name, card_details in deck_identity_cards.items():
            if not card_details["color_identity"].issubset(ob_details["color_identity"]):
                return False, f"Card '{name}' is outside the Oathbreaker's color identity."
        
        all_cards_in_deck = {**main_deck, **oathbreaker_section, **sig_spell_section}
        for name, quantity in all_cards_in_deck.items():
            if name.lower() in ["forest", "plains", "island", "swamp", "mountain"]:
                continue
            if name not in card_pool:
                return False, f"Hallucinated card '{name}'."
            if quantity > card_pool[name]["quantity"]:
                return False, f"Used {quantity} of '{name}', but only {card_pool[name]['quantity']} available."
            if quantity > 1:
                return False, f"Deck has multiple copies of '{name}' (singleton format)."

        total_cards = sum(all_cards_in_deck.values())
        if total_cards != 60:
            return False, f"Deck has {total_cards} cards, but must have exactly 60."
            
        land_cards_count = 0
        for name, quantity in all_cards_in_deck.items():
            if name.lower() in ["forest", "plains", "island", "swamp", "mountain"] or \
               (name in card_pool and 'Land' in card_pool[name]['type_line']):
                land_cards_count += quantity
        
        if not (22 <= land_cards_count <= 26):
            return False, f"Deck has {land_cards_count} lands, which is outside the acceptable range of 22-26."

        return True, "Deck is valid."

class CustomFormatStrategy(FormatStrategy):
    def __init__(self, name: str, rules: dict):
        super().__init__(name)
        self.min_size = rules.get("min_size", 40)
        self.max_size = rules.get("max_size", 60)
        self.max_copies = rules.get("max_copies", 4)
        self.sideboard_size = rules.get("sideboard_size", 15)
        # ** MODIFICATION: Calculate and store the dynamic land range **
        self.min_lands, self.max_lands = self._calculate_land_range()

    def _calculate_land_range(self) -> (int, int):
        """Calculates the recommended land count based on the 35-45% heuristic."""
        avg_deck_size = (self.min_size + self.max_size) / 2
        min_lands = math.floor(avg_deck_size * 0.35)
        max_lands = math.ceil(avg_deck_size * 0.45)
        return min_lands, max_lands

    def get_prompt_rules(self, generate_sideboard: bool) -> str:
        sideboard_rules = ""
        if generate_sideboard and self.sideboard_size > 0:
            sideboard_rules = f"4. Create a `### Sideboard` with up to {self.sideboard_size} cards."
        
        deck_size_rule = ""
        if self.min_size == self.max_size:
            deck_size_rule = f"1. The main deck must contain EXACTLY {self.min_size} cards."
        else:
            deck_size_rule = f"1. The main deck must contain between {self.min_size} and {self.max_size} cards."

        return f"""
[DECKBUILDING RULES]
{deck_size_rule}
2. **FOUNDATIONAL RULE: The deck MUST contain between {self.min_lands} and {self.max_lands} lands.**
3. Except for Basic Lands, you may not have more than {self.max_copies} copies of any card.
{sideboard_rules}
"""

    def validate_deck(self, decklist_str: str, card_pool: dict) -> (bool, str):
        main_deck, sideboard, _, _ = self._parse_decklist(decklist_str, card_pool)

        main_deck_size = sum(main_deck.values())
        if not (self.min_size <= main_deck_size <= self.max_size):
            return False, f"Validation failed: Deck size {main_deck_size} is outside the allowed range of {self.min_size}-{self.max_size}."
        
        # ** MODIFICATION: Add the dynamic land count validation **
        land_cards_count = 0
        for name, quantity in main_deck.items():
            if name.lower() in ["forest", "plains", "island", "swamp", "mountain"] or \
               (name in card_pool and 'Land' in card_pool[name]['type_line']):
                land_cards_count += quantity
        
        if not (self.min_lands <= land_cards_count <= self.max_lands):
            return False, f"Validation failed: Deck has {land_cards_count} lands, which is outside the calculated range of {self.min_lands}-{self.max_lands} for this deck size."

        sideboard_size = sum(sideboard.values())
        if sideboard_size > self.sideboard_size:
            return False, f"Validation failed: Sideboard has {sideboard_size} cards, but a maximum of {self.sideboard_size} is allowed."

        combined_deck = defaultdict(int)
        for name, quantity in list(main_deck.items()) + list(sideboard.items()):
            combined_deck[name] += quantity

        for name, quantity in combined_deck.items():
            if name.lower() not in ["forest", "plains", "island", "swamp", "mountain"]:
                if name not in card_pool:
                    return False, f"Validation failed: Hallucinated card '{name}'."
                if quantity > card_pool[name]["quantity"]:
                    return False, f"Validation failed: Used {quantity} of '{name}', but only {card_pool[name]['quantity']} available."
                if quantity > self.max_copies:
                    return False, f"Validation failed: Deck contains {quantity} copies of '{name}' ({self.max_copies} max)."

        return True, "Deck is valid."

# --- Factory Function ---
def get_format_strategy(format_name: str, custom_rules: dict = None) -> FormatStrategy:
    """Factory to select the correct strategy object."""
    format_map = {
        "standard": NormalFormatStrategy("standard"),
        "pioneer": NormalFormatStrategy("pioneer"),
        "modern": NormalFormatStrategy("modern"),
        "legacy": NormalFormatStrategy("legacy"),
        "vintage": NormalFormatStrategy("vintage"),
        "pauper": NormalFormatStrategy("pauper"),
        "commander": CommanderFormatStrategy("commander"),
        "oathbreaker": OathbreakerFormatStrategy("oathbreaker"),
    }
    if format_name == "custom":
        return CustomFormatStrategy("custom", custom_rules or {})
    
    strategy = format_map.get(format_name.lower())
    if not strategy:
        raise ValueError(f"Unsupported format: {format_name}")
    return strategy
