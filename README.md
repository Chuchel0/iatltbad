# I-Am-Too-Lazy-To-Build-A-Deck

An AI-powered deck builder for *Magic: The Gathering* that intelligently constructs format-legal, synergistic decks from a user's personal card collection. This project leverages a sophisticated Retrieval-Augmented Generation (RAG) pipeline, a format-aware strategy pattern, and a state-of-the-art LLM to move beyond simple card filtering and perform true, context-aware deck construction.

## Table of Contents
- [Features](#features)
- [Core Technology & Architecture](#core-technology--architecture)
  - [Retrieval-Augmented Generation (RAG) Pipeline](#retrieval-augmented-generation-rag-pipeline)
  - [Format Strategy Pattern](#format-strategy-pattern)
- [System Components](#system-components)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation & Setup](#installation--setup)
- [Usage](#usage)
  - [Running in Development Mode](#running-in-development-mode)
  - [Running in Production Mode](#running-in-production-mode)
  - [Application Workflow](#application-workflow)
- [Future Work](#future-work)

## Features

- **AI-Powered Deck Construction:** Leverages a Large Language Model (Perplexity's `sonar-reasoning-pro`) to analyze a curated pool of cards and construct a coherent, synergistic deck based on a user's prompt.
- **Personal Collection Integration:** Users upload their card collection via a CSV file, ensuring all generated decks are built exclusively from cards they own.
- **Multi-Format Awareness:**
    - Supports major formats including Modern, Standard, Commander, and Oathbreaker.
    - Dynamically applies format-specific rules for deck size, legality, and singleton restrictions.
    - Includes a "Custom" format for user-defined deckbuilding rules.
- **"Build Around" Functionality:** For Commander and Oathbreaker, users can specify a specific card to build around. The system validates the choice, automatically infers the deck's color identity, and builds a deck to support that card.
- **Intelligent Retrieval for Vague Prompts:** When no specific prompt is given, the system uses a "Pillars of Strategy" multi-query search to find a balanced mix of ramp, threats, removal, and card advantage from the user's collection.
- **Robust Validation:** A multi-layered validation system ensures all generated decks are 100% legal for the chosen format, respecting deck size, copy limits, and color identity.
- **Interactive UI:** A clean, responsive web interface for uploading collections, specifying deck parameters, and viewing results, including a collapsible "AI Reasoning" block for debugging and insight.
- **Fully Containerized:** The entire application is packaged with Docker and Docker Compose for consistent, cross-platform deployment and dependency management.

## Core Technology & Architecture

This project was architected to solve the primary challenge of AI-powered deckbuilding: context window limitations and reasoning quality. A naive approach of feeding an entire card collection to an LLM is inefficient and ineffective. This application solves that problem with two key design patterns.

### Retrieval-Augmented Generation (RAG) Pipeline

The core of the application is a multi-stage RAG pipeline that separates the "search" problem from the "reasoning" problem.

1.  **Ingestion & Vectorization (Offline):** The user's card collection is processed once. Card metadata is fetched from the Scryfall API and stored in a local SQLite database. Each card's text is converted into a high-dimensional vector embedding using a sentence-transformer model (`all-MiniLM-L6-v2`) and stored in a ChromaDB vector store.
2.  **Intelligent Filtering (Online):** When a user makes a request, a multi-phase filtering process dramatically prunes the search space:
    - **Hard Filtering:** A deterministic SQL query first filters the entire collection down to only cards that match the request's hard constraints (e.g., color identity, format legality).
    - **Semantic Retrieval:** A semantic search is then performed on this much smaller, pre-filtered pool. For specific prompts, it finds the ~150 cards most similar to the user's goal. For empty prompts, it uses the "Pillars of Strategy" multi-query approach.
3.  **Guaranteed Inclusion:** For formats like Commander and Oathbreaker, a deterministic query runs in parallel to ensure all valid commander/oathbreaker candidates are included in the final pool, regardless of their semantic score.
4.  **Constrained Generation (Online):** The final, curated pool of ~150-200 highly relevant cards is then passed to the Perplexity LLM. The prompt is dynamically constructed with a rigid, mandatory thinking template that forces the model to follow a strict reasoning process, minimizing hallucinations and ensuring adherence to complex format rules.

### Format Strategy Pattern

To handle diverse and complex deckbuilding rules, the application uses an object-oriented Strategy Pattern.

- An abstract base class `FormatStrategy` defines a contract for all formats, specifying methods for generating prompt rules and validating a decklist.
- Concrete classes like `NormalFormatStrategy`, `CommanderFormatStrategy`, and `CustomFormatStrategy` encapsulate the unique rules for each format (deck size, copy limits, color identity, etc.).
- At runtime, a factory selects the appropriate strategy object based on user input. This object is then used to guide the entire filtering, generation, and validation pipeline, resulting in a clean, scalable, and maintainable architecture that avoids complex conditional logic.

## System Components

- **Backend:** Python, FastAPI
- **LLM:** Perplexity API (`sonar-reasoning-pro`)
- **Data Storage:** SQLite (for structured metadata)
- **Vector Store:** ChromaDB (for semantic search)
- **Embedding Model:** `sentence-transformers/all-MiniLM-L6-v2`
- **Frontend:** Vanilla HTML, CSS, JavaScript (with `noUiSlider` for UI)
- **Containerization:** Docker, Docker Compose

## Getting Started

### Prerequisites

- [Docker](https://www.docker.com/products/docker-desktop/) and Docker Compose
- A Perplexity AI API Key

### Installation & Setup

1.  **Clone the repository:**
    ```bash
    git clone <your-repository-url>
    cd deck-builder
    ```

2.  **Create the environment file:**
    Create a file named `.env` in the project root and add your API key:
    ```
    PPLX_API_KEY="your_perplexity_api_key_here"
    ```

3.  **Build and run the application:**
    Use Docker Compose to build the image and start the container in development mode.
    ```bash
    docker-compose up app --build
    ```

The application will be available at `http://127.0.0.1:8000/`.

## Usage

### Running in Development Mode

This mode enables hot-reloading, so changes to the code are automatically applied. Logs will be verbose.
```bash
docker-compose up app --build
```

### Running in Production Mode

This mode runs the application with a single worker and clean logs, suitable for deployment.
```bash
docker-compose up prod --build
```
*(Note: To switch between modes, you must first stop the running containers with `docker-compose down`)*

### Application Workflow

1.  **Upload Collection:** Navigate to the web interface and upload your collection as a CSV file. The file must contain columns named `Scryfall ID` and `Quantity`.
2.  **Set Parameters:** Choose a format, select colors (or specify a commander), write an optional prompt, and configure any other options.
3.  **Build Deck:** Click the "Build Deck" button. The system will perform the RAG pipeline and generate a deck.
4.  **View Results:** The final, validated decklist will be displayed. You can expand the "Show AI Reasoning & Validation" section to see the model's thought process.

## Future Work

- **Retry Logic:** Implement a retry loop for the LLM generation. If the first attempt fails validation, the system could automatically try again with the validation error included as feedback in the prompt.
- **Advanced Archetype Selection:** Expand the "Pillars of Strategy" into a user-selectable archetype choice (e.g., "Aggro", "Control", "Combo") for empty-prompt generation.
- **Frontend Polish:** Add loading spinners, more detailed error messages, and the ability to copy the final decklist to the clipboard.