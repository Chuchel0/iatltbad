import sqlite3
import chromadb
from sentence_transformers import SentenceTransformer
from pathlib import Path

# --- Constants ---
BASE_DIR = Path(__file__).resolve().parent.parent
DB_DIR = BASE_DIR / "db"
DB_PATH = DB_DIR / "magus.db"
CHROMA_PATH = DB_DIR / "chroma"
MODEL_NAME = 'all-MiniLM-L6-v2'

# --- Global variable for the model ---
# We load the model once and reuse it to avoid reloading it on every call.
# This is a form of in-memory caching.
embedding_model = None


def load_embedding_model():
    """Loads the sentence-transformer model into the global variable."""
    global embedding_model
    if embedding_model is None:
        print(f"Loading embedding model: '{MODEL_NAME}'...")
        embedding_model = SentenceTransformer(MODEL_NAME)
        print("Model loaded successfully.")


def initialize_vector_db():
    """Initializes and returns a persistent ChromaDB client and collection."""
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    # 'get_or_create' is idempotent. It safely returns the collection if it exists.
    collection = client.get_or_create_collection(name="magic_cards")
    return collection


def get_cards_without_embeddings(collection):
    """
    Identifies which cards in the SQLite DB are missing from the ChromaDB collection.
    """
    # Get all card IDs from the vector database
    existing_vector_ids = set(collection.get(include=[])['ids'])

    # Get all card IDs from the relational database
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT scryfall_id, name, type_line, oracle_text, keywords FROM cards")
    all_cards_data = cursor.fetchall()
    conn.close()

    # Find which cards are missing from the vector store
    cards_to_embed = [
        card for card in all_cards_data if card[0] not in existing_vector_ids
    ]
    
    print(f"Found {len(existing_vector_ids)} cards with existing embeddings.")
    print(f"Found {len(cards_to_embed)} cards needing new embeddings.")
    
    return cards_to_embed


def create_and_store_embeddings(collection, cards_to_embed: list):
    """
    Generates embeddings for a list of cards and stores them in ChromaDB.
    """
    if not cards_to_embed:
        print("No new cards to embed. Vector database is up-to-date.")
        return

    load_embedding_model() # Ensure the model is loaded before use
    
    # Prepare documents and metadata for batch processing
    documents = []
    metadatas = []
    ids = []

    print(f"Preparing {len(cards_to_embed)} cards for embedding...")
    for scryfall_id, name, type_line, oracle_text, keywords in cards_to_embed:
        # This is the text we will embed. It's the semantic core of the card.
        document = f"Name: {name}. Type: {type_line}. Text: {oracle_text}. Keywords: {keywords}"
        documents.append(document)
        metadatas.append({"name": name, "scryfall_id": scryfall_id})
        ids.append(scryfall_id)

    print("Generating embeddings (this may take a moment for large collections)...")
    embeddings = embedding_model.encode(documents, show_progress_bar=True)
    
    print(f"Storing {len(ids)} new embeddings in ChromaDB...")
    # Add to ChromaDB in a single batch operation for efficiency.
    collection.add(
        embeddings=embeddings.tolist(), # ChromaDB expects a list of lists
        documents=documents,
        metadatas=metadatas,
        ids=ids
    )
    print("Embeddings stored successfully.")


def main():
    """Main orchestration function for the vectorization script."""
    print("--- Starting Vectorization Process ---")
    collection = initialize_vector_db()
    cards_to_embed = get_cards_without_embeddings(collection)
    create_and_store_embeddings(collection, cards_to_embed)
    print("--- Vectorization Process Complete ---")

if __name__ == "__main__":
    main()