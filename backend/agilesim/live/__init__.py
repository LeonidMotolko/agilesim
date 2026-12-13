"""Live updates pushed to the browsers (Server-Sent Events) instead of a version poll per second.

The database announces every committed ``state_version`` change on the channel
``agilesim_live`` (migration 0019). One listener per process (``listener``) receives the
notifications and hands them to the in-process ``hub``, which passes each one to the event
streams of its session; ``stream`` writes the events that a caller may see.
"""
