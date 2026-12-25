"""sufficiency-gate: evidence-sufficiency gating for AI-assisted research software."""

from .engine import RULES_VERSION, Verdict, evaluate, make_receipt, verify_receipt

__version__ = "1.0.0"
__all__ = ["RULES_VERSION", "Verdict", "evaluate", "make_receipt", "verify_receipt", "__version__"]
