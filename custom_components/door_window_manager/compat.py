"""Schema-Bibliothek: probatio ab HA 2026.x, davor voluptuous.

HA 2026.x prüft Formulare und Dienstaufrufe mit probatio und leitet `import voluptuous` zur
Laufzeit dorthin um. Für die Typprüfung (strict-typing) muss der Code probatio aber auch
importieren; ältere HA-Versionen kennen nur voluptuous. Beide haben dieselbe Schnittstelle.
"""

from __future__ import annotations

try:
    import probatio as vol
except ImportError:  # pragma: no cover - HA vor 2026.x
    import voluptuous as vol  # type: ignore[no-redef]

__all__ = ["vol"]
