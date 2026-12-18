"""Module 7.3 Logging (R4). Named 'eventlog' so it never hides Python's 'logging'."""
from .jsonl_logger import EventLogger

__all__ = ["EventLogger"]
