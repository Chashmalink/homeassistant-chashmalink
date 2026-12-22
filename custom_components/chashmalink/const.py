"""Constants for the Chashmalink integration."""

from datetime import timedelta
from zoneinfo import ZoneInfo

DOMAIN = "chashmalink"
VERSION = "1.0.0"

BASE_URL = "https://www.chashmalink.com"
USER_AGENT = f"HomeAssistant-Chashmalink/{VERSION}"

# Discount windows are Israeli wall-clock hours, whatever timezone HA is set to.
TZ = ZoneInfo("Asia/Jerusalem")
CURRENCY = "ILS"

IEC_PLAN_SLUG = "iec-default"
IEC_STATISTIC_PREFIX = "iec:iec_meter_"
IEC_STATISTIC_SUFFIX = "_energy_consumption"

CONF_SOURCE = "source"
CONF_CITY = "city"
CONF_COMPARE = "compare"
CONF_SINCE = "since"
CONF_COMPANY = "company"
CONF_PLAN = "plan"
CONF_DISCOUNT_PCT = "discount_pct"
CONF_PERIODS = "periods"

CATALOGUE_INTERVAL = timedelta(hours=12)
CATALOGUE_STALE_AFTER = timedelta(days=30)
CITIES_INTERVAL = timedelta(days=7)
RANK_INTERVAL = timedelta(days=7)
RANK_RETRY = timedelta(hours=6)

# IEC data lags up to two days and gaps are filled later, so recent cost is always rewritten.
REWRITE_WINDOW = timedelta(days=14)
DEFAULT_BACKFILL_DAYS = 30

MIN_RANK_HOURS = 14 * 24
FULL_YEAR_HOURS = 300 * 24
HOURS_PER_MONTH = 730.5

FULL_REPORT_URL = (
    f"{BASE_URL}/onboarding?utm_source=home_assistant&utm_medium=integration&utm_content=full_report"
)
