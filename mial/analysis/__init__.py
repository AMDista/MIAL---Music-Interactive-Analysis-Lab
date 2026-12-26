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
from .preflight import find_leading_line, first_time_unit, run_preflight
from .symmetry import (
    DEFAULT_MOTIF_LENGTH,
    analyze_symmetry,
    analyze_symmetry_serial,
    analyze_symmetry_tonal,
)

__all__ = [
    "ADVANCED_ANALYSES",
    "DEFAULT_MOTIF_LENGTH",
    "HarmonyError",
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
    "find_leading_line",
    "first_time_unit",
    "flat_script_chords",
    "run_preflight",
]
