"""Unpublished VectorCraft adapter candidate."""

from .native import NativeSession, SessionConfig

__version__ = "0.1.0.dev0"


def __getattr__(name):
    if name == "VectorCraftMcpServer":
        from .server import VectorCraftMcpServer

        return VectorCraftMcpServer
    raise AttributeError(name)


__all__ = ["NativeSession", "SessionConfig", "VectorCraftMcpServer", "__version__"]
