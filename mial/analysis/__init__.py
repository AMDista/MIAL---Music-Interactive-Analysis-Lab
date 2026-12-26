"""Music analysis core (music21): general, advanced, harmony and symmetry analyses."""

from .advanced import (
    ADVANCED_ANALYSES,
    analyze_cadences,
    analyze_chromatic,
    analyze_complete_statistics,
    analyze_dissonance,
    analyze_harmonic_functions,
    analyze_modulation,
    analyze_phrase_structure,
    analyze_texture,
    analyze_voice_leading,
)
from .general import analyze_score
from .harmony import HarmonyError, analyse_harmony, flat_script_chords
from .llm_reading import (
    ReadingError,
    chunk_measure_indexes,
    parse_llm_json,
    validate_reading,
)
from .preflight import find_leading_line, first_time_unit, run_preflight
from .report import (
    build_harmony_report,
    load_prompt_template,
    render_harmony_report,
    report_hash,
)
from .score_export import (
    ExportError,
    annotate_cifra,
    build_annotated_musicxml,
    combine_reading,
    convert_musicxml_to_mscz,
)
from .symmetry import (
    DEFAULT_MOTIF_LENGTH,
    analyze_symmetry,
    analyze_symmetry_serial,
    analyze_symmetry_tonal,
)

__all__ = [
    "ADVANCED_ANALYSES",
    "DEFAULT_MOTIF_LENGTH",
    "ExportError",
    "HarmonyError",
    "ReadingError",
    "analyse_harmony",
    "analyze_cadences",
    "analyze_chromatic",
    "analyze_complete_statistics",
    "analyze_dissonance",
    "analyze_harmonic_functions",
    "analyze_modulation",
    "analyze_phrase_structure",
    "analyze_score",
    "analyze_symmetry",
    "analyze_symmetry_serial",
    "analyze_symmetry_tonal",
    "analyze_texture",
    "analyze_voice_leading",
    "annotate_cifra",
    "build_annotated_musicxml",
    "build_harmony_report",
    "chunk_measure_indexes",
    "combine_reading",
    "convert_musicxml_to_mscz",
    "find_leading_line",
    "first_time_unit",
    "flat_script_chords",
    "load_prompt_template",
    "parse_llm_json",
    "render_harmony_report",
    "report_hash",
    "run_preflight",
    "validate_reading",
]
