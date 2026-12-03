"""Stałe integracji Harmonogram ogrzewania."""
DOMAIN = "heating_schedule"
VERSION = "0.2.0"

STORAGE_VERSION = 1
STORAGE_CONFIG = f"{DOMAIN}.config"
STORAGE_RUNTIME = f"{DOMAIN}.runtime"

PANEL_URL_PATH = "ogrzewanie"
PANEL_TITLE = "Ogrzewanie"
PANEL_ICON = "mdi:radiator"
PANEL_ELEMENT = "heating-schedule-panel"
STATIC_URL = f"/{DOMAIN}_static"

TICK_SECONDS = 60
CALENDAR_REFRESH_SECONDS = 600
CALENDAR_RETRY_SECONDS = 60        # po nieudanym pobraniu kalendarza
BOOT_GRACE_SECONDS = 180          # tyle po starcie HA czekamy na termometry z chmury
COMMAND_SETTLE_SECONDS = 60       # po tylu sekundach sprawdzamy, czy komenda doszła
MANUAL_GUARD_SECONDS = 120        # tyle po naszej komendzie nie uznajemy zmian za ręczne
RETRY_BACKOFF_SECONDS = 600       # po wyczerpaniu ponowień próbujemy co 10 min
TIMELINE_DAYS = 7
