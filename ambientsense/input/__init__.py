"""Module 7.1 Input (R1, R2 synchronization).

Reads every sensor through the same SensorDriver interface and stamps each
Sample with one shared Clock. Real drivers (Pi) and simulated drivers (laptop)
are interchangeable; nothing after this module knows which one is running.
"""
