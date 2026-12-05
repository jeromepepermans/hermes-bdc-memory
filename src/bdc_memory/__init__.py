"""hermes-bdc-memory: self-hosted persistent memory for Hermes Agent.

Milestone 1 scope: read-only environment detection (``doctor``) and a
side-effect-free installation plan (``plan``). Nothing in this package
installs, configures, restarts, or writes to a running installation.

The package has no runtime dependencies beyond the Python standard library.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
