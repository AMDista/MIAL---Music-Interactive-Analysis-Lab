# MIAL — Music Interactive Analysis Lab

A modern web application for MusicXML score analysis, powered by [music21](https://web.mit.edu/music21/) and [Verovio](https://www.verovio.org/), with **optional** AI integration (Bring Your Own Key).

> **MIAL is not an AI system.** It is a musicological analysis tool built on the Python library music21. All core analysis features — melodic, harmonic, structural, and symmetry analysis — run entirely through music21, without any AI component. The AI integration is an optional module that requires the user to supply their own API key; it is disabled by default.

![Application Screenshot](static/screenshot.png)

## Citing MIAL

If you use MIAL in your research, please cite:

> Alves, Miguel. (2025). MIAL — Music Interactive Analysis Lab (v0.7.1.1). Zenodo. https://doi.org/10.5281/zenodo.17834711

## AI Transparency Notice

MIAL includes an **optional** AI integration module that allows users to connect to large language models (OpenAI, Ollama, LM Studio, or other OpenAI-compatible endpoints) for contextual analysis of musicological data. This module:

- Is **disabled by default** — no AI functionality is active without explicit user configuration.
- Requires the user to **provide their own API key** (Bring Your Own Key / BYOK). MIAL does not include, distribute, or host any language model.
- Functions as a **pass-through**: MIAL sends the user's prompt along with analysis data extracted by music21 to the user's chosen endpoint, and displays the response.

Under the [EU AI Act (Regulation 2024/1689), Article 50(4)](https://eur-lex.europa.eu/eli/reg/2024/1689), the obligation to disclose AI-generated content falls on the **deployer** (the user who activates the AI feature and generates content), not on the tool provider. MIAL is not a generative AI system within the meaning of Article 3(60) or Article 50(2) of the AI Act.

Users who activate the AI integration and publish AI-assisted analysis are responsible for appropriate disclosure in accordance with applicable law and academic integrity standards.

## 🚀 Main Features

### 🎼 Musical Analysis (music21 — no AI required)
*   **MusicXML Upload:** Support for `.xml`, `.musicxml` and `.mxl` files.
*   **General Information:** Automatic extraction of title, key, measures, instruments, and time signatures.
*   **Melodic Analysis:**
    *   Count of most common intervals.
    *   Melodic direction analysis (ascending/descending).
    *   Rhythmic analysis and note density.
*   **Harmonic Analysis:**
    *   Harmonic reduction based on selected instruments.
    *   Identification of chords and tonal functions (Roman numerals).
*   **Reports:** Detailed visualization in collapsible sections and export to TXT.

### 🎼 Professional Staff Notation Display
*   **Verovio Rendering:** Professional music engraving using Verovio Toolkit (WASM-based, deterministic MusicXML rendering; single-file local build, no CDN).
*   **Continuous Horizontal Layout:** Render unlimited measures without page breaks
*   **Dynamic Zoom Controls:** Zoom from 20% to 200% with precise 10% increments
*   **Full Scroll Support:** Horizontal and vertical scrolling for large scores

### ⚖️ Instrument Comparison
*   **Multi-Instrument View:** Compare up to 5 instruments side-by-side
*   **Dual Visualization Modes:** Piano Roll and Staff Notation
*   **Interactive Controls:** Measure range selection, zoom (20%–200%), scrolling

### 🔄 Advanced Analysis Tab
*   **Symmetry Analysis (Tonal vs Serial):**
    *   **Automatic Tonality Detection:** Upon file upload, the system detects the key centre.
    *   **Environment Selection:** Tonal (default) or Serial (12-tone) analysis.
    *   **Method:** the opening motif (length configurable, default 6 notes) is transformed:
        - **Retrograde (R):** motif in reverse order;
        - **Inversion (I):** mirror around the tonic, `(2 × tonic − pitch) mod 12`;
        - **Retrograde-Inversion (RI):** both combined.
        The transformed motif is then searched as a contiguous occurrence in the part, and each occurrence is reported with its measure range. In serial mode, the opening 12 pitch classes are treated as a tone row and all 48 row forms (P, R, I, RI × 12 transpositions) are searched.
    *   **Metrics:** each percentage is the **coverage** — the share of the part's notes that belong to at least one occurrence of the transformed motif. Occurrences and the motif itself (with its transformations) are shown in the results.
    *   **Staff Viewer:** for each transformation with occurrences, the corresponding measures are rendered with Verovio; the transformation to display can be chosen in a selector.
*   **Other Advanced Analyses:** Cadence detection, modulation tracking, voice leading, dissonance, harmonic functions, phrase structure, texture, chromatic analysis, complete statistics.

### 🎼 Harmony Reading — thesis four-state method (v1.1, phase 1)

New **Harmonia** tab implementing the method described in the thesis (§2.5.4, Annexes J/L):

*   **Pre-reading (Anexo J, A.12):** concert vs written pitch from the key signature of each part, transposing parts, leading-line suggestion (first 80 notes, 80 % coincidence, tie → highest part), time unit (compound metres → dotted beat), provenance (`<software>` field, OMR flagged).
*   **`music21 sem ajustes` (`chordify`)** shown per beat next to the proposal.
*   **`music21 sob script`** — weighted chord proposal per beat (duration × part role × metric position, chord templates with penalties, bass bonus, continuity and per-measure reduction; parameters of Quadro L.1), plus Roman numeral, inversion and function (T/S/D) with the L-R3 cadential 6/4 rule.
*   **Proposal table** per measure/beat with the two states side by side, staff viewer for the selected measure (Verovio), JSON/CSV export of the proposal.
*   States are persisted per score (`naive`, `script`) under `instance/analyses/<media_id>/`; the LLM reading and human-revision states arrive in the next phases.

The proposal reproduces the published `acordes_tempo.py` output exactly on the *Autos Pastoris* case study (32 measures, byte-identical labels, scores and reduction).

**Phase 2 — `music21+LLM` (v1.2):** the **Harmonia** tab adds a third step, *3. Leitura music21 + LLM*.

*   **Factual report** (`mial/analysis/report.py`): deterministic Markdown/JSON built from the script proposal and the pre-reading — per beat: melody notes `[...]`, accompaniment `{...}`, bass, weights, naïve label, top-3 candidates; plus key, time unit, leading line, roles and optional context (obra, ato/cena, género/função, personagens/vozes, contexto dramático). SHA-256 hashed; the model never receives the MusicXML.
*   **Versioned protocol prompt** (`config/prompts/harmony_reading.md`, v1) with a closed chord vocabulary (`C`, `Cm`, `G7`, `Bdim7`, `Cm7b5`, `Caug`, `C6`, `C/E`, `N.C.`), Roman numeral/function rules and a strict JSON schema.
*   **Validated reading** (`mial/analysis/llm_reading.py`): the response is parsed, checks every measure/beat, the closed vocabulary and T/S/D functions; invalid answers are rejected (502) and never saved. Intervals are chunked by size and automatically split again when a reasoning model returns an empty answer (token budget exhausted).
*   **Audit trail**: the `llm` state is stored with model, agent type, prompt version + hash, report hash, number of calls, temperature and context. The UI shows per measure the model's cifra/grau/função/comentário/confiança, marks differences against the script proposal, and lets you inspect the exact report that was sent.
*   States now: `music21 sem ajustes` (`naive`), `music21 sob script` (`script`), `music21+LLM` (`llm`). The `controlo` label only exists after human revision (phase 3, next).

**Phase 3 — human revision over the score, LLM correction and final score export (v1.3):** the **Harmonia** tab adds *4. Revisão humana — proposta na pauta e partitura final*.

*   **Proposal over the score:** each measure is engraved with Verovio and the harmonic proposal is drawn as a layer of chord chips above the staff, aligned with the beats. A measure strip marks confirmed measures (`✔`).
*   **Choose or add:** for every beat the selector lists the candidates — script top-3 (with score), naïve `chordify` label, LLM reading — or *✎ outra cifra…* for a custom chord from the closed vocabulary. Grau and função (T/S/D) are derived automatically on save by the same rules as the script (`roman_and_function`).
*   **Human state (`humana`):** confirmations are stored per measure with `indice`, `numero`, `confirmado`, `cifras`; a confirmed measure overrides every other state. `Limpar confirmação` removes it.
*   **LLM correction:** *Corrigir com o LLM* re-sends the factual report with the confirmed measures as mandatory instructions; the server re-applies the human choices after validation (a disobedient model cannot overwrite them) and records `correction`, `confirmed_measures` and `humana_hash` in the `llm` state metadata.
*   **Final reading:** deterministic precedence per measure — `humana` > `llm` > `script`.
*   **Annotated score view:** *Ver partitura anotada* engraves the score with the harmony symbols above the staff (Verovio, native `<harmony>`): either the leading line on a single page (whole piece, chords on every change) or the complete score paginated (all parts; p. 1/13 on the *Autos Pastoris*). It reflects the final reading plus the unsaved draft of the open measure, and refreshes when a measure is confirmed or a beat is changed. Exposed as `POST /api/harmony/annotated-score` (`scope`: `part` | `full`, optional `draft`).
*   **Score export:** *Gerar MusicXML* injects `<harmony>` elements (root, alter, kind, bass, offset) before the event at each chord's beat into a copy of the source (on the leading line part, preserving the rest of the score and any harmony already present); *Gerar MuseScore (.mscz)* converts that MusicXML with the MuseScore CLI (`mscore -o`, offscreen via `QT_QPA_PLATFORM=offscreen` and the local X display when needed). The binary can be overridden with `MIAL_MUSESCORE_BIN`; without MuseScore the endpoint answers 400 and MusicXML remains available.
*   **API:** `POST /api/harmony/revision`, `/api/harmony/final-reading`, `/api/harmony/llm-correction`, `/api/harmony/export-score` (`format`: `musicxml` | `mscz`, optional `part_index`).

### 🤖 Optional AI Integration (BYOK — disabled by default)
*   **AI Panel:** Integrated into each report section for contextual analysis. Only available after the user configures an API key.
*   **Model Flexibility:** OpenAI-compatible remote endpoints, or local servers (LM Studio, LocalAI, Ollama).
*   **Customizable Prompts:** Prompt editor to save analysis instructions (stored in `instance/config.json`).
*   **Keys stay on the server:** the browser never receives API keys; AI requests are sent through the backend (`/api/ai/chat`, `/api/analyze_with_ai`, `/api/chat`).

### 🎨 Modern Interface
*   **Themes:** Dark Mode (default) and Light Mode.
*   **Responsive Design:** Desktop, tablet and mobile.
*   **Rich Visualization:** Markdown answers sanitised with DOMPurify before rendering.
*   **Tabbed Navigation:** Main, Comparison, Advanced Analysis.

## 🛠️ Installation and Execution

### Prerequisites
*   Python 3.10+ (3.12 recommended)
*   pip (or [uv](https://docs.astral.sh/uv/))

### Steps
1.  **Clone the repository:**
    ```bash
    git clone https://github.com/AMDista/MIAL---Music-Interactive-Analysis-Lab.git
    cd MIAL---Music-Interactive-Analysis-Lab
    ```

2.  **Install and run** (creates `.venv`, installs dependencies and starts the server):
    ```bash
    chmod +x start.sh
    ./start.sh
    ```
    Or manually:
    ```bash
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    python app.py
    ```

3.  **Open in browser:** `http://127.0.0.1:8080`

> **Note:** MIAL runs fully functional without any AI configuration. AI features only become available after configuring an endpoint/API key in Advanced Options.

### Docker

```bash
docker build -t mial .
docker run --rm -p 8080:8080 -v mial-data:/data mial
```

## ⚙️ Configuration

Runtime data lives in `instance/` (outside version control):

```
instance/
├── config.json   # user settings (API keys, theme, prompts)
└── uploads/      # uploaded scores, one directory per upload (ID), 24 h TTL
```

Environment variables:

| Variable | Default | Description |
|---|---|---|
| `MIAL_HOST` | `127.0.0.1` | Interface to bind |
| `MIAL_PORT` | `8080` | Port |
| `MIAL_INSTANCE_DIR` | `./instance` | Data directory (config and uploads) |
| `MIAL_UPLOAD_TTL_SECONDS` | `86400` | Upload retention (seconds) |
| `MIAL_MAX_UPLOAD_MB` | `50` | Maximum upload size (MB) |
| `MIAL_SCORE_CACHE_SECONDS` | `3600` | Parsed-score cache TTL |
| `MIAL_SCORE_CACHE_ENTRIES` | `16` | Maximum cached scores |

`config.example.json` shows the settings format. Defaults for prompts and providers come from `config/ai_models.json`; user values saved in `instance/config.json` override them. API keys are never returned by `GET /settings` (only `remoteApiKeySet` / `localApiKeySet` flags are exposed), and leaving a key field empty when saving keeps the stored key.

### AI Configuration

Go to **Advanced Options** (gear icon). AI features are disabled until an endpoint is configured.

- **OpenAI (online):** URL `https://api.openai.com/v1`, your API key, and a model.
- **Local (Ollama / LM Studio / LocalAI):** e.g. `http://localhost:11434/v1` or `http://localhost:1234/v1`, model name as loaded on the server.

### 🎵 AI Analysis Prompts

Customize prompts in **Advanced Options → 🎵 AI Analysis Prompts**. Available prompt keys: `piano_roll_analysis`, `section_analysis`, `comparison_analysis`, `melodic_ai_quick`, `general_ai_panel`. Placeholders such as `{instrumentName}`, `{totalNotes}`, `{startMeasure}` etc. are supported by the corresponding prompts. Saved prompts go to `instance/config.json` (the tracked `config/ai_models.json` is never modified).

## 🔌 API

All score endpoints take `media_id` (returned by `/upload`) instead of server file paths.

| Method | Route | Description |
|---|---|---|
| `POST` | `/upload` | Upload a MusicXML/MXL file (`file` field); returns `media_id` and score summary |
| `POST` | `/analyze` | General report (`media_id`, `harmonic_parts`, `analyze_intervals`, `analyze_direction`, `analyze_rhythm`) |
| `POST` | `/download_report` | Plain-text report download |
| `POST` | `/api/piano_roll` | Note data for all parts (piano roll) |
| `POST` | `/comparison_data` | Note data for selected instruments |
| `POST` | `/api/get-parts` | Parts list (name, instrument, note count) |
| `POST` | `/api/detect-tonality` | Detected key and tonic pitch class |
| `POST` | `/api/advanced-analysis` | `analysis_type` in `cadences`, `modulation`, `voice_leading`, `dissonance`, `harmonic_functions`, `phrase_structure`, `texture_advanced`, `chromatic_analysis`, `statistics`, `symmetry` (accepts `environment`, `part_index`, `motif_length`) |
| `POST` | `/api/analysis/render-staff` | Trimmed MusicXML for given measures/part |
| `POST` | `/api/harmony/preflight` | Pre-reading: pitch state, leading line, time unit, provenance, warnings |
| `POST` | `/api/harmony/proposal` | Weighted chord proposal per beat (naive + script states); accepts `melody_part`, `bass_parts` overrides |
| `POST` | `/api/harmony/state` | Stored reading states for a score |
| `POST` | `/api/harmony/export` | Download the proposal as `json` or `csv` |
| `POST` | `/api/harmony/report` | Factual report (JSON + Markdown + SHA-256) that is sent to the model; also stores optional context |
| `POST` | `/api/harmony/llm-reading` | Ask the configured model (`agent_type`: `remote`/`local`) for the structured reading; validated and stored as the `llm` state |
| `POST` | `/api/harmony/revision` | Save/clear human confirmations (one measure or a list); derives grau/função; returns combined final reading |
| `POST` | `/api/harmony/final-reading` | Combined reading (precedence `humana` > `llm` > `script`) |
| `POST` | `/api/harmony/llm-correction` | Re-run the LLM reading with the confirmed measures as mandatory constraints |
| `POST` | `/api/harmony/annotated-score` | Engraved MusicXML with the harmony layer (`scope`: `part` \| `full`; optional `draft` override for the open measure) |
| `POST` | `/api/harmony/export-score` | Download the annotated score as `musicxml` (with `<harmony>`) or `mscz` (MuseScore CLI) |
| `POST` | `/get_instrument_musicxml` | MusicXML for one instrument (optional measure range) |
| `POST` | `/get_combined_musicxml` | Combined MusicXML for several instruments |
| `GET`/`POST` | `/settings` | Read (keys masked) / save user settings |
| `GET`/`POST` | `/api/prompts` | Read / save AI prompts |
| `POST` | `/api/ai/chat` | Proxy for chat completions (`messages`, `agent_type`, optional `temperature`, `max_tokens`) |
| `POST` | `/api/analyze_with_ai` | Piano-roll analysis prompt through the configured provider |
| `POST` | `/api/chat` | Musical assistant chat |

## 📂 Project Structure

```
app.py                     # entry point (Flask app, 127.0.0.1:8080, debug off)
mial/
├── __init__.py            # application factory, error handlers, security headers
├── config.py              # settings (instance/config.json) and prompt defaults
├── storage.py             # uploads: server IDs, size limit, TTL cleanup, title extraction
├── score.py               # score cache (TTL/LRU) and MusicXML measure extraction
├── analyses.py            # persisted reading states per score (naive/script/llm/humana)
├── ai.py                  # OpenAI-compatible pass-through
├── analysis/
│   ├── general.py         # general report (melodic, rhythmic, harmonic reduction)
│   ├── advanced.py        # cadences, modulation, voice leading, texture, statistics…
│   ├── harmony.py         # weighted chord proposal per beat (Quadro L.1) + degrees/functions
│   ├── preflight.py       # pre-reading rules (pitch state, leading line, time unit, provenance)
│   ├── report.py          # factual report (Markdown/JSON + SHA-256) for the model
│   ├── llm_reading.py     # closed vocabulary, JSON parsing, validation and chunking
│   ├── score_export.py    # combined reading, <harmony> injection, MuseScore conversion
│   └── symmetry.py        # R/I/RI occurrence search (tonal and serial)
├── routes/
    ├── settings.py        # pages, settings, prompts
    ├── media.py           # upload and score data endpoints
    ├── analysis.py        # analysis, report and AI endpoints
    └── harmony.py         # preflight, proposal, report, llm-reading, state and export endpoints
config/prompts/harmony_reading.md  # versioned protocol prompt for the LLM reading (v1)
templates/index.html       # UI
static/
├── script.js, style.css
├── verovio-toolkit-wasm.js, vexflow.min.js
└── vendor/ (marked, DOMPurify, Plotly — local copies, no CDN)
config/ai_models.json      # provider defaults and base prompts
config.example.json        # example user settings (instance/config.json)
tests/                     # pytest suite (symmetry, API, storage)
docs/                      # architecture notes and original design plans
```

## 🧪 Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The suite builds synthetic MusicXML scores with music21 (including exact R/I/RI and serial row forms) and exercises the full HTTP API without needing AI providers or network access.

## 🔒 Security Notes

MIAL is designed as a local application (`127.0.0.1` by default, no authentication). To expose it on a network, put it behind a reverse proxy with authentication and TLS.

- Uploads are stored under `instance/uploads/<server-generated id>/`; clients cannot reference arbitrary server paths.
- The upload filename is reduced to its base name and only used as metadata; the stored file is `source.<ext>`.
- Uploads expire after 24 h (configurable) and are cleaned on startup and on each upload.
- `debug` is off; errors return JSON without tracebacks.
- API keys live only in `instance/config.json` (git-ignored) and never reach the browser.

## 📝 Version History

### v1.3.0
- **Harmony phase 3:** human review over the engraved score (chord proposal layer above the staff), candidate selection and custom chords from the closed vocabulary, `humana` state per measure, LLM correction with confirmed measures as hard constraints (re-applied server-side), final reading (`humana` > `llm` > `script`) and score export with `<harmony>` symbols as MusicXML or MuseScore `.mscz` (MuseScore CLI, `MIAL_MUSESCORE_BIN` override).

### v1.2.0
- **Harmony phase 2 (`music21+LLM`):** factual report (hash SHA-256, context fields), versioned prompt v1, validated JSON reading against the closed chord vocabulary, chunking with automatic split retry for reasoning models, `llm` state with full audit metadata (model, agent, prompt version/hash, report hash, calls), diff against the script proposal in the UI, report viewer.

### v1.1.0
- **Harmony tab (phase 1 of the thesis `music21+LLM` method):** pre-reading gates (pitch state, leading line, time unit, provenance/OMR), weighted per-beat chord proposal (`music21 sob script`, parameters of Quadro L.1) side by side with `music21 sem ajustes`, Roman numeral + inversion + function (T/S/D, L-R3 cadential 6/4), per-measure staff viewer, JSON/CSV export, persisted `naive`/`script` states in `instance/analyses/<media_id>/`.
- Role overrides for melody/bass parts; proposal reproduces `acordes_tempo.py` exactly on the *Autos Pastoris* case study.
- Footer/version corrected to CC BY 4.0 / v1.1.0.

### v1.0.0
- **Corrected symmetry analysis:** R/I/RI are now searched as occurrences of the transformed opening motif (tonal) or of all row forms (serial); scores are note coverage; occurrences, motif and transformations are reported; motif length is configurable; the staff viewer has a transformation selector and its controls now match the rendered markup.
- **Backend restructuring:** Flask app factory with blueprints and modules (`mial/`), uploads addressed by `media_id` with TTL cleanup and size limit, TTL/LRU score cache, validated settings stored in `instance/config.json` (API keys masked in the UI).
- **Security:** removed arbitrary `file_path` endpoints (path traversal), neutralised upload filename traversal, no `debug=True`/`0.0.0.0` default, no secrets in version control, Markdown sanitised with DOMPurify.
- **Dependencies local:** Plotly, marked and DOMPurify vendored; Verovio upgraded to the single-file WASM build (6.5.0); removed duplicate/stub VexFlow and CDN/Google Fonts references.
- **Repository:** pytest suite, LICENSE (CC BY 4.0), `.gitignore`, Dockerfile, `start.sh`, cleanup of `.DS_Store`, `__pycache__`, test templates and plans moved to `docs/`.

### v0.7.1.2
- Added the symmetry analysis improvement plan (documentation only).

### v0.7.1.1
- Staff Rendering Viewer for symmetry analysis; cached score loading; `/api/analysis/render-staff`.

### v0.7.1
- Tonal vs Serial analysis modes; RI included; automatic tonality detection.

### v0.7
- Verovio staff notation, instrument comparison tab, zoom/scroll controls, AI chatbot, comparison prompts.

### v0.6
- First stable release: MusicXML analysis, AI integration, themes, report export.

## License

This project is licensed under **CC BY 4.0** — see [LICENSE](LICENSE) and the [Zenodo record](https://doi.org/10.5281/zenodo.17834711).

## 🤝 Contribution

Feel free to open issues or submit pull requests to improve this analyzer!

---

Developed with ❤️ and Music.
