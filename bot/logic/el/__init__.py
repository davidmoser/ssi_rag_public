"""Swiss supplementary benefits law (EL) as symbolic rules: see README.md."""
from bot.logic.engine import Domain

from .rules import DERIVATIONS, RULES
from .terms import TERMS

# An amount the case does not mention counts as zero (exam cases list what there is), but not a ceiling or a result of
# other rules, where zero would mean something false. Used only for results that would otherwise stay open, and reported.
NOT_ZERO = {"income_surplus", "waived_assets_current", "heim_daily_cap",
            "premium_average_1", "premium_average_2", "premium_average_3"}
for _term in TERMS.values():
    if _term.input and _term.type == "money" and _term.name not in NOT_ZERO:
        _term.absent = 0

DOMAIN = Domain("el", TERMS, RULES, DERIVATIONS)
