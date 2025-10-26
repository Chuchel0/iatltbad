import sqlite3
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import shutil
from pathlib import Path

from .core import data_ingestion, vectorization, deck_builder
from .core.formats import get_format_strategy, fetch_and_validate_commander, fetch_and_validate_oathbreaker
from .models.schemas import DeckRequest, StatusResponse

# --- App Setup ---
app = FastAPI(title="I-Am-Too-Lazy-To-Build-A-Deck")

# Define a temporary directory for uploads.
TEMP_DIR = Path("temp_uploads")
TEMP_DIR.mkdir(exist_ok=True)

# Create a Path object for the static directory
static_dir = Path(__file__).resolve().parent / "static"

# Mount the static directory to the "/static" path
app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/")
async def read_index():
    """Serves the main index.html file."""
    index_path = static_dir / "index.html"
    return FileResponse(index_path)


@app.on_event("startup")
def on_startup():
    """Ensure databases and models are ready when the app starts."""
    print("Server starting up...")
    data_ingestion.initialize_database()
    vectorization.initialize_vector_db()
    vectorization.load_embedding_model() # Pre-load the model for faster responses
    print("Startup complete. All resources initialized.")


@app.post("/upload-collection", response_model=StatusResponse)
async def upload_collection(file: UploadFile = File(...)):
    """
    Endpoint to upload a user's card collection CSV.
    This triggers the ingestion and vectorization pipeline.
    """
    try:
        temp_path = TEMP_DIR / file.filename
        with temp_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # We can count cards before and after to report how many were new.
        conn = data_ingestion.sqlite3.connect(data_ingestion.DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(scryfall_id) FROM cards")
        count_before = cursor.fetchone()[0]
        conn.close()

        # Run the ingestion and vectorization processes
        data_ingestion.process_collection_csv(str(temp_path))
        
        collection = vectorization.initialize_vector_db()
        cards_to_embed = vectorization.get_cards_without_embeddings(collection)
        vectorization.create_and_store_embeddings(collection, cards_to_embed)

        conn = data_ingestion.sqlite3.connect(data_ingestion.DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(scryfall_id) FROM cards")
        count_after = cursor.fetchone()[0]
        conn.close()

        new_cards = count_after - count_before
        
        return {"message": "Collection processed successfully.", "new_cards_added": new_cards}
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"An error occurred: {e}")
    finally:
        # Clean up the temporary file
        if temp_path.exists():
            temp_path.unlink()


@app.post("/build-deck")
async def build_deck_endpoint(request: DeckRequest):
    try:
        # ** MODIFICATION: The entire pre-flight check block is now correct. **
        try:
            # Commander pre-validation
            if request.format == "commander" and request.commander_name:
                print(f"Pre-validating commander: {request.commander_name}")
                commander_identity = fetch_and_validate_commander(request.commander_name)
                request.colors = list(commander_identity)
            
            # Oathbreaker pre-validation (now correctly uses its own fields)
            if request.format == "oathbreaker" and request.oathbreaker_name:
                print(f"Pre-validating oathbreaker: {request.oathbreaker_name}")
                ob_identity = fetch_and_validate_oathbreaker(request.oathbreaker_name, request.signature_spell_name)
                request.colors = list(ob_identity)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        
        # --- The main pipeline begins ---
        print(f"Received deck request for format '{request.format}': {request.dict()}")
        strategy = get_format_strategy(request.format, request.custom_rules)

        candidate_ids = deck_builder.filter_cards_by_constraints(request, strategy)
        if not candidate_ids:
            return {"deck": f"No cards in your collection match the selected colors/format ('{request.format}')."}

        retrieved_ids = deck_builder.retrieve_relevant_cards(candidate_ids, request)
        special_ids = deck_builder.get_special_candidates(candidate_ids, strategy)
        
        final_candidate_pool_ids = list(set(retrieved_ids + special_ids))
        
        # --- This is the answer to your 4th question ---
        if request.commander_name:
            # We must find the scryfall_id for the commander to ensure it's in the pool
            conn = sqlite3.connect(deck_builder.DB_PATH)
            cursor = conn.cursor()
            cursor.execute("SELECT scryfall_id FROM cards WHERE name = ?", (request.commander_name,))
            result = cursor.fetchone()
            if result:
                final_candidate_pool_ids.append(result[0])
            conn.close()
        # A similar block would be needed for Oathbreaker/SS if they weren't already found by get_special_candidates
        
        final_candidate_pool_ids = list(set(final_candidate_pool_ids)) # Remove duplicates again
        print(f"Final combined pool size for LLM: {len(final_candidate_pool_ids)}")
        
        if not final_candidate_pool_ids:
            return {"deck": "Could not find any relevant cards for this request."}

        card_pool = deck_builder.get_cards_with_quantities(final_candidate_pool_ids)
        if not card_pool:
            return {"deck": "Error fetching card data."}

        # ** THE UNIVERSAL CONSTRAINED QUANTITY ALGORITHM **
        # This replaces the old 'is_singleton' block entirely.
        print(f"Applying format rule: max_copies = {strategy.max_copies}")
        for card_name in card_pool:
            user_owned_quantity = card_pool[card_name]['quantity']
            # The true available quantity is the minimum of the rule and what the user owns.
            card_pool[card_name]['quantity'] = min(strategy.max_copies, user_owned_quantity)

        final_prompt = deck_builder.construct_llm_prompt(card_pool, request, strategy)
        generated_deck_str = deck_builder.generate_deck(final_prompt)
        
        # The validator must also be aware of the constrained pool to check against
        is_valid, message = strategy.validate_deck(generated_deck_str, card_pool)
        
        if not is_valid:
            print(f"LLM produced an invalid deck for format '{strategy.name}': {message}")
            return {"deck": f"The AI failed to generate a valid deck. Reason: {message}\n\nRaw Output:\n{generated_deck_str}"}

        return {"deck": generated_deck_str}
    
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"An unexpected error occurred: {e}")