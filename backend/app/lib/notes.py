"""Note view constants.

Storage validates the view; routes need the same list for error messages.
Keeping it out of storage means a route does not import the storage module.
"""

from __future__ import annotations

NOTE_VIEW_ACTIVE = "active"
NOTE_VIEW_ARCHIVED = "archived"
NOTE_VIEW_TRASH = "trash"
NOTE_VIEWS = (NOTE_VIEW_ACTIVE, NOTE_VIEW_ARCHIVED, NOTE_VIEW_TRASH)
