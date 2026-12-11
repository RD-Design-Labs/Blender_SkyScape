"""SkyScape: realistic Earth skies from a place and a time.

Packaged as a Blender Extension, so there is no ``bl_info``; metadata lives in
``blender_manifest.toml``. This module only wires registration. Real work lives
in subpackages (``astro``, ``geo``, ``sky``) so the pure-Python parts can be
tested without Blender.
"""

__all__ = ["register", "unregister"]


def register() -> None:
    """Register every Blender class this add-on defines: settings first, then operators, then panels."""
    from . import operators, panels, properties

    properties.register()
    operators.register()
    panels.register()


def unregister() -> None:
    """Unregister in reverse order of ``register``."""
    from . import operators, panels, properties

    panels.unregister()
    operators.unregister()
    properties.unregister()
