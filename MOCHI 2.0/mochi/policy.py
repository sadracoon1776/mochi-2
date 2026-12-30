"""Rules that hold whichever way something arrives. New ones belong here."""

# Kinds of memory that only a command you type may write, change or remove.
# They steer what MOCHI treats as yours, approved or shareable.
OWNER_ONLY = frozenset({
    "note", "lesson", "shared", "setting", "approved_suggestion", "reviewed_suggestion",
    "reply_preference", "superseded", "task_verification_ref",
})


def allow_category(category):
    """For writers that aren't the owner's chat: models' memory tools and direct requests."""
    if isinstance(category, str) and category.strip().casefold() in OWNER_ONLY:
        raise PermissionError(f"Only a command you type in chat can write '{category.strip()}' memories.")
