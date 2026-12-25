"""sufficiency-gate: evidence-sufficiency gating for AI-assisted research software."""

from .engine import RULES_VERSION, Verdict, evaluate, make_receipt, verify_receipt
from .schema import SchemaError, validate_case

__version__ = "1.0.1"
__all__ = ["RULES_VERSION", "Verdict", "evaluate", "make_receipt",
           "verify_receipt", "SchemaError", "validate_case", "__version__"]
