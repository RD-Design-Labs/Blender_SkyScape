"""Tiny helper for building tagged node trees: every node it makes carries ``OWNED_PROP`` and the SkyScape name prefix."""

import bpy

from ..constants import OWNED_PROP, owned_name


class NodeBuilder:
    """Adds nodes to ``tree``, tagged as SkyScape's. ``add`` lays nodes out left to right in columns of ``col``."""

    def __init__(self, tree: "bpy.types.NodeTree") -> None:
        self.tree = tree
        self._rows: dict[int, int] = {}

    def add(self, idname: str, name: str, col: int = 0, **props):
        node = self.tree.nodes.new(idname)
        node.name = owned_name(name)
        node.label = name
        node[OWNED_PROP] = True
        row = self._rows.get(col, 0)
        self._rows[col] = row + 1
        node.location = (col * 260.0, -row * 220.0)
        for key, value in props.items():
            setattr(node, key, value)
        return node

    def link(self, out_socket, in_socket) -> None:
        self.tree.links.new(out_socket, in_socket)

    def vmath(self, name: str, op: str, a=None, b=None, col: int = 0, scale=None):
        """Vector Math node; ``a``/``b`` are sockets (linked) or tuples (defaults); ``scale`` feeds the Scale input."""
        node = self.add("ShaderNodeVectorMath", name, col, operation=op)
        for idx, val in ((0, a), (1, b)):
            self._feed(node.inputs[idx], val)
        if scale is not None:
            self._feed(node.inputs["Scale"], scale)
        return node

    def math(self, name: str, op: str, a=None, b=None, col: int = 0, clamp: bool = False):
        node = self.add("ShaderNodeMath", name, col, operation=op, use_clamp=clamp)
        for idx, val in ((0, a), (1, b)):
            self._feed(node.inputs[idx], val)
        return node

    def _feed(self, socket, val) -> None:
        if val is None:
            return
        if isinstance(val, bpy.types.NodeSocket):
            self.link(val, socket)
        else:
            socket.default_value = val


def set_value(socket, value) -> None:
    """Write a socket default only when it differs: per-frame updates mostly rewrite identical values, and an RNA write
    (which tags the depsgraph) costs far more than the read that avoids it."""
    current = socket.default_value
    try:
        same = all(abs(a - b) < 1e-9 for a, b in zip(current, value, strict=True))
    except TypeError:
        same = abs(current - value) < 1e-9
    if not same:
        socket.default_value = value
