import os


def paused_collection_sources():
    return frozenset(
        source for value in os.getenv("TRACKER_PAUSED_COLLECTION_SOURCES", "").split(",")
        if (source := value.strip())
    )
