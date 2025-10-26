import sqlite3
import pandas as pd
import requests
import time
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_DIR = BASE_DIR / "db"
DB_PATH = DB_DIR / "magus.db"
SCRAP_API_URL = "https://api.scryfall.com/cards/{scryfall_id}"

def initialize_database():
    """Creates/updates the database schema, now including the 'legalities' column."""
    DB_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS cards (
        scryfall_id TEXT PRIMARY KEY, name TEXT NOT NULL, mana_cost TEXT, cmc REAL NOT NULL,
        type_line TEXT, oracle_text TEXT, power TEXT, toughness TEXT, colors TEXT,
        color_identity TEXT NOT NULL, keywords TEXT NOT NULL, image_uris TEXT,
        legalities TEXT NOT NULL -- ** MODIFICATION: Added the legalities column **
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_collection (
        scryfall_id TEXT PRIMARY KEY,
        quantity INTEGER NOT NULL,
        FOREIGN KEY (scryfall_id) REFERENCES cards(scryfall_id)
    )
    """)
    conn.commit()
    conn.close()
    print("Database initialized successfully.")

def fetch_card_data_from_api(scryfall_id: str): # -> dict | None
    try:
        response = requests.get(SCRAP_API_URL.format(scryfall_id=scryfall_id))
        response.raise_for_status()
        time.sleep(0.05) # 50ms delay
        return response.json()
    except requests.exceptions.RequestException as e:
        print(f"Error fetching data for {scryfall_id}: {e}")
        return None

def parse_card_data(api_data: dict) -> dict:
    card_face = api_data.get('card_faces', [api_data])[0]
    return {
        "scryfall_id": api_data.get("id"), "name": card_face.get("name"),
        "mana_cost": card_face.get("mana_cost", ""), "cmc": api_data.get("cmc", 0.0),
        "type_line": card_face.get("type_line"), "oracle_text": card_face.get("oracle_text", ""),
        "power": card_face.get("power"), "toughness": card_face.get("toughness"),
        "colors": ",".join(card_face.get("colors", [])),
        "color_identity": ",".join(api_data.get("color_identity", [])),
        "keywords": ",".join(api_data.get("keywords", [])),
        "image_uris": json.dumps(api_data.get("image_uris", {})),
        # ** MODIFICATION: Extract and store the legalities as a JSON string **
        "legalities": json.dumps(api_data.get("legalities", {}))
    }

def get_existing_card_ids(cursor: sqlite3.Cursor, scryfall_ids: list) -> set:
    if not scryfall_ids: return set()
    placeholders = ",".join("?" for _ in scryfall_ids)
    query = f"SELECT scryfall_id FROM cards WHERE scryfall_id IN ({placeholders})"
    cursor.execute(query, scryfall_ids)
    return {row[0] for row in cursor.fetchall()}

def process_collection_csv(csv_path: str):
    df = pd.read_csv(csv_path)
    required_cols = ["Scryfall ID", "Quantity"]
    if not all(col in df.columns for col in required_cols):
        raise ValueError(f"CSV must contain 'Scryfall ID' and 'Quantity' columns.")
        
    collection_data = df[required_cols].dropna().set_index("Scryfall ID").to_dict()["Quantity"]
    all_ids = list(collection_data.keys())
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    existing_ids = get_existing_card_ids(cursor, all_ids)
    new_ids = [id for id in all_ids if id not in existing_ids]
    print(f"Fetching data for {len(new_ids)} new cards...")
    cards_to_insert = []
    for scryfall_id in new_ids:
        api_data = fetch_card_data_from_api(scryfall_id)
        if api_data:
            cards_to_insert.append(tuple(parse_card_data(api_data).values()))
            
    if cards_to_insert:
        # ** MODIFICATION: Update INSERT statement for 13 columns **
        cursor.executemany("INSERT INTO cards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", cards_to_insert)
        print(f"Inserted {len(cards_to_insert)} new cards into 'cards' table.")

    print("Updating 'user_collection' table...")
    cursor.execute("DELETE FROM user_collection")
    collection_to_insert = list(collection_data.items())
    cursor.executemany("INSERT INTO user_collection (scryfall_id, quantity) VALUES (?, ?)", collection_to_insert)
    print(f"Updated user collection with {len(collection_to_insert)} unique cards.")
    
    conn.commit()
    conn.close()