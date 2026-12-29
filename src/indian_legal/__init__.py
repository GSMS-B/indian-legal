"""indian-legal: Offline Python library & CLI for 917 Indian Central Acts (1838-2026)."""

from .api import (
    ACTIVE_STATUSES,
    VALID_DIRECTIONS,
    compare_sections,
    export,
    get_act,
    get_chapter,
    get_section,
    get_sections,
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

__version__ = "1.1.0"

__all__ = [
    "__version__",
    "CORPUS_VERSION",
    "ACTIVE_STATUSES",
    "VALID_DIRECTIONS",
    # Setup & cache
    "download",
    "download_acts",
    "set_data_dir",
    "info",
    "verify",
    "clear_cache",
    "build_index",
    # Discovery
    "list_acts",
    "get_act",
    "resolve_act",
    "list_chapters",
    # Reading
    "get_section",
    "get_sections",
    "get_chapter",
    "iter_sections",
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
