"""Import every model module here so Alembic and tests see the full metadata."""

from jarvis.db.base import Base
from jarvis.modules.audit import models as _audit  # noqa: F401
from jarvis.modules.auth import models as _auth  # noqa: F401

metadata = Base.metadata
