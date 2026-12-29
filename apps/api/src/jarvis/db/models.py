"""Import every model module here so Alembic and tests see the full metadata."""

from jarvis.db.base import Base
from jarvis.modules.agents import models as _agents  # noqa: F401
from jarvis.modules.audit import models as _audit  # noqa: F401
from jarvis.modules.auth import models as _auth  # noqa: F401
from jarvis.modules.career import models as _career  # noqa: F401
from jarvis.modules.commerce import models as _commerce  # noqa: F401
from jarvis.modules.computer import models as _computer  # noqa: F401
from jarvis.modules.conversations import models as _conversations  # noqa: F401
from jarvis.modules.devices import models as _devices  # noqa: F401
from jarvis.modules.finance import models as _finance  # noqa: F401
from jarvis.modules.forge import models as _forge  # noqa: F401
from jarvis.modules.github import models as _github  # noqa: F401
from jarvis.modules.mail import models as _mail  # noqa: F401
from jarvis.modules.memory import models as _memory  # noqa: F401
from jarvis.modules.notifications import models as _notifications  # noqa: F401
from jarvis.modules.proactive import models as _proactive  # noqa: F401
from jarvis.modules.productivity import models as _productivity  # noqa: F401
from jarvis.modules.research import models as _research  # noqa: F401
from jarvis.modules.settings import models as _settings  # noqa: F401
from jarvis.modules.workspace import models as _workspace  # noqa: F401

metadata = Base.metadata
