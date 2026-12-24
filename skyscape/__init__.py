"""SkyScape: realistic Earth skies from a place and a time.

Packaged as a Blender Extension, so there is no ``bl_info``; metadata lives in
``blender_manifest.toml``. This module only wires registration. Real work lives
in subpackages (``astro``, ``geo``, ``sky``) so the pure-Python parts can be
tested without Blender.
"""

__all__ = ["register", "unregister"]


def register() -> None:
    """Register every Blender class this add-on defines: settings first, then operators, panels and handlers."""
    from . import clock_dial, handlers, milkyway_download, operators, panels, properties

    properties.register()
    operators.register()
    clock_dial.register()
    milkyway_download.register()
    panels.register()
    handlers.register()


def unregister() -> None:
    """Unregister in reverse order of ``register``."""
    from . import clock_dial, handlers, milkyway_download, operators, panels, properties

    handlers.unregister()
    panels.unregister()
    milkyway_download.unregister()
    clock_dial.unregister()
    operators.unregister()
    properties.unregister()
