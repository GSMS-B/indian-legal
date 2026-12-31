"""indian-legal: Offline Python library & CLI for 917 Indian Central Acts (1838-2026)."""

from .api import (
    ACTIVE_STATUSES,
    VALID_DIRECTIONS,
    VALID_SUPPLEMENTARY_KINDS,
    compare_sections,
    export,
    get_act,
    get_act_lineage,
    get_chapter,
    get_footnotes,
    get_schedules,
    get_section,
    get_sections,
    get_supplementary,
    iter_chunks,
    iter_sections,
    list_acts,
    list_chapters,
    map_section,
    resolve_act,
    search,
    train_val_split,
)
from .cache import (
    CORPUS_VERSION,
    clear_cache,
    download,
    download_acts,
    info,
    set_data_dir,
    verify,
)
from .db import build_index
from .exceptions import (
    ActNotFoundError,
    AmbiguousActError,
    ChapterNotFoundError,
    CorpusNotFoundError,
    DownloadError,
    IndianLegalError,
    InvalidDirectionError,
    SectionNotFoundError,
)

__version__ = "1.3.0"

__all__ = [
    "__version__",
    "CORPUS_VERSION",
    "ACTIVE_STATUSES",
    "VALID_DIRECTIONS",
    "VALID_SUPPLEMENTARY_KINDS",
    # Setup & cache
    "download",
    "download_acts",
    "set_data_dir",
    "info",
    "verify",
    "clear_cache",
    "build_index",
    # Discovery & lineage
    "list_acts",
    "get_act",
    "get_act_lineage",
    "resolve_act",
    "list_chapters",
    # Reading & supplementary material
    "get_section",
    "get_sections",
    "get_chapter",
    "iter_sections",
    "get_supplementary",
    "get_footnotes",
    "get_schedules",
    # Search
    "search",
    # Criminal law concordance
    "map_section",
    "compare_sections",
    # ML / RAG
    "iter_chunks",
    "train_val_split",
    # Export
    "export",
    # Exceptions
    "IndianLegalError",
    "CorpusNotFoundError",
    "DownloadError",
    "ActNotFoundError",
    "AmbiguousActError",
    "SectionNotFoundError",
    "ChapterNotFoundError",
    "InvalidDirectionError",
]
