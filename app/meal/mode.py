"""Feature flag for the recipe-focused presentation of the shared agent."""
import os


def enabled():
    return os.getenv('FANFAN_MODE', '').strip().lower() in {'1', 'true', 'yes', 'on'}
