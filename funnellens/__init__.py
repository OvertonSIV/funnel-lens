"""funnel-lens — SQL marketing analytics scored against a known ground truth."""

from .db import build, run_query, fetch
from .generate import Config, generate, CAUSAL_INFLUENCE, POSITION_BIAS, CHANNELS

__version__ = "1.0.0"
__all__ = ["build", "run_query", "fetch", "Config", "generate",
           "CAUSAL_INFLUENCE", "POSITION_BIAS", "CHANNELS"]
