from flask import Blueprint
from app import pm, sm
from app import shortcuts as shortcut_manager
from .permissions import permissions
from .module import module
from .shortcuts import shortcuts

core = Blueprint("core", __name__, template_folder="templates")
pm.register_many(permissions)
sm.register_module(module, blueprint=core)
shortcut_manager.register_many(shortcuts)

from app.core import routes
from app.core import passkey_management
