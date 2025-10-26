import sqlite3
import os
import re
from pathlib import Path
from collections import defaultdict
from typing import List, Dict
from perplexity import Perplexity
from dotenv import load_dotenv

from . import vectorization
from .formats import FormatStrategy # Import the strategy class
from ..models.schemas import DeckRequest

load_dotenv()

# --- Constants ---
BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "db" / "magus.db"
N_CANDIDATES = 150 # You can tune this
PILLAR_CONCEPTS = {
    "ramp": ("Mana ramp, mana acceleration, cheap mana rocks", 20),
    "draw": ("Card advantage, drawing cards, cantrips", 25),
    "threats": ("Efficient and powerful creatures, game-ending threats, finishers", 40),
    "removal": ("Low-cost instant-speed removal, board wipes, creature destruction", 35),
    "synergy": ("Value engine, synergistic interactions, combo pieces", 40),
}

def filter_cards_by_constraints(request: DeckRequest, strategy: FormatStrategy) -> List[str]:
    """Filters cards by color AND format legality using a robust JSON query."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    conditions = []
    
    # Color exclusion logic (this part is correct and remains unchanged)
    all_colors = {'W', 'U', 'B', 'R', 'G'}
    selected_colors = set(request.colors)
    forbidden_colors = all_colors - selected_colors
    if selected_colors:
        for color in forbidden_colors:
            conditions.append(f"C.color_identity NOT LIKE '%{color}%'")
    if not request.include_colorless:
        conditions.append("C.color_identity != ''")
    elif not selected_colors and request.include_colorless:
        conditions.append("C.color_identity = ''")
    
    # ** MODIFICATION: Use json_extract for robust legality filtering **
    if strategy.name != "custom":
        # This new query extracts the value for the format's key (e.g., 'modern')
        # from the 'legalities' JSON string and checks if that value is 'legal'.
        conditions.append(f"json_extract(C.legalities, '$.{strategy.name}') = 'legal'")

    query = "SELECT C.scryfall_id FROM cards C JOIN user_collection U ON C.scryfall_id = U.scryfall_id"
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    
    cursor.execute(query)
    filtered_ids = [row[0] for row in cursor.fetchall()]
    conn.close()
    
    print(f"Hard filtering for format '{strategy.name}' resulted in {len(filtered_ids)} cards.")
    return filtered_ids

def retrieve_relevant_cards(candidate_ids: List[str], request: DeckRequest) -> List[str]:
    # This function's logic is sound and does not need changes.
    vectorization.load_embedding_model(); collection = vectorization.initialize_vector_db()
    retrieved_ids = set()
    if request.prompt:
        print(f"Performing semantic search for prompt: '{request.prompt}'")
        query_embedding = vectorization.embedding_model.encode(request.prompt).tolist()
        results = collection.query(query_embeddings=[query_embedding], n_results=min(N_CANDIDATES, len(candidate_ids)), where={"scryfall_id": {"$in": candidate_ids}})
        if results and results.get('ids') and results['ids'][0]: retrieved_ids.update(results['ids'][0])
    else:
        print("Performing 'Pillars of Strategy' retrieval for empty prompt.")
        for concept, n_results in PILLAR_CONCEPTS.values():
            query_embedding = vectorization.embedding_model.encode(concept).tolist()
            results = collection.query(query_embeddings=[query_embedding], n_results=min(n_results, len(candidate_ids)), where={"scryfall_id": {"$in": candidate_ids}})
            if results and results.get('ids') and results['ids'][0]: retrieved_ids.update(results['ids'][0])
    print(f"Total retrieved cards for LLM consideration: {len(retrieved_ids)}")
    return list(retrieved_ids)

def get_special_candidates(candidate_ids: List[str], strategy: FormatStrategy) -> List[str]:
    """Deterministically finds all cards that are valid special roles (Commander, Oathbreaker)."""
    if not candidate_ids:
        return []

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in candidate_ids)
    
    sql_filter = ""
    if strategy.name == "commander":
        sql_filter = "AND (type_line LIKE '%Legendary%Creature%' OR oracle_text LIKE '%can be your commander%')"
    elif strategy.name == "oathbreaker":
        sql_filter = "AND type_line LIKE '%Planeswalker%'"
    else:
        return [] # No special candidates for this format

    query = f"""
    SELECT scryfall_id FROM cards
    WHERE scryfall_id IN ({placeholders}) {sql_filter}
    """
    
    cursor.execute(query, candidate_ids)
    special_ids = [row[0] for row in cursor.fetchall()]
    conn.close()
    
    print(f"Found {len(special_ids)} guaranteed special candidates for format '{strategy.name}'.")
    return special_ids

def get_cards_with_quantities(retrieved_ids: List[str]) -> Dict[str, Dict]:
    """Fetches full card data, EXCLUDING basic lands."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    placeholders = ",".join("?" for _ in retrieved_ids)
    query = f"""
    SELECT C.name, C.mana_cost, C.type_line, C.power, C.toughness, C.oracle_text, U.quantity
    FROM cards C JOIN user_collection U ON C.scryfall_id = U.scryfall_id
    WHERE C.scryfall_id IN ({placeholders})
    """
    cursor.execute(query, retrieved_ids)
    
    card_pool = {}
    for row in cursor.fetchall():
        # **MODIFICATION**: Explicitly filter out basic lands from the pool
        type_line = row[2]
        if 'Basic Land' in type_line:
            continue
        
        card_pool[row[0]] = {
            "mana_cost": row[1], "type_line": type_line, "power": row[3], "toughness": row[4],
            "oracle_text": row[5], "quantity": row[6]
        }
    conn.close()
    return card_pool

