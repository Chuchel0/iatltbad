document.addEventListener('DOMContentLoaded', () => {
    // --- Element References ---
    const csvFileInput = document.getElementById('csv-file-input');
    const uploadButton = document.getElementById('upload-button');
    const uploadStatus = document.getElementById('upload-status');
    const promptInput = document.getElementById('prompt-input');
    const buildDeckButton = document.getElementById('build-deck-button');
    const deckOutput = document.getElementById('deck-output');
    const loadingIndicator = document.getElementById('loading-indicator');

    const formatSelect = document.getElementById('format-select');
    const generateSideboardCheckbox = document.getElementById('generate-sideboard');

    const commanderContainer = document.getElementById('commander-specific-container');
    const commanderNameInput = document.getElementById('commander-name-input');
    
    const oathbreakerContainer = document.getElementById('oathbreaker-specific-container');
    const oathbreakerNameInput = document.getElementById('oathbreaker-name-input');
    const signatureSpellInput = document.getElementById('signature-spell-input');
    
    const customRulesContainer = document.getElementById('custom-rules-container');
    const customSideboardSizeInput = document.getElementById('custom-sideboard-size');
    const colorCheckboxes = document.getElementById('color-checkboxes');
    
    const deckSizeSliderEl = document.getElementById('deck-size-slider');
    const deckSizeDisplay = document.getElementById('deck-size-display');

    // --- noUiSlider Initialization ---
    const deckSizeSlider = noUiSlider.create(deckSizeSliderEl, {
        start: [60, 100],
        connect: true,
        step: 1,
        range: { 'min': 10, 'max': 200 }
    });
    deckSizeSlider.on('update', (values, handle) => {
        deckSizeDisplay.innerHTML = `${parseInt(values[0])} - ${parseInt(values[1])}`;
    });

    // --- Main UI State Update Function ---
    function updateUIState() {
        const format = formatSelect.value;
        const commanderName = commanderNameInput.value.trim();
        const oathbreakerName = oathbreakerNameInput.value.trim();

        // Hide/show format-specific sections
        document.querySelectorAll('.specific-container').forEach(el => el.classList.add('hidden'));
        if (format === 'commander') commanderContainer.classList.remove('hidden');
        if (format === 'oathbreaker') oathbreakerContainer.classList.remove('hidden');
        if (format === 'custom') customRulesContainer.classList.remove('hidden');

        // Disable sideboard for Commander/Oathbreaker
        const sideboardDisabled = (format === 'commander' || format === 'oathbreaker');
        generateSideboardCheckbox.disabled = sideboardDisabled;
        if (sideboardDisabled) generateSideboardCheckbox.checked = false;

        // Disable custom sideboard size if sideboard is not generated
        customSideboardSizeInput.disabled = !generateSideboardCheckbox.checked;

        // Disable color selection if a commander/oathbreaker is specified
        const colorsDisabled = (format === 'commander' && commanderName) || (format === 'oathbreaker' && oathbreakerName);
        colorCheckboxes.classList.toggle('disabled', colorsDisabled);
        document.querySelectorAll('#color-checkboxes input').forEach(cb => cb.disabled = colorsDisabled);
    }

    // --- Event Listeners ---
    formatSelect.addEventListener('change', updateUIState);
    generateSideboardCheckbox.addEventListener('change', updateUIState);
    commanderNameInput.addEventListener('input', updateUIState);
    oathbreakerNameInput.addEventListener('input', updateUIState);
    uploadButton.addEventListener('click', handleUpload);
    buildDeckButton.addEventListener('click', handleBuildDeck);

    // Initial UI state on page load
    updateUIState();

    // --- Handler Functions ---
    async function handleUpload() {
        const file = csvFileInput.files[0];
        if (!file) {
            uploadStatus.textContent = 'Error: Please select a CSV file first.';
            return;
        }
        const formData = new FormData();
        formData.append('file', file);
        uploadStatus.textContent = 'Uploading and processing... This may take a moment.';
        try {
            const response = await fetch('/upload-collection', {
                method: 'POST',
                body: formData,
            });
            if (!response.ok) throw new Error(`Server error: ${response.statusText}`);
            const result = await response.json();
            uploadStatus.textContent = `${result.message} Added ${result.new_cards_added} new cards.`;
        } catch (error) {
            console.error('Upload failed:', error);
            uploadStatus.textContent = `Upload failed: ${error.message}`;
        }
    }

    async function handleBuildDeck() {
        // --- 1. Get references to all necessary HTML elements ---
        const formatSelect = document.getElementById('format-select');
        const generateSideboardCheckbox = document.getElementById('generate-sideboard');
        const deckOutput = document.getElementById('deck-output');
        const loadingIndicator = document.getElementById('loading-indicator');
        const reasoningContainer = document.getElementById('reasoning-container');
        const reasoningOutput = document.getElementById('reasoning-output');

        // --- 2. Reset the UI for a new request ---
        deckOutput.textContent = '';
        loadingIndicator.classList.remove('hidden');
        reasoningContainer.classList.add('hidden');

        // --- 3. Read ALL user inputs from the form ---
        const selectedColors = Array.from(document.querySelectorAll('#color-checkboxes input:checked')).map(cb => cb.value);
        const includeColorless = document.getElementById('include-colorless').checked; // Correctly reads the live state
        const format = formatSelect.value;
        const generateSideboard = generateSideboardCheckbox.checked;

        // --- 4. Frontend validation check ---
        if (selectedColors.length === 0 && !includeColorless) {
            deckOutput.textContent = 'Error: You must select at least one color or check "Include Colorless Cards".';
            loadingIndicator.classList.add('hidden');
            return;
        }

        // --- 5. Gather format-specific rules ---
        let customRules = null;
        if (format === 'custom') {
            const sliderValues = document.getElementById('deck-size-slider').noUiSlider.get();
            customRules = {
                min_size: parseInt(sliderValues[0], 10),
                max_size: parseInt(sliderValues[1], 10),
                max_copies: parseInt(document.getElementById('custom-max-copies').value, 10),
                sideboard_size: generateSideboard ? parseInt(document.getElementById('custom-sideboard-size').value, 10) : 0
            };
        }

        // --- 6. Construct the request body using the correct variables ---
        const requestBody = {
            prompt: document.getElementById('prompt-input').value,
            colors: selectedColors,
            include_colorless: includeColorless, // THIS IS THE FIX. It uses the variable, not a hardcoded value.
            format: format,
            generate_sideboard: generateSideboard,
            custom_rules: customRules,
            commander_name: document.getElementById('commander-name-input').value.trim() || null,
            oathbreaker_name: document.getElementById('oathbreaker-name-input').value.trim() || null,
            signature_spell_name: document.getElementById('signature-spell-input').value.trim() || null
        };
        
        // --- 7. Perform the API call and handle the response ---
        try {
            const response = await fetch('/build-deck', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(requestBody),
            });

            const resultText = await response.text();
            const result = JSON.parse(resultText);

            if (!response.ok) {
                let errorMessage = result.detail || 'Server returned an error.';
                if (result.deck) {
                    reasoningOutput.textContent = result.deck;
                    reasoningContainer.classList.remove('hidden');
                    reasoningContainer.open = true;
                }
                throw new Error(errorMessage);
            }
            
            const rawOutput = result.deck;
            let reasoningBlocks = "No reasoning block found.";
            let decklist = rawOutput;

            const lastThinkEndIndex = rawOutput.lastIndexOf('</think>');

            if (lastThinkEndIndex !== -1) {
                reasoningBlocks = rawOutput.substring(0, lastThinkEndIndex + '</think>'.length).trim();
                decklist = rawOutput.substring(lastThinkEndIndex + '</think>'.length).trim();
            }

            deckOutput.textContent = decklist;
            reasoningOutput.textContent = reasoningBlocks;
            reasoningContainer.classList.remove('hidden');
            reasoningContainer.open = false;

        } catch (error) {
            console.error('Deck building failed:', error);
            deckOutput.textContent = `Deck building failed: ${error.message}`;
            reasoningContainer.classList.add('hidden');
        } finally {
            loadingIndicator.classList.add('hidden');
        }
    }
});