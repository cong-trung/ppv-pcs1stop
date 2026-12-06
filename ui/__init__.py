"""NiceGUI pages: the pcs_die_file editor ("/")."""
from __future__ import annotations

from config import Settings
from services import Services

from . import pcs_die_file_page


def register_pages(services: Services, settings: Settings) -> None:
    """Define the application pages (call once, before ``ui.run``)."""
    pcs_die_file_page.register(services, settings)


__all__ = ["register_pages"]