def construct_llm_prompt(card_pool: Dict[str, Dict], request: DeckRequest, strategy: FormatStrategy) -> str:
    """The final, hardened prompt with all components restored."""
    categorized_cards = defaultdict(list)
    for name, data in card_pool.items():
        card_str = f"- {name} ({data['quantity']} available) | {data['mana_cost']} | {data['type_line']} | Text: {data['oracle_text'] or 'N/A'}"
        type_line = data['type_line']
        if 'Creature' in type_line:
            categorized_cards['Creatures'].append(card_str)
        elif 'Land' in type_line:
            categorized_cards['Non-Basic Lands'].append(card_str)
        else:
            categorized_cards['Spells'].append(card_str)

    prompt_sections = [f"[{cat.upper()}]\n" + "\n".join(cards) for cat, cards in sorted(categorized_cards.items())]
    available_cards_str = "\n\n".join(prompt_sections)
    
    # Get the dynamic rules from the strategy object
    format_rules = strategy.get_prompt_rules(request.generate_sideboard)

    preselection_text = ""
    # ** MODIFICATION: Use the correct field and logic for each format **
    if request.format == "commander" and request.commander_name:
        preselection_text = f"\n[PRE-SELECTED COMMANDER]\nYour commander MUST be '{request.commander_name}'."
    elif request.format == "oathbreaker" and request.oathbreaker_name:
        preselection_text = f"\n[PRE-SELECTED OATHBREAKER]\nYour Oathbreaker MUST be '{request.oathbreaker_name}'."
        if request.signature_spell_name:
            preselection_text += f"\nYour Signature Spell MUST be '{request.signature_spell_name}'."

    return f"""
You are a precise and logical Magic: The Gathering deck building assistant.

First, think through your strategy inside a `<think>` block using the MANDATORY four-step process below. Then, provide ONLY the decklist.

[MANDATORY THINKING TEMPLATE]
**Step 1: Core Synergy.**
(Identify the 3-5 most essential "engine" cards for the user's goal here.)

**Step 2: Supporting Cast.**
(Select cards that directly support the core engine here.)

**Step 3: Role Filling & Curve.**
(Select the remaining cards to ensure a balanced mana curve and cover defensive/utility roles here.)

**Step 4: Final Tally.**
(State your final planned count of Creatures, Spells, and Lands. This must sum to the required number of non-land cards for the format.)

[USER GOAL]
{request.prompt or "Build the most synergistic and powerful deck possible with the given cards."}

{preselection_text}

{format_rules}

[UNIVERSAL RULES]
1. Your <think> block MUST be only the completed 4-step template.
2. You MUST respect the "available" quantity for each card.
3. You MUST ONLY select cards that appear in the lists below.
4. **You MUST base your reasoning EXCLUSIVELY on the card "Text:" provided. Your outside knowledge may be incorrect.**
5. The final output outside the <think> block MUST NOT contain any commentary or parentheses.

[AVAILABLE CARDS]
{available_cards_str}

[OUTPUT FORMAT]
Your entire response after the <think> block must be ONLY the decklist in the following format. Use the correct section headers and the "Quantity x Name" format for every card.

### Creatures
4 x Card Name
1 x Another Creature

### Spells
3 x Spell Name
1 x Another Spell

### Lands
2 x Some Non-Basic Land
15 x Forest
7 x Plains
"""

def generate_deck(prompt: str) -> str:
    """Uses the Perplexity API with a low temperature to enforce concise reasoning."""
    try:
        client = Perplexity(
            api_key=os.getenv("PPLX_API_KEY"),
            timeout=120.0
        )
        messages = [{"role": "system", "content": "You are a precise and logical Magic: The Gathering deck building assistant."},
                    {"role": "user", "content": prompt}]
        response = client.chat.completions.create(
            model="sonar-reasoning-pro",
            messages=messages,
            max_tokens=4096,
            # **MODIFICATION**: Low temperature to reduce verbosity and randomness
            temperature=0.1
        )
        return response.choices[0].message.content
    
    except Exception as e:
        print(f"Error calling Perplexity API: {e}")
        return f"Error: Could not connect to the Perplexity API. {e}"